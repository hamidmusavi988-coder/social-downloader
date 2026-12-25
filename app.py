"""
Video downloader website (YouTube, Instagram, TikTok) powered by yt-dlp.
Run locally:  pip install -r requirements.txt && python app.py
"""
import glob
import os
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import uuid
import zipfile
from contextlib import closing
from urllib.parse import urlparse

import yt_dlp
from flask import Flask, jsonify, render_template, request, send_file, send_from_directory
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.middleware.proxy_fix import ProxyFix
from yt_dlp.utils import DownloadError, match_filter_func
from yt_dlp.version import __version__ as YTDLP_VERSION

print("yt-dlp version:", YTDLP_VERSION, flush=True)

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)  # Render sits behind a proxy

MAX_DURATION = int(os.getenv("MAX_DURATION_SECONDS", "36000"))  # 10 hours
MAX_FILESIZE_MB = int(os.getenv("MAX_FILESIZE_MB", "500"))
STATS_DB = os.getenv("STATS_DB", os.path.join(tempfile.gettempdir(), "stats.db"))
# Render "Secret Files" are mounted at /etc/secrets/<filename>
COOKIES_SRC = os.getenv("COOKIES_FILE", "/etc/secrets/cookies.txt")
if not os.path.isfile(COOKIES_SRC):
    # Local runs (Termux/laptop): a cookies.txt sitting next to app.py works
    # too, no environment variable needed.
    _local_cookies = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cookies.txt")
    if os.path.isfile(_local_cookies):
        COOKIES_SRC = _local_cookies

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=["300 per hour"],
    storage_uri="memory://",
)

PLATFORMS = {
    "youtube": ("youtube.com", "youtu.be", "youtube-nocookie.com"),
    "instagram": ("instagram.com",),
    "tiktok": ("tiktok.com",),
}


def detect_platform(url: str):
    """Only allow links from supported sites (also blocks SSRF-style abuse)."""
    try:
        p = urlparse(url)
    except ValueError:
        return None
    if p.scheme not in ("http", "https") or not p.hostname:
        return None
    host = p.hostname.lower()
    for name, domains in PLATFORMS.items():
        if any(host == d or host.endswith("." + d) for d in domains):
            return name
    return None


# ---------- tiny stats store (SQLite) ----------
_lock = threading.Lock()


def _connect():
    conn = sqlite3.connect(STATS_DB, timeout=10)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS counters "
        "(name TEXT PRIMARY KEY, value INTEGER NOT NULL DEFAULT 0)"
    )
    return conn


def bump(name: str):
    try:
        with _lock, closing(_connect()) as conn, conn:
            conn.execute(
                "INSERT INTO counters(name, value) VALUES(?, 1) "
                "ON CONFLICT(name) DO UPDATE SET value = value + 1",
                (name,),
            )
    except sqlite3.Error:
        pass


def read_stats():
    try:
        with closing(_connect()) as conn:
            return dict(conn.execute("SELECT name, value FROM counters").fetchall())
    except sqlite3.Error:
        return {}


# ---------- yt-dlp helpers ----------
def base_opts():
    opts = {
        "quiet": True,
        "no_warnings": False,  # show yt-dlp warnings in the Render logs
        "noplaylist": True,
        "socket_timeout": 20,
        "retries": 3,
    }
    if os.path.isfile(COOKIES_SRC):
        # yt-dlp may write to the cookie file; secret files are read-only, so copy.
        dst = os.path.join(tempfile.gettempdir(), "yt_cookies.txt")
        if not os.path.exists(dst):
            shutil.copyfile(COOKIES_SRC, dst)
        opts["cookiefile"] = dst
    return opts


# Fast path for YouTube info: the default "web" client makes yt-dlp fetch the
# watch page and run Deno to solve YouTube's JS challenges -- on a datacenter
# IP (Render) that is the slow ~10s path. The "android" player client answers
# with a single player-API request, no JS solving, usually ~2-3s, like a
# phone on a residential IP gets. Fall back to the default client if it fails.
def fast_opts(platform):
    opts = base_opts()
    if platform == "youtube":
        opts.update(
            retries=1,
            extractor_retries=1,
            socket_timeout=10,
            extractor_args={"youtube": {"player_client": ["android", "tv"]}},
        )
    return opts


def extract_info_fast(url, platform):
    """Extract info via the fast client first (YouTube), default as fallback."""
    if platform != "youtube":
        with yt_dlp.YoutubeDL(base_opts()) as ydl:
            return ydl.extract_info(url, download=False)
    try:
        with yt_dlp.YoutubeDL(fast_opts(platform)) as ydl:
            info = ydl.extract_info(url, download=False)
        if info and (info.get("formats") or info.get("duration")):
            return info
    except DownloadError:
        pass  # fall through to the full default client below
    with yt_dlp.YoutubeDL(base_opts()) as ydl:
        return ydl.extract_info(url, download=False)


# Repeat pastes of the same link are common -- serve them from memory.
_info_cache = {}
_info_cache_lock = threading.Lock()
INFO_CACHE_TTL = 600  # seconds


def friendly_error(err: Exception) -> str:
    msg = str(err).lower()
    if "sign in to confirm" in msg or "not a bot" in msg:
        return ("YouTube is asking this server to verify it is not a bot. "
                "The site owner needs to add a cookies.txt file.")
    if "player response" in msg:
        return "YouTube is not responding to this server right now. Please try again later."
    if "private" in msg:
        return "That video is private."
    if "login" in msg or "log in" in msg or "rate-limit" in msg:
        return "This platform requires a login for that content right now."
    if ("instagram" in msg or "empty media response" in msg
            or "not granting access" in msg or "checkpoint" in msg
            or "feedback_required" in msg or "http error 429" in msg):
        return ("Instagram is blocking this server right now (it often does "
                "this to hosting servers, especially for photo posts). "
                "Try the phone-hosted version, or add an Instagram "
                "cookies.txt to the server.")
    if "unavailable" in msg or "not available" in msg or "removed" in msg:
        return "That video is unavailable."
    if "does not pass filter" in msg or "duration" in msg:
        return f"Videos longer than {MAX_DURATION // 3600} hours are not supported."
    if "larger than max-filesize" in msg or "file is larger" in msg:
        return f"That file is larger than the {MAX_FILESIZE_MB} MB limit."
    return "Couldn't fetch that post. It may be private, removed, or restricted."


def estimate_size(formats, height):
    sized = lambda f: f.get("filesize") or f.get("filesize_approx") or 0
    video = max((sized(f) for f in formats
                 if f.get("height") == height and f.get("vcodec") not in (None, "none")),
                default=0)
    audio = max((sized(f) for f in formats
                 if f.get("vcodec") in (None, "none") and f.get("acodec") not in (None, "none")),
                default=0)
    return video + audio if video else None


IMAGE_EXTS = {"jpg", "jpeg", "png", "webp"}


def classify_media(info):
    """'video' if the post has a real video stream, else 'image' for photos.

    Instagram photo posts come back with only image formats (jpg, no video
    or audio codec). YouTube storyboards are mhtml, so they never match.
    """
    formats = info.get("formats") or []
    if any(f.get("vcodec") not in (None, "none") for f in formats):
        return "video"
    if any((f.get("ext") or "").lower() in IMAGE_EXTS
           and f.get("vcodec") in (None, "none") for f in formats):
        return "image"
    if not info.get("duration") and (info.get("thumbnail") or info.get("thumbnails")):
        return "image"
    return "video"


def download_opts(tmp, kind, quality):
    """yt-dlp options for one download into tmp (shared by both routes)."""
    opts = base_opts()
    opts.update(
        outtmpl=os.path.join(tmp, "%(title).80s [%(id)s].%(ext)s"),
        windowsfilenames=True,
        max_filesize=MAX_FILESIZE_MB * 1024 * 1024,
        match_filter=match_filter_func(f"duration <=? {MAX_DURATION}"),
    )
    if kind == "audio":
        opts["format"] = "bestaudio/best"
        opts["postprocessors"] = [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}
        ]
    elif kind == "image":
        # Photo post (or carousel): every format is an image, so "best" is
        # the largest one. No merging or ffmpeg needed.
        opts["format"] = "best"
    else:
        if quality.isdigit():
            h = max(144, min(int(quality), 4320))
            opts["format"] = f"bv*[height<={h}]+ba/b[height<={h}]/b"
        else:
            opts["format"] = "bv*+ba/b"
        opts["format_sort"] = ["res", "ext:mp4:m4a"]  # prefer mp4/m4a for compatibility
        opts["merge_output_format"] = "mp4"
    return opts


# ---------- download jobs with live progress ----------
# The old /api/download blocks until the file is ready, so the page can only
# show a spinner. Jobs run the same download in a background thread instead:
# the page starts a job, polls its status (yt-dlp progress hooks fill in the
# percent and the Video/Audio/Merge stage), then fetches the finished file.
# In-memory state is safe here: both local Termux and Render's gunicorn run
# a single worker process (--workers 1).
_jobs = {}
_jobs_lock = threading.Lock()
JOB_TTL = 1800        # keep a finished job (and its file) for 30 minutes
MAX_ACTIVE_JOBS = 3   # protect a small host (e.g. a phone) from overload


class _JobCancelled(Exception):
    pass


def _cleanup_jobs():
    now = time.time()
    with _jobs_lock:
        stale = [jid for jid, j in _jobs.items()
                 if now - j["created"] > JOB_TTL and j["status"] != "working"]
        for jid in stale:
            shutil.rmtree(_jobs.pop(jid)["tmp"], ignore_errors=True)


def _make_progress_hook(job):
    streams = []  # filenames in download order: video first, then audio

    def expected_streams():
        if job["platform"] == "youtube" and job["kind"] == "video":
            return 2
        return max(1, job.get("expected_files") or 1)

    def hook(d):
        if job["cancel"].is_set():
            raise _JobCancelled()
        status = d.get("status")
        if status == "downloading":
            name = d.get("filename") or "stream"
            if name not in streams:
                streams.append(name)
            idx = streams.index(name)
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            frac = ((d.get("downloaded_bytes") or 0) / total) if total else 0.0
            if job["kind"] == "image":
                job["stage"] = "image"
            else:
                job["stage"] = "audio" if (job["kind"] == "audio" or idx > 0) else "video"
            overall = (idx + frac) / expected_streams()
            job["percent"] = max(job["percent"], min(overall * 90, 90.0))
        elif status == "finished":
            name = d.get("filename") or "stream"
            if name in streams:
                done_frac = (streams.index(name) + 1) / expected_streams()
                job["percent"] = max(job["percent"], done_frac * 90)

    return hook


def _make_pp_hook(job):
    def hook(d):
        if job["cancel"].is_set():
            raise _JobCancelled()
        if d.get("status") in ("started", "processing"):
            job["stage"] = "merge"
            job["percent"] = max(job["percent"], 92.0)
        elif d.get("status") == "finished":
            job["percent"] = max(job["percent"], 97.0)

    return hook


def _run_job(job_id, url, platform, kind, quality):
    with _jobs_lock:
        job = _jobs.get(job_id)
    if job is None:
        return
    tmp = job["tmp"]

    def attempt(use_fast_client):
        opts = download_opts(tmp, kind, quality)
        opts["progress_hooks"] = [_make_progress_hook(job)]
        opts["postprocessor_hooks"] = [_make_pp_hook(job)]
        if use_fast_client:
            opts["extractor_args"] = {"youtube": {"player_client": ["android", "tv"]}}
        job["percent"] = 0.0
        job["stage"] = kind if kind in ("audio", "image") else "video"
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])

    try:
        try:
            attempt(platform == "youtube")
        except DownloadError:
            if platform != "youtube":
                raise
            # Fast client was refused (e.g. PO-token) -- retry the full
            # default web client (Deno + cookies) once, progress reset.
            attempt(False)
        if job["cancel"].is_set():
            raise _JobCancelled()
    except _JobCancelled:
        job["status"] = "cancelled"
        shutil.rmtree(tmp, ignore_errors=True)
        return
    except DownloadError as e:
        job["status"] = "error"
        job["error"] = friendly_error(e)
        shutil.rmtree(tmp, ignore_errors=True)
        return
    except Exception:
        job["status"] = "error"
        job["error"] = "Download failed. Please try again."
        shutil.rmtree(tmp, ignore_errors=True)
        return

    files = sorted(f for f in glob.glob(os.path.join(tmp, "*"))
                   if not f.endswith((".part", ".ytdl")))
    if not files:
        job["status"] = "error"
        job["error"] = (f"Video is longer than {MAX_DURATION // 3600} hours or "
                        f"larger than {MAX_FILESIZE_MB} MB.")
        shutil.rmtree(tmp, ignore_errors=True)
        return

    if kind == "image" and len(files) > 1:
        # Carousel: pack every photo into one ZIP for a single download.
        job["stage"] = "merge"
        job["percent"] = max(job["percent"], 95.0)
        path = os.path.join(tmp, f"{platform}-{len(files)}-photos.zip")
        with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as zf:
            for f in files:
                zf.write(f, os.path.basename(f))
        for f in files:
            os.remove(f)
    else:
        path = max(files, key=os.path.getsize)
    job["path"] = path
    job["filename"] = os.path.basename(path)
    job["stage"] = "done"
    job["percent"] = 100.0
    job["status"] = "done"
    bump("downloads")
    bump(f"dl_{platform}")


# ---------- routes ----------
@app.get("/")
def index():
    bump("visits")
    return render_template("index.html")


@app.get("/health")
@limiter.exempt
def health():
    return "ok"


@app.get("/manifest.webmanifest")
@limiter.exempt
def manifest():
    return send_from_directory("static", "manifest.webmanifest", mimetype="application/manifest+json")


@app.get("/sw.js")
@limiter.exempt
def service_worker():
    resp = send_from_directory("static", "sw.js", mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/version")
def version():
    """Quick diagnostics: open /version in a browser."""
    deno = shutil.which("deno")
    deno_ver = None
    if deno:
        try:
            deno_ver = subprocess.run([deno, "--version"], capture_output=True, text=True, timeout=5).stdout.splitlines()[0]
        except Exception:
            deno_ver = "error"
    return jsonify(
        yt_dlp=YTDLP_VERSION,
        deno=deno_ver,
        ffmpeg=bool(shutil.which("ffmpeg")),
        cookies_file=os.path.isfile(COOKIES_SRC),
    )


@app.get("/api/stats")
def api_stats():
    s = read_stats()
    return jsonify(
        visits=s.get("visits", 0),
        lookups=s.get("lookups", 0),
        downloads=s.get("downloads", 0),
        by_platform={p: s.get(f"dl_{p}", 0) for p in PLATFORMS},
    )


@app.post("/api/info")
@limiter.limit("20 per minute")
def api_info():
    url = ((request.get_json(silent=True) or {}).get("url") or "").strip()
    platform = detect_platform(url)
    if not platform:
        return jsonify(error="Please paste a valid YouTube, Instagram or TikTok link."), 400

    import time as _time
    with _info_cache_lock:
        hit = _info_cache.get(url)
        if hit and _time.time() - hit[0] < INFO_CACHE_TTL:
            bump("lookups")
            return jsonify(hit[1])

    try:
        info = extract_info_fast(url, platform)
    except DownloadError as e:
        return jsonify(error=friendly_error(e)), 422
    except Exception:
        return jsonify(error="Something went wrong. Please try again."), 500

    entries = [e for e in (info.get("entries") or []) if e]
    media_type = classify_media(info)
    items = []
    if entries:
        # A carousel/slideshow post (Instagram, TikTok) also arrives as
        # entries, but each entry is one photo/video of the same post --
        # unlike a playlist or profile, which stays unsupported.
        is_carousel = platform in ("instagram", "tiktok") and all(
            e.get("formats") or e.get("thumbnail") or e.get("duration") for e in entries
        )
        if not is_carousel:
            return jsonify(error="Playlists and profiles are not supported. Paste a single video or photo link."), 422
        media_type = "carousel"
        items = [{"type": classify_media(e), "thumbnail": e.get("thumbnail")} for e in entries]
        # Post-level title/uploader/thumbnail may live on the first entry.
        for key in ("title", "uploader", "channel", "thumbnail", "upload_date",
                    "like_count", "comment_count"):
            if not info.get(key) and entries[0].get(key):
                info[key] = entries[0][key]

    bump("lookups")
    formats = info.get("formats") or []
    heights = sorted(
        {f["height"] for f in formats
         if f.get("height") and f["height"] >= 144 and f.get("vcodec") not in (None, "none")},
        reverse=True,
    )
    duration = info.get("duration") or 0
    payload = dict(
        platform=platform,
        title=info.get("title") or "Untitled",
        uploader=info.get("uploader") or info.get("channel") or "",
        thumbnail=info.get("thumbnail"),
        duration=duration,
        duration_string=info.get("duration_string"),
        view_count=info.get("view_count"),
        like_count=info.get("like_count"),
        comment_count=info.get("comment_count"),
        upload_date=info.get("upload_date"),
        too_long=bool(duration and duration > MAX_DURATION),
        max_minutes=MAX_DURATION // 60,
        max_hours=MAX_DURATION // 3600,
        qualities=[{"height": h, "size": estimate_size(formats, h)} for h in heights],
        media_type=media_type,
        image_count=len(items) if media_type == "carousel" else (1 if media_type == "image" else 0),
        items=items,
    )
    with _info_cache_lock:
        _info_cache[url] = (_time.time(), payload)
    return jsonify(payload)


@app.get("/api/download")
@limiter.limit("5 per minute")
def api_download():
    url = request.args.get("url", "").strip()
    kind = request.args.get("type", "video")
    quality = request.args.get("quality", "best")

    platform = detect_platform(url)
    if not platform:
        return jsonify(error="Invalid link."), 400

    tmp = tempfile.mkdtemp(prefix="dl_")
    opts = download_opts(tmp, kind, quality)

    if platform == "youtube":
        opts["extractor_args"] = {"youtube": {"player_client": ["android", "tv"]}}
    try:
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
        except DownloadError:
            if platform != "youtube":
                raise
            # Fast client was refused (e.g. PO-token) -- retry the full
            # default web client (Deno + cookies) once.
            opts.pop("extractor_args", None)
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
    except DownloadError as e:
        shutil.rmtree(tmp, ignore_errors=True)
        return jsonify(error=friendly_error(e)), 422
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        return jsonify(error="Download failed. Please try again."), 500

    files = [f for f in glob.glob(os.path.join(tmp, "*")) if not f.endswith((".part", ".ytdl"))]
    if not files:
        shutil.rmtree(tmp, ignore_errors=True)
        return jsonify(error=f"Video is longer than {MAX_DURATION // 3600} hours or larger than {MAX_FILESIZE_MB} MB."), 422

    path = max(files, key=os.path.getsize)
    bump("downloads")
    bump(f"dl_{platform}")

    response = send_file(path, as_attachment=True, download_name=os.path.basename(path))
    response.headers["Cache-Control"] = "no-store"
    response.call_on_close(lambda: shutil.rmtree(tmp, ignore_errors=True))  # delete after sending
    return response


@app.post("/api/download/start")
@limiter.limit("5 per minute")
def api_download_start():
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()
    kind = data.get("type", "video")
    quality = str(data.get("quality", "best"))

    platform = detect_platform(url)
    if not platform:
        return jsonify(error="Please paste a valid YouTube, Instagram or TikTok link."), 400
    if kind not in ("video", "audio", "image"):
        kind = "video"
    try:
        count = max(1, min(int(data.get("count") or 1), 50))
    except (TypeError, ValueError):
        count = 1

    _cleanup_jobs()
    with _jobs_lock:
        active = sum(1 for j in _jobs.values() if j["status"] == "working")
        if active >= MAX_ACTIVE_JOBS:
            return jsonify(error="The server is busy preparing other downloads. "
                                 "Please try again in a minute."), 429
        job_id = uuid.uuid4().hex
        if kind == "image":
            label = "Photo" if count == 1 else f"{count} photos"
        elif kind == "audio":
            label = "MP3"
        else:
            label = f"{quality}p" if quality.isdigit() else "Best"
        _jobs[job_id] = {
            "status": "working",
            "stage": kind if kind in ("audio", "image") else "video",
            "percent": 0.0,
            "label": label,
            "kind": kind,
            "platform": platform,
            "expected_files": count if kind == "image" else 1,
            "error": None,
            "filename": None,
            "path": None,
            "tmp": tempfile.mkdtemp(prefix="dl_"),
            "cancel": threading.Event(),
            "created": time.time(),
        }

    threading.Thread(
        target=_run_job, args=(job_id, url, platform, kind, quality), daemon=True
    ).start()
    return jsonify(job_id=job_id, label=label)


@app.get("/api/download/status/<job_id>")
@limiter.exempt
def api_download_status(job_id):
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            return jsonify(error="That download has expired. Please start again."), 404
        return jsonify(
            status=job["status"],
            stage=job["stage"],
            percent=int(round(job["percent"])),
            label=job["label"],
            error=job["error"],
            filename=job["filename"],
        )


@app.post("/api/download/cancel/<job_id>")
@limiter.exempt
def api_download_cancel(job_id):
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            return jsonify(error="That download has expired."), 404
        job["cancel"].set()
    return jsonify(ok=True)


@app.get("/api/download/file/<job_id>")
@limiter.exempt
def api_download_file(job_id):
    with _jobs_lock:
        job = _jobs.get(job_id)
    if job is None or job["status"] != "done" or not job.get("path"):
        return jsonify(error="That file is not ready yet."), 409
    tmp, path = job["tmp"], job["path"]
    response = send_file(path, as_attachment=True, download_name=job["filename"])
    response.headers["Cache-Control"] = "no-store"

    def _cleanup():
        shutil.rmtree(tmp, ignore_errors=True)
        with _jobs_lock:
            _jobs.pop(job_id, None)

    response.call_on_close(_cleanup)  # delete after sending
    return response


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=True)
