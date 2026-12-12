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

### Terminal (PC)

#### Windows (PowerShell) — follow in this order

**Step 1 — install everything first.** A fresh Windows laptop does not have Git, Python or ffmpeg, and the clone/run commands below will fail with “not recognized” until these are installed. Open PowerShell and run each line (type `y` and press Enter if winget asks you to agree to its terms):

```powershell
winget install --id Git.Git
winget install --id Python.Python.3.12
winget install --id Gyan.FFmpeg
```

Copy the spelling exactly, including capital letters. Do not add `-e` at the end.

**Step 2 — close PowerShell completely and open a new one.** This is required: a window that was already open does not know about newly installed programs, so `git` / `python` will still say “not recognized” in the old window.

**Step 3 — check the installs worked:**

```powershell
git --version
python --version
ffmpeg -version
```

Each one should print a version number. If `python` says “Python was not found”, Python is not installed yet — go back to Step 1.

**Step 4 — clone and run** (skip the clone line if you already cloned it; just `cd social-downloader`):

```powershell
git clone https://github.com/hamidmusavi988-coder/social-downloader.git
cd social-downloader
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

Leave that window running and open http://127.0.0.1:5000 in your browser. Stop the server with `Ctrl+C`. Next time, you only need `cd social-downloader`, `.venv\Scripts\Activate.ps1`, then `python app.py`.

Common Windows errors:
- `git` / `python` / `pip` / `cloudflared` “is not recognized” → that program is not installed, or you are still in the old PowerShell window. Install it (Step 1), then close and reopen PowerShell.
- `source : The term 'source' is not recognized` → `source .venv/bin/activate` is a Linux/macOS command. On Windows use `.venv\Scripts\Activate.ps1` instead.
- PowerShell blocks `Activate.ps1` with an execution-policy error → run `Set-ExecutionPolicy -Scope Process Bypass` once in that window, then run the activate command again.
- `No package found matching input criteria` from winget → the package name was spelled differently (for example lowercase `cloudflare.cloudflared`). Copy the exact spelling, including capital letters.

#### Linux / macOS

Install [Git](https://git-scm.com/), Python 3 and ffmpeg with your package manager first, then:

```bash
git clone https://github.com/hamidmusavi988-coder/social-downloader.git
cd social-downloader
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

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

### Terminal (PC)

Do these in order. The tunnel only works while the downloader itself is running, so start the downloader first and check it locally before starting the tunnel.

**Step 1 — install cloudflared (once).** On Windows (PowerShell), copy the spelling exactly, including the capital C, and do not add `-e`:

```powershell
winget install --id Cloudflare.cloudflared
```

Then **close PowerShell completely and open a new one** — an already-open window will still say `cloudflared` “is not recognized”. Check it worked with `cloudflared --version`. On Linux/macOS, install it from https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/

**Step 2 — start the downloader** in one terminal window and leave it running:

```powershell
cd social-downloader
python app.py
```

Check http://127.0.0.1:5000 opens in your browser. If it does not, fix that first — the tunnel cannot share a server that is not running.

**Step 3 — start the tunnel** in a second terminal window:

```powershell
cloudflared tunnel --protocol http2 --url http://127.0.0.1:5000
```

Open or share the `https://….trycloudflare.com` link it prints. Keep both windows running; stop the tunnel with `Ctrl+C` in its window.

Common errors:
- `cloudflared` “is not recognized” → cloudflared is not installed, or you are still in the old terminal window. Do Step 1, then close and reopen the terminal.
- `No package found matching input criteria` from winget → you typed lowercase `cloudflare.cloudflared`. It is `Cloudflare.cloudflared` with a capital C.
- `quick tunnel provisioning failed with status 429: [10000] Tunnelstore request failed` → Cloudflare is rate-limiting new quick tunnels from your internet connection. Nothing is wrong with your commands and no tunnel is running. Do not keep retrying — wait 15–30 minutes, then run the Step 3 command **once**. The downloader still works locally at http://127.0.0.1:5000 meanwhile.

### Good to know

- The quick-tunnel link is **random and temporary**: it changes every time you restart cloudflared, and it can expire on its own. If you see a repeating “Tunnel not found” error, that tunnel is dead for good — stop it and start a fresh one to get a new link.
- If cloudflared fails with **status 429** (Tunnelstore), Cloudflare is rate-limiting new quick tunnels from your internet connection. Wait 15–30 minutes and try **once**; retrying again and again can make the wait longer. The downloader still works locally at http://127.0.0.1:5000 meanwhile.
- The page can look fine from the phone's cache even when the tunnel is dead, so test the public link in a private/incognito tab or on another device.
- **Permanent link:** a fixed address needs a free Cloudflare account plus your own normal domain (for example `dl.yourdomain.com`) in Cloudflare DNS, then Zero Trust → Networks → Tunnels → create a tunnel, add a Public Hostname pointing to `http://127.0.0.1:5000`, and run `cloudflared tunnel run --token YOUR_TOKEN` in Termux. A `.ton` domain will not work for this. Never put your tunnel token in GitHub or share it — anyone with the token can run your tunnel.
