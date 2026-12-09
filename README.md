# vidgrab

Tiny video downloader. Plain HTML/CSS (no JS), Python stdlib server + yt-dlp. The page is about 2.4 KB (1.1 KB gzipped).

Run: `pip install -r requirements.txt && python app.py` then open http://localhost:8000

Deploy on Render (free): New > Blueprint > pick this repo. render.yaml does the rest.

Limits: public videos only, one file up to 720p, free Render sleeps after 15 min idle (first load ~30-60 s).

## How a link is handled

The server never merges streams: the free tier has no ffmpeg, so it picks one format that already contains both picture and sound and passes that file through. If a site only offers separate video and audio tracks, the page says so instead of serving a silent video.

## YouTube

YouTube is the hard case. It checks whether the requesting IP looks like a bot, and datacenter addresses (which is what free hosting gives you) are the ones it blocks. Nothing in yt-dlp's settings reliably gets around that from a blocked IP.

What the code does about it:

- Player clients are tried in order: `android`, then `android_vr`, then `visionos,web`. The android-style clients return one progressive MP4 (format 18, 360p); visionos and web only offer split tracks, so they can never satisfy the no-ffmpeg rule and come last.
- A blocked, private or age-gated video stops after the first client, since every client answers the same way.
- The page shows a plain sentence and keeps the real yt-dlp error behind a "What happened" toggle.

Tested on 2026-12-09 with yt-dlp 2026.10.21 from an AWS datacenter IP (us-west-2), the same kind of address Render free uses. 24 YouTube links: 1 worked, 23 were refused with "Sign in to confirm you're not a bot". Same result per video across default settings and every client above; repeat runs fail identically, so it is per-video, not flaky.

| video | default | android | android_vr | visionos,web |
| --- | --- | --- | --- | --- |
| dQw4w9WgXcQ | no single file | **works, 18, 360p mp4** | extracts 18, download 403 | no single file |
| jNQXAC9IVRw | bot block | bot block | bot block | bot block |
| aqz-KE-bpKQ | bot block | bot block | bot block | bot block |
| YE7VzlLtp-4 | bot block | bot block | bot block | bot block |
| 9bZkp7q19f0 | bot block | bot block | bot block | bot block |
| 5qVZVt5zCY8 | bot block | bot block | bot block | bot block |

15 more random search results and 8 random vlog links were also all refused. So on a free host, expect YouTube to fail for almost every link. It was not tested from Render itself, only from a comparable datacenter IP.

If YouTube support ever has to be real, the options are cookies from a signed-in account or a PO-token provider service, both of which add a moving part (and an account) to a site that currently has neither.
