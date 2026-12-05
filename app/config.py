"""Central configuration. Secrets come from .env, never from source."""
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

CACHE_DIR = ROOT / "cache"
OUTPUT_DIR = ROOT / "output"
UPLOAD_DIR = ROOT / "uploads"
SAMPLES_DIR = ROOT / "samples"
CREDENTIALS_FILE = ROOT / "credentials.json"
TOKEN_FILE = ROOT / "token.json"
for _d in (CACHE_DIR, OUTPUT_DIR, UPLOAD_DIR):
    _d.mkdir(exist_ok=True)

# Public demo: no Google Drive, bundled fictional samples, upload caps and a per-IP rate limit.
DEMO_MODE = os.getenv("DEMO_MODE", "0").lower() in ("1", "true", "yes")
DEMO_MAX_CANDIDATES = int(os.getenv("DEMO_MAX_CANDIDATES", "15"))
DEMO_MAX_FILE_MB = float(os.getenv("DEMO_MAX_FILE_MB", "5"))
DEMO_RUNS_PER_HOUR = int(os.getenv("DEMO_RUNS_PER_HOUR", "3"))


@dataclass
class Settings:
    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", ""))
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-3.6-flash"))
    gemini_embedding_model: str = field(
        default_factory=lambda: os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
    )
    gemini_fallback_models: list = field(default_factory=lambda: [
        m.strip() for m in os.getenv("GEMINI_FALLBACK_MODELS",
                                     "gemini-3.5-flash-lite,gemini-3.1-flash-lite").split(",") if m.strip()
    ])
    top_k: int = 10
    llm_shortlist: int = 30          # how many embedding-ranked candidates get LLM scoring
    llm_concurrency: int = 2         # free tier has low requests/minute limits
    w_llm: float = 0.60
    w_embed: float = 0.25
    w_academic: float = 0.15
    max_resume_chars: int = 15000
    max_candidates: int = 0          # 0 = unlimited (public demo sets a cap)
    drive_enabled: bool = True

    def model_chain(self):
        return [self.gemini_model, *self.gemini_fallback_models]

    def normalized_weights(self):
        total = self.w_llm + self.w_embed + self.w_academic or 1.0
        return self.w_llm / total, self.w_embed / total, self.w_academic / total
