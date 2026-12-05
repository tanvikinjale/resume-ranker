"""Google Drive access (read-only) with an on-disk cache.

Two sign-in modes, picked from the OAuth client you provide (credentials.json or the
GOOGLE_OAUTH_CLIENT_JSON env var):
  * "web"     - a *Web application* client: every visitor signs in with their own Google
                account (redirect flow). Tokens live only in server memory, per browser session.
  * "desktop" - a *Desktop app* client: single-user local mode, token saved to token.json.
"""
import io
import json
import os
import re
import threading

import requests
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow, InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload

from .config import CACHE_DIR, CREDENTIALS_FILE, DEMO_MODE, TOKEN_FILE

SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
EXPORTS = {
    "application/vnd.google-apps.document": ("application/pdf", ".pdf"),
}
EXT = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "text/plain": ".txt",
}
_ID_PATTERNS = [r"[?&]id=([\w-]{10,})", r"/d/([\w-]{10,})", r"^([\w-]{25,})$"]
_lock = threading.Lock()
os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")


def extract_file_id(url: str):
    for p in _ID_PATTERNS:
        m = re.search(p, url or "")
        if m:
            return m.group(1)
    return None


# ---------- OAuth client config ----------
def client_config():
    """Return (kind, config) where kind is 'web', 'installed' or None."""
    cid, secret = os.getenv("GOOGLE_CLIENT_ID", "").strip(), os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    if cid and secret:  # simplest: a Web application client's ID + secret
        return "web", {"web": {
            "client_id": cid, "client_secret": secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
        }}
    raw = os.getenv("GOOGLE_OAUTH_CLIENT_JSON", "").strip()
    if not raw and CREDENTIALS_FILE.exists():
        raw = CREDENTIALS_FILE.read_text()
    if not raw:
        return None, None
    cfg = json.loads(raw)
    for kind in ("web", "installed"):
        if kind in cfg:
            return kind, cfg
    return None, None


def auth_mode():
    kind, _ = client_config()
    if kind == "web":
        return "web"
    if kind == "installed" and not DEMO_MODE:
        return "desktop"
    return "off"


# ---------- desktop (single-user, local) ----------
def desktop_status():
    return {"credentials_present": CREDENTIALS_FILE.exists(), "connected": TOKEN_FILE.exists()}


def get_credentials(interactive=True):
    creds = None
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    else:
        if not interactive:
            raise RuntimeError("Google Drive not connected. Click 'Connect Google Drive' first.")
        kind, cfg = client_config()
        if kind != "installed":
            raise RuntimeError(
                "No Desktop OAuth client found. Save a 'Desktop app' OAuth client as credentials.json."
            )
        flow = InstalledAppFlow.from_client_config(cfg, SCOPES)
        creds = flow.run_local_server(port=0, open_browser=True)
    TOKEN_FILE.write_text(creds.to_json())
    return creds


# ---------- web (per visitor) ----------
def _allow_http_for_localhost(redirect_uri):
    # oauthlib refuses plain http; allow it only for local development
    if redirect_uri.startswith(("http://localhost", "http://127.0.0.1")):
        os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"


def start_web_flow(redirect_uri):
    """Return (authorization_url, state, code_verifier) to store in the visitor's session."""
    _, cfg = client_config()
    flow = Flow.from_client_config(cfg, SCOPES, redirect_uri=redirect_uri, autogenerate_code_verifier=True)
    url, state = flow.authorization_url(access_type="offline", include_granted_scopes="true",
                                        prompt="consent")
    return url, state, flow.code_verifier


def finish_web_flow(redirect_uri, state, code_verifier, authorization_response):
    _, cfg = client_config()
    _allow_http_for_localhost(redirect_uri)
    flow = Flow.from_client_config(cfg, SCOPES, state=state, redirect_uri=redirect_uri)
    flow.code_verifier = code_verifier
    flow.fetch_token(authorization_response=authorization_response)
    return flow.credentials


def account_email(creds):
    svc = build("drive", "v3", credentials=creds, cache_discovery=False)
    return svc.about().get(fields="user(emailAddress)").execute()["user"]["emailAddress"]


def revoke(creds):
    token = getattr(creds, "refresh_token", None) or getattr(creds, "token", None)
    if token:
        try:
            requests.post("https://oauth2.googleapis.com/revoke", params={"token": token}, timeout=10)
        except requests.RequestException:
            pass


# ---------- downloads ----------
class DriveClient:
    def __init__(self, creds=None, interactive=True, verify_cached_access=False):
        """creds: a visitor's credentials (web mode). Otherwise the local desktop token is used.
        verify_cached_access: on a shared server, confirm the caller can open a file before
        serving it from the cache, so one visitor never gets another visitor's files."""
        self._creds = creds or get_credentials(interactive)
        self._verify = verify_cached_access
        self._local = threading.local()

    @property
    def service(self):
        # googleapiclient services are not thread-safe: one per thread
        if not hasattr(self._local, "svc"):
            self._local.svc = build("drive", "v3", credentials=self._creds, cache_discovery=False)
        return self._local.svc

    def _meta(self, fid):
        return self.service.files().get(fileId=fid, fields="mimeType,name", supportsAllDrives=True).execute()

    def download(self, url: str):
        """Return local cached path for the resume file. Raises with a readable message."""
        fid = extract_file_id(url)
        if not fid:
            raise ValueError("No valid Drive link")
        try:
            meta = self._meta(fid) if self._verify else None   # permission check for this caller
            cached = list(CACHE_DIR.glob(f"{fid}.*"))
            if cached:
                return cached[0]
            meta = meta or self._meta(fid)
            mime = meta["mimeType"]
            if mime in EXPORTS:
                export_mime, ext = EXPORTS[mime]
                req = self.service.files().export_media(fileId=fid, mimeType=export_mime)
            else:
                ext = EXT.get(mime) or ("." + meta["name"].rsplit(".", 1)[-1].lower()
                                        if "." in meta["name"] else ".bin")
                req = self.service.files().get_media(fileId=fid, supportsAllDrives=True)
            buf = io.BytesIO()
            dl = MediaIoBaseDownload(buf, req)
            done = False
            while not done:
                _, done = dl.next_chunk()
        except HttpError as e:
            code = e.resp.status
            msg = {404: "File not found or no access", 403: "Access denied"}.get(code, f"Drive error {code}")
            raise RuntimeError(msg) from None
        path = CACHE_DIR / f"{fid}{ext}"
        with _lock:
            path.write_bytes(buf.getvalue())
        return path
