"""FastAPI web app:  uvicorn app.main:app --reload  ->  http://localhost:8000"""
import json
import secrets
import shutil
import threading
import os
import time
import uuid
from collections import defaultdict, deque
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import drive_client
from .config import (CACHE_DIR, DEMO_MAX_CANDIDATES, DEMO_MAX_FILE_MB, DEMO_MODE, DEMO_RUNS_PER_HOUR,
                     ROOT, SAMPLES_DIR, UPLOAD_DIR, Settings)
from .ranker import jd_from_file, run_pipeline

app = FastAPI(title="Resume Ranker")
JOBS: dict = {}
_auth_state = {"running": False, "error": None}   # desktop (local) sign-in
SESSIONS: dict = {}            # sid -> {"creds", "email", "oauth", "ts"}; memory only, never on disk
SESSION_TTL = 12 * 3600
_session_lock = threading.Lock()
_runs_by_ip: dict = defaultdict(deque)
_rate_lock = threading.Lock()
RESUME_EXT = {".pdf", ".docx", ".txt"}


def _seed_cache():
    """Merge pre-computed embeddings/scores for the bundled samples so the demo runs instantly and free."""
    for name in ("embeddings.json", "scores.json"):
        src, dst = SAMPLES_DIR / "cache" / name, CACHE_DIR / name
        if not src.exists():
            continue
        merged = json.loads(dst.read_text()) if dst.exists() else {}
        for k, v in json.loads(src.read_text()).items():
            merged.setdefault(k, v)
        dst.write_text(json.dumps(merged))


_seed_cache()


# ---------- per-browser sessions (random id in an HttpOnly cookie) ----------
@app.middleware("http")
async def session_cookie(request: Request, call_next):
    sid = request.cookies.get("rr_sid")
    now = time.time()
    with _session_lock:
        for k in [k for k, v in SESSIONS.items() if now - v["ts"] > SESSION_TTL]:
            SESSIONS.pop(k, None)
        if not sid or len(sid) < 32:
            sid, new = secrets.token_urlsafe(32), True
        else:
            new = False
        SESSIONS.setdefault(sid, {"creds": None, "email": None, "oauth": None, "ts": now})["ts"] = now
    request.state.sid = sid
    response = await call_next(request)
    if new:
        response.set_cookie("rr_sid", sid, httponly=True, samesite="lax", max_age=SESSION_TTL,
                            secure=request.url.scheme == "https")
    return response


def _session(request: Request):
    return SESSIONS[request.state.sid]


def _redirect_uri(request: Request):
    base = os.getenv("PUBLIC_BASE_URL", "").rstrip("/") or str(request.base_url).rstrip("/")
    return base + "/auth/google/callback"


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/api/config")
def config():
    return {"demo": DEMO_MODE, "drive_mode": drive_client.auth_mode(),
            "max_candidates": (DEMO_MAX_CANDIDATES or None) if DEMO_MODE else None}


# ---------- Google Drive sign-in ----------
@app.get("/auth/status")
def auth_status(request: Request):
    mode = drive_client.auth_mode()
    if mode == "web":
        sess = _session(request)
        return {"mode": mode, "enabled": True, "connected": sess["creds"] is not None,
                "email": sess["email"], "running": False, "error": None}
    if mode == "desktop":
        return {"mode": mode, "enabled": True, **drive_client.desktop_status(), **_auth_state}
    return {"mode": mode, "enabled": False, "connected": False, "running": False, "error": None}


@app.get("/auth/google/start")
def auth_web_start(request: Request):
    if drive_client.auth_mode() != "web":
        raise HTTPException(400, "Web sign-in is not configured")
    url, state, verifier = drive_client.start_web_flow(_redirect_uri(request))
    _session(request)["oauth"] = {"state": state, "verifier": verifier}
    return RedirectResponse(url)


@app.get("/auth/google/callback")
def auth_web_callback(request: Request, state: str = "", error: str = ""):
    sess = _session(request)
    pending, sess["oauth"] = sess.get("oauth"), None
    if error:
        return RedirectResponse(f"/?drive_error={error}#rank")
    if not pending or not secrets.compare_digest(state, pending["state"]):
        return RedirectResponse("/?drive_error=session_expired#rank")
    try:
        creds = drive_client.finish_web_flow(_redirect_uri(request), state, pending["verifier"], str(request.url))
        sess["creds"], sess["email"] = creds, drive_client.account_email(creds)
    except Exception as e:  # noqa: BLE001
        msg = "access_denied" if "access_denied" in str(e) else "sign_in_failed"
        return RedirectResponse(f"/?drive_error={msg}#rank")
    return RedirectResponse("/#rank")


@app.post("/auth/logout")
def auth_logout(request: Request):
    sess = _session(request)
    if sess["creds"] is not None:
        drive_client.revoke(sess["creds"])
    sess.update(creds=None, email=None)
    return {"ok": True}


@app.post("/auth/google")
def auth_google():
    """Desktop (local, single-user) sign-in: opens Google in this machine's browser."""
    if drive_client.auth_mode() != "desktop":
        raise HTTPException(400, "Desktop sign-in is not available here")
    if _auth_state["running"]:
        return {"started": False, "message": "Sign-in already in progress"}

    def flow():
        _auth_state.update(running=True, error=None)
        try:
            drive_client.get_credentials(interactive=True)
        except Exception as e:  # noqa: BLE001
            _auth_state["error"] = str(e)
        finally:
            _auth_state["running"] = False

    threading.Thread(target=flow, daemon=True).start()
    return {"started": True, "message": "A Google sign-in window was opened in your browser"}


# ---------- presets ----------
def _preset_files():
    """name shown in UI -> path. Demo: bundled samples only. Local: samples + files in the project root."""
    excel, jd = {}, {}
    if (SAMPLES_DIR / "sample_candidates.xlsx").exists():
        excel["Sample candidates (12 fictional)"] = SAMPLES_DIR / "sample_candidates.xlsx"
    if (SAMPLES_DIR / "job_description.txt").exists():
        jd["Sample JD: Full-Stack Engineer"] = SAMPLES_DIR / "job_description.txt"
    if not DEMO_MODE:
        excel.update({p.name: p for p in ROOT.glob("*.xlsx")})
        jd.update({p.name: p for p in ROOT.iterdir() if p.suffix.lower() in (".pdf", ".docx")})
    return excel, jd


@app.get("/api/presets")
def presets():
    excel, jd = _preset_files()
    return {"excel": sorted(excel), "jd": sorted(jd)}


async def _save_upload(f: UploadFile, job_dir: Path) -> Path:
    data = await f.read()
    if DEMO_MODE and DEMO_MAX_FILE_MB and len(data) > DEMO_MAX_FILE_MB * 1024 * 1024:
        raise HTTPException(413, f"{f.filename} is larger than {DEMO_MAX_FILE_MB:g} MB")
    dest = job_dir / Path(f.filename).name
    dest.write_bytes(data)
    return dest


def _client_ip(request: Request):
    fwd = request.headers.get("x-forwarded-for")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "?")


def _check_rate(ip):
    if not DEMO_RUNS_PER_HOUR:  # 0 = unlimited
        return
    now = time.time()
    with _rate_lock:
        q = _runs_by_ip[ip]
        while q and now - q[0] > 3600:
            q.popleft()
        if len(q) >= DEMO_RUNS_PER_HOUR:
            wait = int((3600 - (now - q[0])) / 60) + 1
            raise HTTPException(429, f"Demo limit: {DEMO_RUNS_PER_HOUR} runs with your own files per hour. "
                                     f"Try again in ~{wait} min, or use the bundled samples (unlimited).")
        q.append(now)


# ---------- ranking jobs ----------
@app.post("/api/rank")
async def rank(
    request: Request,
    excel_files: Optional[List[UploadFile]] = File(None),
    resume_files: Optional[List[UploadFile]] = File(None),
    jd_file: Optional[UploadFile] = File(None),
    jd_text: str = Form(""),
    preset_excel: str = Form(""),          # names separated by "|"
    preset_jd: str = Form(""),
    top_k: int = Form(10),
    shortlist: int = Form(30),
    w_llm: float = Form(0.60),
    w_embed: float = Form(0.25),
    w_academic: float = Form(0.15),
):
    excel_presets, jd_presets = _preset_files()
    job_id = uuid.uuid4().hex[:10]
    job_dir = UPLOAD_DIR / job_id
    job_dir.mkdir(parents=True)

    excel_up = [f for f in (excel_files or []) if f.filename]
    resume_up = [f for f in (resume_files or []) if f.filename]
    jd_up = jd_file if jd_file and jd_file.filename else None
    uses_own_files = bool(excel_up or resume_up or jd_up or jd_text.strip())

    excel_paths = [await _save_upload(f, job_dir) for f in excel_up]
    for n in filter(None, (x.strip() for x in preset_excel.split("|"))):
        if n not in excel_presets:
            raise HTTPException(400, f"Unknown preset: {n}")
        excel_paths.append(excel_presets[n])

    resume_dir = job_dir / "resumes"
    resume_dir.mkdir()
    resume_paths = []
    for f in resume_up:
        if Path(f.filename).suffix.lower() not in RESUME_EXT:
            raise HTTPException(400, f"{f.filename}: resumes must be PDF, DOCX or TXT")
        resume_paths.append(await _save_upload(f, resume_dir))

    if not excel_paths and not resume_paths:
        raise HTTPException(400, "Provide an Excel file or upload resume files")

    if jd_text.strip():
        jd = jd_text.strip()
    elif jd_up:
        jd = jd_from_file(await _save_upload(jd_up, job_dir))
    elif preset_jd:
        if preset_jd not in jd_presets:
            raise HTTPException(400, f"Unknown preset: {preset_jd}")
        jd = jd_from_file(jd_presets[preset_jd])
    else:
        raise HTTPException(400, "Provide a job description")
    if len(jd) < 50:
        raise HTTPException(400, "Job description text is too short or unreadable")
    if DEMO_MODE:
        if uses_own_files:  # only valid runs that may call Gemini count toward the limit
            _check_rate(_client_ip(request))

    mode = drive_client.auth_mode()
    creds = _session(request)["creds"] if mode == "web" else None
    drive = drive_client.DriveClient(creds=creds, verify_cached_access=True) if creds else None
    settings = Settings(top_k=max(1, min(top_k, 50)), llm_shortlist=max(1, shortlist),
                        w_llm=w_llm, w_embed=w_embed, w_academic=w_academic,
                        max_candidates=DEMO_MAX_CANDIDATES if DEMO_MODE else 0,
                        drive_enabled=mode == "desktop")
    job = {"id": job_id, "state": "running", "stage": "Queued", "done": 0, "total": 0,
           "logs": [], "result": None, "error": None, "sid": request.state.sid}
    JOBS[job_id] = job

    def progress(kind, **kw):
        if kind == "stage":
            job.update(stage=kw["stage"], done=0, total=kw.get("total", 0))
        elif kind == "progress":
            job["done"] = kw["done"]
        elif kind == "log":
            job["logs"].append(kw["msg"])

    def work():
        try:
            job["result"] = run_pipeline([str(p) for p in excel_paths], jd, settings, progress,
                                         resume_paths=[str(p) for p in resume_paths], drive=drive)
            job.update(state="done", stage="Complete")
        except Exception as e:  # noqa: BLE001
            job.update(state="error", error=str(e))
        finally:
            shutil.rmtree(job_dir, ignore_errors=True)   # uploads are only needed during the run

    threading.Thread(target=work, daemon=True).start()
    return {"job_id": job_id}


def _own_job(request: Request, job_id: str):
    """Jobs are visible only to the browser session that started them."""
    job = JOBS.get(job_id)
    if not job or not secrets.compare_digest(job["sid"], request.state.sid):
        raise HTTPException(404, "Unknown job")
    return job


@app.get("/api/jobs/{job_id}")
def job_status(request: Request, job_id: str):
    job = _own_job(request, job_id)
    return {k: v for k, v in job.items() if k != "sid"}


@app.get("/api/jobs/{job_id}/download")
def download(request: Request, job_id: str):
    job = _own_job(request, job_id)
    if not job.get("result"):
        raise HTTPException(404, "Result not ready")
    p = Path(job["result"]["xlsx"])
    return FileResponse(p, filename=p.name,
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
