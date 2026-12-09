"""vidgrab: tiny video downloader. stdlib server + yt-dlp. No JS needed."""
import os, re, time, threading, html, urllib.request, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import yt_dlp

PORT = int(os.environ.get("PORT", "8000"))
MAX_HEIGHT = 720          # keeps files small for weak phones
SLOTS = threading.BoundedSemaphore(3)   # free tier has little RAM
CACHE, LOCK = {}, threading.Lock()

# A free host has no ffmpeg, so we can only serve one file that already holds
# both picture and sound. yt-dlp is asked for every format and pick() chooses.
# YouTube also decides per video whether a datacenter IP looks like a bot, so
# these clients are tried in order. android/android_vr hand back one progressive
# file (format 18, 360p); visionos and web only offer split audio and video,
# which cannot be joined without ffmpeg, so they come last.
YT_CLIENTS = ("android", "android_vr", "visionos,web")
YT_URL = re.compile(r"(youtube\.com|youtu\.be|youtube-nocookie\.com)/", re.I)

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Video downloader</title>
<style>
:root{--ink:#1c1917;--muted:#6b6560;--accent:#c2410c;--line:#e7e0d9;--warm:#fdf1e7}
*{box-sizing:border-box}
body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
margin:0;padding:26px 16px 34px;background:#fffdfb;color:var(--ink);line-height:1.45}
main{max-width:440px;margin:0 auto}
h1{font-size:24px;line-height:1.2;margin:0 0 6px;letter-spacing:-.01em}
.sub{margin:0 0 18px;color:var(--muted);font-size:15px}
input{width:100%%;font-size:16px;padding:14px;border:1px solid var(--line);border-radius:12px;background:#fff;color:inherit;margin-bottom:10px}
input:focus{outline:2px solid var(--accent);outline-offset:1px}
button{width:100%%;min-height:52px;font-size:17px;font-weight:600;padding:14px;border:0;border-radius:12px;background:var(--accent);color:#fff;cursor:pointer}
button:active{transform:translateY(1px)}
.card{margin-top:18px;padding:16px;border:1px solid var(--line);border-radius:14px;background:#fff}
.card h2{font-size:17px;font-weight:600;margin:0 0 12px;word-break:break-word}
.dl{display:block;min-height:52px;line-height:52px;text-align:center;border-radius:12px;background:var(--accent);color:#fff;font-weight:600;text-decoration:none;font-size:17px}
.err{background:var(--warm);border:1px solid #f3d3bf;border-radius:14px;padding:14px 16px;margin-bottom:14px;color:#7c2d12;font-size:15px}
.err p{margin:0}
details{margin-top:10px;font-size:13px;color:#8a5a3b}
summary{cursor:pointer;min-height:24px;line-height:24px}
code{display:block;margin-top:6px;font-size:12px;line-height:1.4;word-break:break-word;color:#6b4a35}
footer{margin-top:26px;font-size:13px;color:var(--muted)}
</style></head><body><main>
<h1>Video downloader</h1>
<p class="sub">Paste a public video link and get a file you can keep.</p>
<form method="get" action="/"><input type="text" name="url" value="%s" placeholder="Paste the link here" autocomplete="off" autocapitalize="off" spellcheck="false" inputmode="url">
<button type="submit">Get video</button></form>
%s
<footer>Works with many public video sites. YouTube and some others are often blocked on free hosting, so they can refuse. Public videos only, one file up to 720p.</footer>
</main></body></html>"""


def opts(client=None):
    o = {"quiet": True, "no_warnings": True, "noplaylist": True, "socket_timeout": 15,
         "allowed_extractors": ["default", "-generic"], "format": "all"}
    if client:
        o["extractor_args"] = {"youtube": {"player_client": client.split(",")}}
    return o


def pick(info):
    """Best single file that already has picture and sound, ideally mp4 under 720p."""
    fmts = [f for f in (info.get("formats") or []) if f.get("url")]
    if not fmts and info.get("url"):
        fmts = [info]
    good = []
    for f in fmts:
        if str(f.get("protocol") or "").lower() not in ("http", "https"):
            continue        # playlists and segmented streams cannot be passed through
        if f.get("has_drm") or f.get("acodec") == "none" or f.get("vcodec") == "none":
            continue        # split track, sound only, or protected
        good.append(f)
    if not good:
        raise ValueError("No single-file video found for this link.")

    def score(f):
        h = f.get("height") or 0
        # A format that names both codecs is known to carry picture and sound;
        # some sites report neither, and those are only a last resort.
        known = f.get("acodec") is not None and f.get("vcodec") is not None
        return (known, f.get("ext") == "mp4", 0 < h <= MAX_HEIGHT,
                h if 0 < h <= MAX_HEIGHT else -h, f.get("tbr") or 0)

    return max(good, key=score)


def attempt(url, client):
    """Extract with one YouTube client and pick a servable file from it."""
    with yt_dlp.YoutubeDL(opts(client)) as y:
        info = y.extract_info(url, download=False)
    if info.get("_type") == "playlist" and info.get("entries"):
        info = next((e for e in info["entries"] if e), None) or {}
    return info, pick(info)


def resolve(url):
    """Return (title, direct_url, headers, ext) for a single-file video."""
    now = time.time()
    with LOCK:
        hit = CACHE.get(url)
        if hit and now - hit[0] < 300:
            return hit[1]
    clients = YT_CLIENTS if YT_URL.search(url) else (None,)
    info, chosen, first_error = None, None, None
    for client in clients:
        try:
            info, chosen = attempt(url, client)
            break
        except Exception as e:
            info = chosen = None
            if first_error is None:
                first_error = e
            # Only a client-side problem is worth trying again. A blocked, private
            # or age-gated video answers the same way on every client.
            m = str(e).lower()
            if not any(k in m for k in ("no single-file", "player", "403", "reload")):
                break
    if not chosen:
        raise first_error or ValueError("Could not read this link.")
    res = (info.get("title") or "video", chosen["url"],
           chosen.get("http_headers") or info.get("http_headers") or {},
           chosen.get("ext") or info.get("ext") or "mp4")
    with LOCK:
        CACHE[url] = (now, res)
        if len(CACHE) > 200:
            CACHE.clear()
    return res


def friendly(e):
    """Plain words for the visitor, plus the real yt-dlp line behind a toggle."""
    raw = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).strip()
    raw = re.sub(r"\s+", " ", raw)[:300]
    m = raw.lower()
    if "sign in to confirm you" in m and "bot" in m:
        return ("YouTube is refusing this server right now. Nothing is wrong with your link: "
                "YouTube blocks most datacenter addresses, and a free host is one of them. "
                "It sometimes clears by itself, so trying again later can work.", raw)
    if "confirm your age" in m or "age-restricted" in m:
        return ("This video is age-restricted. It needs a signed-in account, which this site does not use.", raw)
    if "private" in m or "login" in m or "log in" in m:
        return ("This video is private or needs a login, so it cannot be fetched.", raw)
    if "unsupported url" in m or "no suitable extractor" in m:
        return ("This site or link is not supported.", raw)
    if "requested format is not available" in m or "no single-file" in m:
        return ("This video is only offered as separate picture and sound tracks, and joining them needs "
                "extra software this server does not run. Another site or a different video may work.", raw)
    if "unavailable" in m or "not found" in m or "404" in m or "removed" in m:
        return ("This video is not available: it was removed, or it is blocked in this region.", raw)
    if "403" in m or "forbidden" in m:
        return ("The video host refused to send the file. YouTube sometimes hands out a link that only works in a browser; "
                "trying once more often helps.", raw)
    if "timed out" in m or "timeout" in m or "connection" in m:
        return ("The site did not answer in time. Check your connection and try again.", raw)
    if "resolve" in m or "getaddrinfo" in m or "name or service" in m:
        return ("That site could not be reached. Check the address and try again.", raw)
    return ("Could not get this video. Check the link and try again.", raw)


def error_card(plain, detail):
    d = ""
    if detail:
        d = '<details><summary>What happened</summary><code>%s</code></details>' % html.escape(detail)
    return '<div class="err"><p>%s</p>%s</div>' % (html.escape(plain), d)


class H(BaseHTTPRequestHandler):
    server_version = "vidgrab"

    def log_message(self, *a):
        pass

    def send_html(self, body, code=200):
        b = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        p = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(p.query)
        url = (q.get("url") or [""])[0].strip()
        if p.path == "/health":
            return self.send_html("ok")
        if p.path == "/dl":
            return self.download(url)
        if p.path != "/":
            return self.send_html("Not found", 404)
        msg = ""
        if url:
            if not re.match(r"^https?://", url, re.I):
                msg = error_card("Paste a full link starting with http.", "")
            elif not SLOTS.acquire(timeout=20):
                msg = error_card("The server is busy. Try again in a minute.", "")
            else:
                try:
                    title = resolve(url)[0]
                    link = "/dl?url=" + urllib.parse.quote(url, safe="")
                    msg = ('<div class="card"><h2>%s</h2><a class="dl" href="%s">Download video</a></div>'
                           % (html.escape(title[:120]), html.escape(link)))
                except Exception as e:
                    msg = error_card(*friendly(e))
                finally:
                    SLOTS.release()
        self.send_html(PAGE % (html.escape(url, quote=True), msg))

    def download(self, url):
        if not re.match(r"^https?://", url, re.I):
            return self.send_html("Bad link", 400)
        if not SLOTS.acquire(timeout=20):
            return self.send_html("Busy, try again", 503)
        try:
            title, direct, hdrs, ext = resolve(url)
            req = urllib.request.Request(direct, headers=hdrs)
            with urllib.request.urlopen(req, timeout=20) as r:
                name = re.sub(r"[^A-Za-z0-9._-]+", "_", title)[:60] or "video"
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4" if ext == "mp4" else "application/octet-stream")
                self.send_header("Content-Disposition", 'attachment; filename="%s.%s"' % (name, ext))
                cl = r.headers.get("Content-Length")
                if cl:
                    self.send_header("Content-Length", cl)
                self.end_headers()
                while True:
                    chunk = r.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            try:
                self.send_html(html.escape(friendly(e)[0]), 502)
            except Exception:
                pass
        finally:
            SLOTS.release()


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
