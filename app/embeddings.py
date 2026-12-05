"""Gemini embeddings with a JSON disk cache keyed by text hash."""
import hashlib
import json
import threading
import time

import numpy as np
from google.genai import types

from .config import CACHE_DIR
from .gemini import client, with_retry

_CACHE_FILE = CACHE_DIR / "embeddings.json"
_lock = threading.Lock()
_BATCH = 50
_MAX_CHARS = 6000  # gemini-embedding-001 input limit is ~2048 tokens
_TOKENS_PER_MIN = 24000  # stay under the 30k free-tier tokens/minute quota


def _load():
    if _CACHE_FILE.exists():
        try:
            return json.loads(_CACHE_FILE.read_text())
        except json.JSONDecodeError:
            return {}
    return {}


def embed(texts, task_type, settings):
    cache = _load()
    keys = [
        hashlib.sha256(f"{settings.gemini_embedding_model}|{task_type}|{t[:_MAX_CHARS]}".encode()).hexdigest()
        for t in texts
    ]
    missing = [i for i, k in enumerate(keys) if k not in cache]

    # Pack requests under a per-minute token budget (free tier: 30k tokens/min).
    batches, cur, cur_tok = [], [], 0
    for i in missing:
        tok = _est_tokens(texts[i][:_MAX_CHARS])
        if cur and (cur_tok + tok > _TOKENS_PER_MIN or len(cur) >= _BATCH):
            batches.append(cur)
            cur, cur_tok = [], 0
        cur.append(i)
        cur_tok += tok
    if cur:
        batches.append(cur)

    for n, idx in enumerate(batches):
        if n:
            time.sleep(62)  # let the per-minute window reset
        resp = with_retry(lambda: client(settings).models.embed_content(
            model=settings.gemini_embedding_model,
            contents=[texts[i][:_MAX_CHARS] for i in idx],
            config=types.EmbedContentConfig(task_type=task_type),
        ))
        for i, e in zip(idx, resp.embeddings):
            cache[keys[i]] = e.values
        with _lock:
            _CACHE_FILE.write_text(json.dumps(cache))
    return np.array([cache[k] for k in keys], dtype=np.float32)


def _est_tokens(text):
    return len(text) // 3 + 10  # conservative chars->tokens estimate


def cosine(query_vec, doc_mat):
    q = query_vec / (np.linalg.norm(query_vec) + 1e-9)
    d = doc_mat / (np.linalg.norm(doc_mat, axis=1, keepdims=True) + 1e-9)
    return d @ q
