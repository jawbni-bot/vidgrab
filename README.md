# vidgrab
Tiny video downloader. Plain HTML/CSS (no JS), Python stdlib server + yt-dlp. Page is about 1.2 KB (0.7 KB gzipped).

Run: `pip install -r requirements.txt && python app.py` then open http://localhost:8000

Deploy on Render (free): New > Blueprint > pick this repo. render.yaml does the rest.

Limits: public videos only, single-file MP4 up to 720p, no YouTube guarantee (datacenter IPs get blocked), free Render sleeps after 15 min idle (first load ~30-60 s).
