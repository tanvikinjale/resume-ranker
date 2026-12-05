"""Turn resume / JD files into plain text."""
import logging
import re
from pathlib import Path

logging.getLogger("pdfminer").setLevel(logging.ERROR)  # silence noisy FontBBox warnings

MIN_TEXT_CHARS = 200


def _clean(t: str) -> str:
    t = t.replace("\x00", " ").replace("\r\n", "\n").replace("\r", "\n")  # same text on Windows & Linux
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def pdf_text(path: Path) -> str:
    text = ""
    try:
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            text = "\n".join((p.extract_text() or "") for p in pdf.pages)
    except Exception:
        pass
    if len(text.strip()) < MIN_TEXT_CHARS:
        try:
            from pypdf import PdfReader
            alt = "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)
            if len(alt) > len(text):
                text = alt
        except Exception:
            pass
    return _clean(text)


def docx_text(path: Path) -> str:
    import docx
    d = docx.Document(str(path))
    parts = [p.text for p in d.paragraphs]
    for table in d.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text for c in row.cells))
    return _clean("\n".join(parts))


def extract_text(path: Path) -> str:
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".pdf":
        return pdf_text(path)
    if ext == ".docx":
        return docx_text(path)
    if ext in (".txt", ".md"):
        return _clean(path.read_text(encoding="utf-8", errors="ignore"))
    raise ValueError(f"Unsupported file type {ext}")


def is_scanned(text: str) -> bool:
    return len(text) < MIN_TEXT_CHARS
