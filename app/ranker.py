"""End-to-end pipeline: Excel -> Drive -> text -> embeddings -> Gemini scoring -> top K."""
import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from . import embeddings, llm_scorer
from .config import CACHE_DIR, OUTPUT_DIR, Settings
from .drive_client import DriveClient, extract_file_id
from .excel_loader import candidates_from_files, load_candidates
from .gemini import ModelChain
from .text_extract import extract_text, is_scanned

_SCORE_CACHE = CACHE_DIR / "scores.json"
_score_lock = threading.Lock()


def _noop(*_a, **_k):
    pass


def _academic(c):
    if c.get("cgpa") and 0 < c["cgpa"] <= 10:
        return c["cgpa"] * 10
    if c.get("be_percent") and 0 < c["be_percent"] <= 100:
        return c["be_percent"]
    return None


def _score_key(jd_text, resume_text, model):
    return hashlib.sha256(f"{model}|{jd_text}|{resume_text}".encode()).hexdigest()


def _read_scores():
    with _score_lock:
        return json.loads(_SCORE_CACHE.read_text()) if _SCORE_CACHE.exists() else {}


def _fully_cached_model(jd_text, texts, models):
    """First model in the chain that already has cached scores for every resume (no API calls needed)."""
    cache = _read_scores()
    for m in models:
        if all(_score_key(jd_text, t, m) in cache for t in texts):
            return m
    return None


def _cached_score(jd_text, resume_text, settings, model):
    key = _score_key(jd_text, resume_text, model)
    cache = _read_scores()
    if key in cache:
        return cache[key]
    result = llm_scorer.score_resume(jd_text, resume_text, settings, model).model_dump()
    with _score_lock:
        cache = json.loads(_SCORE_CACHE.read_text()) if _SCORE_CACHE.exists() else {}
        cache[key] = result
        _SCORE_CACHE.write_text(json.dumps(cache))
    return result


def _resolve_local(c):
    """Resume given as a local path (relative to its Excel file / upload folder)."""
    base = Path(c.get("base_dir") or ".").resolve()
    p = (base / c["resume_url"]).resolve()
    if base not in p.parents or not p.is_file():  # no escaping the folder
        raise FileNotFoundError("Resume file not found")
    return p


def run_pipeline(excel_paths, jd_text, settings: Settings = None, progress=_noop, resume_paths=(),
                 drive=None):
    """drive: a connected DriveClient (web sign-in). If None and settings.drive_enabled,
    the local desktop sign-in is used."""
    settings = settings or Settings()
    log = lambda m: progress("log", msg=m)  # noqa: E731
    chain = ModelChain(settings.model_chain(), log)

    # 1. Load
    progress("stage", stage="Reading candidates")
    candidates, warnings = load_candidates(excel_paths) if excel_paths else ([], [])
    for w in warnings:
        log(w)
    if resume_paths:
        candidates += candidates_from_files(resume_paths, start_id=len(candidates))
    log(f"Loaded {len(candidates)} unique candidates")
    if not candidates:
        raise RuntimeError("No candidates found")
    if settings.max_candidates and len(candidates) > settings.max_candidates:
        raise RuntimeError(f"The demo is limited to {settings.max_candidates} candidates per run "
                           f"(got {len(candidates)}).")

    # 2. Download / read resumes
    uses_drive = any(extract_file_id(c["resume_url"]) and "drive.google" in c["resume_url"]
                     for c in candidates)
    progress("stage", stage="Fetching resumes", total=len(candidates))
    if uses_drive and drive is None:
        if settings.drive_enabled:
            drive = DriveClient(interactive=True)
        else:
            log("Google Drive is not connected; rows with Drive links will be skipped. "
                "Click 'Connect Google Drive' to include them.")

    def fetch(c):
        try:
            if "drive.google" in c["resume_url"]:
                if drive is None:
                    raise RuntimeError("Google Drive not connected")
                path = drive.download(c["resume_url"])
            else:
                path = _resolve_local(c)
            text = extract_text(path)
            if is_scanned(text) and path.suffix.lower() == ".pdf":
                text, _ = chain.call(lambda m: llm_scorer.transcribe_pdf(path, settings, m))
            if not text:
                raise RuntimeError("Resume has no readable text")
            c["resume_text"], c["status"] = text, "ok"
        except Exception as e:  # noqa: BLE001
            c["resume_text"], c["status"] = "", f"error: {e}"

    done = 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        for _ in as_completed([ex.submit(fetch, c) for c in candidates]):
            done += 1
            progress("progress", done=done)
    ok = [c for c in candidates if c["status"] == "ok"]
    log(f"Fetched {len(ok)}/{len(candidates)} resumes")
    for c in candidates:
        if c["status"] != "ok":
            log(f"{c['name']}: {c['status']}")
    if not ok:
        raise RuntimeError("No resumes could be read. Check the files or Drive access.")

    # 3. Embedding similarity
    progress("stage", stage="Computing semantic similarity", total=1)
    jd_vec = embeddings.embed([jd_text], "RETRIEVAL_QUERY", settings)[0]
    doc_mat = embeddings.embed([c["resume_text"] for c in ok], "RETRIEVAL_DOCUMENT", settings)
    sims = embeddings.cosine(jd_vec, doc_mat)
    lo, hi = float(sims.min()), float(sims.max())
    for c, s in zip(ok, sims):
        c["embedding_sim"] = round(float(s), 4)
        c["embedding_score"] = round(float(100 * (s - lo) / (hi - lo)), 1) if hi > lo else 100.0
    progress("progress", done=1)

    # 4. LLM scoring on shortlist
    ok.sort(key=lambda c: c["embedding_score"], reverse=True)
    shortlist = ok[: max(settings.llm_shortlist, settings.top_k)]
    progress("stage", stage=f"Gemini evaluating top {len(shortlist)} resumes", total=len(shortlist))

    cached_model = _fully_cached_model(
        jd_text, [c["resume_text"][: settings.max_resume_chars] for c in shortlist], chain.models)
    if cached_model:
        log(f"All scores found in cache ({cached_model})")
        chain = ModelChain([cached_model], log)

    def score(c, model=None):
        text = c["resume_text"][: settings.max_resume_chars]
        try:
            if model:  # forced model (consistency re-score)
                c["llm"], c["scored_by"] = _cached_score(jd_text, text, settings, model), model
            else:
                c["llm"], c["scored_by"] = chain.call(lambda m: _cached_score(jd_text, text, settings, m))
        except Exception as e:  # noqa: BLE001
            c["llm"], c["scored_by"] = None, None
            c["status"] = f"scoring error: {str(e)[:120]}"

    done = 0
    with ThreadPoolExecutor(max_workers=settings.llm_concurrency) as ex:
        for _ in as_completed([ex.submit(score, c) for c in shortlist]):
            done += 1
            progress("progress", done=done)

    # If a fallback kicked in mid-run, re-score earlier resumes with the final model
    # so every candidate is judged by the same model.
    final_model = chain.current()
    stale = [c for c in shortlist if c.get("scored_by") and c["scored_by"] != final_model]
    if stale:
        progress("stage", stage=f"Re-scoring {len(stale)} resumes with {final_model} for consistency",
                 total=len(stale))
        done = 0
        with ThreadPoolExecutor(max_workers=settings.llm_concurrency) as ex:
            for _ in as_completed([ex.submit(score, c, final_model) for c in stale]):
                done += 1
                progress("progress", done=done)
    log(f"Scored with {final_model}")
    for c in shortlist:
        if c.get("name_from_resume") and (c.get("llm") or {}).get("candidate_name"):
            c["name"] = c["llm"]["candidate_name"].strip().title()

    # 5. Final score
    w_llm, w_emb, w_acad = settings.normalized_weights()
    for c in candidates:
        llm = (c.get("llm") or {}).get("overall")
        acad = _academic(c)
        if c["status"] != "ok" or llm is None:
            c["final_score"] = None
            continue
        acad_val = acad if acad is not None else 50.0
        c["academic_score"] = round(acad_val, 1)
        c["final_score"] = round(w_llm * llm + w_emb * c["embedding_score"] + w_acad * acad_val, 2)

    ranked = sorted([c for c in candidates if c["final_score"] is not None],
                    key=lambda c: c["final_score"], reverse=True)
    for i, c in enumerate(ranked, 1):
        c["rank"] = i
    top = ranked[: settings.top_k]

    stats = {
        "total": len(candidates),
        "fetched": len(ok),
        "scored": len(ranked),
        "top_k": len(top),
        "model": final_model,
    }
    xlsx, js = write_outputs(top, candidates, stats)
    log(f"Saved {xlsx.name}")
    return {"top": [public_view(c) for c in top], "all": [public_view(c) for c in candidates],
            "stats": stats, "xlsx": str(xlsx), "json": str(js)}


def public_view(c):
    llm = c.get("llm") or {}
    return {
        "rank": c.get("rank"),
        "name": c["name"], "email": c["email"], "phone": c["phone"], "branch": c.get("branch"),
        "cgpa": c.get("cgpa"), "be_percent": c.get("be_percent"), "source_file": c["source_file"],
        "resume_url": c["resume_url"], "status": c["status"],
        "final_score": c.get("final_score"), "llm_overall": llm.get("overall"),
        "skills_match": llm.get("skills_match"), "experience_projects": llm.get("experience_projects"),
        "education_fit": llm.get("education_fit"), "embedding_score": c.get("embedding_score"),
        "academic_score": c.get("academic_score"),
        "matched_skills": llm.get("matched_skills", []), "missing_skills": llm.get("missing_skills", []),
        "strengths": llm.get("strengths", ""), "concerns": llm.get("concerns", ""),
        "summary": llm.get("one_line_summary", ""),
        "scored_by": c.get("scored_by"),
    }


COLUMNS = [
    ("Rank", "rank", 7), ("Name", "name", 26), ("Email", "email", 30), ("Phone", "phone", 14),
    ("Branch", "branch", 9), ("CGPA", "cgpa", 7), ("Final Score", "final_score", 11),
    ("Gemini Fit", "llm_overall", 10), ("Skills", "skills_match", 8), ("Projects/Exp", "experience_projects", 12),
    ("Education", "education_fit", 10), ("Semantic", "embedding_score", 10),
    ("Matched Skills", "matched_skills", 40), ("Missing Skills", "missing_skills", 32),
    ("Summary", "summary", 50), ("Strengths", "strengths", 50), ("Concerns", "concerns", 50),
    ("Resume", "resume_url", 40), ("Source File", "source_file", 28), ("Scored By", "scored_by", 22), ("Status", "status", 22),
]


def _write_sheet(ws, rows):
    hdr_fill = PatternFill("solid", fgColor="000000")
    ws.append([c[0] for c in COLUMNS])
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = hdr_fill
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for r in rows:
        v = public_view(r)
        ws.append([", ".join(v[k]) if isinstance(v[k], list) else v[k] for _, k, _ in COLUMNS])
    for i, (_, _, w) in enumerate(COLUMNS, 1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = w
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = ws.dimensions


def write_outputs(top, candidates, stats):
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    wb = Workbook()
    ws = wb.active
    ws.title = f"Top {len(top)}"
    _write_sheet(ws, top)
    ranked_all = sorted(candidates, key=lambda c: (c.get("final_score") is None, -(c.get("final_score") or 0)))
    _write_sheet(wb.create_sheet("All Candidates"), ranked_all)
    xlsx = OUTPUT_DIR / f"top{len(top)}_{ts}.xlsx"
    wb.save(xlsx)
    js = OUTPUT_DIR / f"top{len(top)}_{ts}.json"
    js.write_text(json.dumps({"stats": stats, "top": [public_view(c) for c in top]}, indent=2))
    return xlsx, js


def jd_from_file(path: Path) -> str:
    return extract_text(path)
