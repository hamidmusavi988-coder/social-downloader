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

## Clone and run (Python / Flask)

### Termux (Android)

```bash
pkg update && pkg upgrade -y
pkg install git python ffmpeg -y
git clone https://github.com/hamidmusavi988-coder/social-downloader.git
cd social-downloader
pip install -r requirements.txt
python app.py
```

Then open http://127.0.0.1:5000 in your phone browser. Stop the server with `Ctrl+C`.
To update later: `cd social-downloader && git pull && pip install -r requirements.txt`, then `python app.py` again.
Keep yt-dlp current when downloads break: `pip install -U yt-dlp`.

### Terminal (PC / Linux / macOS / Windows)

Install [Git](https://git-scm.com/), [Python 3](https://www.python.org/) and ffmpeg first, then:

Linux / macOS:

```bash
git clone https://github.com/hamidmusavi988-coder/social-downloader.git
cd social-downloader
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Windows (PowerShell) — if `git` or `python` says “not recognized”, install them first with `winget install --id Git.Git -e`, `winget install --id Python.Python.3.12 -e` and `winget install --id Gyan.FFmpeg -e`, then **close PowerShell and open a new one** before continuing:

```powershell
git clone https://github.com/hamidmusavi988-coder/social-downloader.git
cd social-downloader
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

If PowerShell blocks `Activate.ps1` with an execution-policy error, run `Set-ExecutionPolicy -Scope Process Bypass` once in that window, then run the activate command again.

Then open http://127.0.0.1:5000 in your browser. Stop the server with `Ctrl+C`.

## Share it online with Cloudflare Tunnel (cloudflared)

This gives your downloader a public `https://….trycloudflare.com` link while it runs on your phone (Termux) or computer. Cloudflare only forwards the traffic — your device still does all the downloading work and everyone using the link shares your device and internet connection, so share it only with people you trust. Anyone who has the link can use it.

### Termux (Android)

1. Install cloudflared (once):

```bash
pkg update && pkg upgrade -y
pkg install cloudflared -y
termux-wake-lock
```

2. Start the downloader in the first Termux session and leave it running:

```bash
cd ~/social-downloader
python app.py
```

Check it works locally first: open http://127.0.0.1:5000 in your phone browser.

3. Swipe from the left edge of Termux and tap **New session**, then start the tunnel in that second session:

```bash
cloudflared tunnel --protocol http2 --url http://127.0.0.1:5000
```

Type it exactly like that, with spaces between every part. cloudflared prints a line like:

```text
https://random-words-here.trycloudflare.com
```

That is your public link — open it or share it. Keep both Termux sessions running and the phone charging; if the phone sleeps, loses internet, or either session stops, the link stops working. Stop the tunnel with `Ctrl+C` in its session, and release the wake lock with `termux-wake-unlock` when you are done.

### Terminal (PC / Linux / macOS / Windows)

1. Install cloudflared. On Windows (PowerShell): `winget install --id Cloudflare.cloudflared` (note the capital C), then **close PowerShell and open a new one** so the `cloudflared` command is found. Other systems: https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/
2. Start the downloader in one terminal: `cd social-downloader` then `python app.py` and check http://127.0.0.1:5000 works.
3. In a second terminal, start the tunnel:

```bash
cloudflared tunnel --protocol http2 --url http://127.0.0.1:5000
```

Open or share the `https://….trycloudflare.com` link it prints. Stop it with `Ctrl+C`.

### Good to know

- The quick-tunnel link is **random and temporary**: it changes every time you restart cloudflared, and it can expire on its own. If you see a repeating “Tunnel not found” error, that tunnel is dead for good — stop it and start a fresh one to get a new link.
- If cloudflared fails with **status 429** (Tunnelstore), Cloudflare is rate-limiting new quick tunnels from your internet connection. Wait 15–30 minutes and try **once**; retrying again and again can make the wait longer. The downloader still works locally at http://127.0.0.1:5000 meanwhile.
- The page can look fine from the phone's cache even when the tunnel is dead, so test the public link in a private/incognito tab or on another device.
- **Permanent link:** a fixed address needs a free Cloudflare account plus your own normal domain (for example `dl.yourdomain.com`) in Cloudflare DNS, then Zero Trust → Networks → Tunnels → create a tunnel, add a Public Hostname pointing to `http://127.0.0.1:5000`, and run `cloudflared tunnel run --token YOUR_TOKEN` in Termux. A `.ton` domain will not work for this. Never put your tunnel token in GitHub or share it — anyone with the token can run your tunnel.
