"""Google Drive access via OAuth (read-only) with an on-disk cache."""
import io
import re
import threading

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload

from .config import CACHE_DIR, CREDENTIALS_FILE, TOKEN_FILE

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


def extract_file_id(url: str):
    for p in _ID_PATTERNS:
        m = re.search(p, url or "")
        if m:
            return m.group(1)
    return None


def auth_status():
    return {
        "credentials_present": CREDENTIALS_FILE.exists(),
        "connected": TOKEN_FILE.exists(),
    }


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
        if not CREDENTIALS_FILE.exists():
            raise RuntimeError(
                "credentials.json missing. Create an OAuth 'Desktop app' client in Google Cloud "
                "Console (Drive API enabled) and save it as credentials.json in the project folder."
            )
        flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_FILE), SCOPES)
        creds = flow.run_local_server(port=0, open_browser=True)
    TOKEN_FILE.write_text(creds.to_json())
    return creds


class DriveClient:
    def __init__(self, interactive=True):
        self._creds = get_credentials(interactive)
        self._local = threading.local()

    @property
    def service(self):
        # googleapiclient services are not thread-safe: one per thread
        if not hasattr(self._local, "svc"):
            self._local.svc = build("drive", "v3", credentials=self._creds, cache_discovery=False)
        return self._local.svc

    def download(self, url: str):
        """Return local cached path for the resume file. Raises with a readable message."""
        fid = extract_file_id(url)
        if not fid:
            raise ValueError("No valid Drive link")
        cached = list(CACHE_DIR.glob(f"{fid}.*"))
        if cached:
            return cached[0]
        try:
            meta = self.service.files().get(fileId=fid, fields="mimeType,name",
                                            supportsAllDrives=True).execute()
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
