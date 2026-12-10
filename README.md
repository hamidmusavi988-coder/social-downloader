https://social-downloader-ugyb.onrender.com/

# Video Downloader (Flask + yt-dlp)

## Run locally
    pip install -r requirements.txt   # also install ffmpeg
    python app.py                     # http://localhost:5000

## Deploy on Render
1. Push this folder to a GitHub repo.
2. Render dashboard -> New -> Blueprint -> pick the repo (it reads render.yaml).
3. Deploy. Health check is /health.

## If YouTube says "confirm you're not a bot"
Render IPs are datacenter IPs and often get challenged.
Export cookies from a logged-in browser (cookies.txt format) and add them in
Render -> your service -> Environment -> Secret Files as `cookies.txt`.
Use a throwaway Google account, not your main one.

## Settings (env vars)
MAX_DURATION_SECONDS (default 36000 = 10 hours), MAX_FILESIZE_MB (default 500)

## Notes
- Stats (visits/lookups/downloads) live in SQLite on the instance disk, so they
  reset on each deploy/restart on the free plan. For permanent counts, use a
  Render Postgres database or a persistent disk (set STATS_DB to its path).
- Keep yt-dlp current: redeploy (clear build cache) when downloads break.
