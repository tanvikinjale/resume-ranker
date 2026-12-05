"""Shared Gemini client and retry helper."""
import random
import re
import time

import threading

from google import genai
from google.genai import types

_client = None


class ModelUnavailable(Exception):
    """The model hit its daily quota or no longer exists: switch to a fallback, don't retry."""


def client(settings):
    global _client
    if _client is None:
        if not settings.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY is not set in .env")
        # 90 s per request so a hung call can't stall the whole run
        _client = genai.Client(api_key=settings.gemini_api_key,
                               http_options=types.HttpOptions(timeout=90_000))
    return _client


class ModelChain:
    """Primary model first, then fallbacks once a model is out of daily quota (thread-safe)."""

    def __init__(self, models, log=lambda m: None):
        self.models = list(dict.fromkeys(m for m in models if m))
        self.idx = 0
        self.log = log
        self._lock = threading.Lock()

    def current(self):
        with self._lock:
            if self.idx >= len(self.models):
                raise RuntimeError("All Gemini models are out of free-tier quota for today: "
                                   + ", ".join(self.models))
            return self.models[self.idx]

    def exhaust(self, model, reason):
        with self._lock:
            if self.idx < len(self.models) and self.models[self.idx] == model:
                self.idx += 1
                nxt = self.models[self.idx] if self.idx < len(self.models) else "none left"
                self.log(f"{model} unavailable ({reason}); switching to {nxt}")

    def call(self, fn):
        """fn(model) -> result. Moves down the chain on daily quota / missing model."""
        while True:
            model = self.current()
            try:
                return fn(model), model
            except ModelUnavailable as e:
                self.exhaust(model, str(e))


def with_retry(fn, attempts=8):
    for i in range(attempts):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if "PerDay" in msg:
                raise ModelUnavailable("daily quota reached") from None
            if "404" in msg and "NOT_FOUND" in msg:
                raise ModelUnavailable("model not found") from None
            retryable = any(s in msg for s in ("429", "RESOURCE_EXHAUSTED", "503", "UNAVAILABLE", "500", "DEADLINE"))
            if not retryable or i == attempts - 1:
                raise
            # honour the server's suggested delay ("retry in 10.4s") when present
            m = re.search(r"retry in ([\d.]+)s", msg, re.I) or re.search(r"'retryDelay': '(\d+)s'", msg)
            wait = float(m.group(1)) + 2 if m else min(60, 2 ** i * 2)
            time.sleep(wait + random.random())
