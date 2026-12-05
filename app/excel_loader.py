"""Load one or more Google-Form Excel exports into a single normalized candidate list."""
import re
from pathlib import Path

import pandas as pd

# canonical field -> list of regexes matched against normalized header text
ALIASES = {
    "name": [r"^(full )?name$", r"candidate name", r"student name"],
    "email": [r"e ?mail"],
    "phone": [r"contact", r"phone", r"mobile"],
    "branch": [r"branch", r"department", r"stream"],
    "prn": [r"^prn$", r"roll", r"enrol"],
    "passout_year": [r"pass ?out", r"graduation year", r"batch"],
    "tenth": [r"^10th"],
    "twelfth": [r"^12th.*(%|percent)", r"^12th$"],
    "cgpa": [r"cgp", r"gpa", r"pointer"],
    "be_percent": [r"(be|b ?tech).*(%|percent)", r"aggregate %"],
    "resume_url": [r"resume", r"\bcv\b"],
}


def _norm(h: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[_./()]", " ", str(h))).strip().lower()


def _map_columns(columns):
    mapping = {}
    for col in columns:
        n = _norm(col)
        for field, pats in ALIASES.items():
            if field in mapping.values():
                continue
            if any(re.search(p, n) for p in pats):
                # "12th / Diploma" (type) is not a percentage column
                if field == "twelfth" and "%" not in n and "percent" not in n and n != "12th":
                    continue
                mapping[col] = field
                break
    return mapping


def _num(v):
    try:
        if pd.isna(v):
            return None
        return float(str(v).replace("%", "").strip())
    except (ValueError, TypeError):
        return None


def load_candidates(paths):
    """Return (candidates, warnings). Each candidate is a dict with canonical keys."""
    candidates, warnings, seen = [], [], set()
    for path in paths:
        path = Path(path)
        xls = pd.ExcelFile(path)
        for sheet in xls.sheet_names:
            df = xls.parse(sheet)
            mapping = _map_columns(df.columns)
            if "resume_url" not in mapping.values():
                warnings.append(f"{path.name}/{sheet}: no Resume column found, skipped")
                continue
            for _, row in df.iterrows():
                c = {f: None for f in ALIASES}
                for col, field in mapping.items():
                    v = row[col]
                    c[field] = None if pd.isna(v) else v
                if not c["name"] and not c["resume_url"]:
                    continue
                c["name"] = str(c["name"] or "Unknown").strip().title()
                c["email"] = str(c["email"] or "").strip().lower()
                c["phone"] = str(c["phone"] or "").split(".")[0].strip()
                for k in ("tenth", "twelfth", "cgpa", "be_percent"):
                    c[k] = _num(c[k])
                c["resume_url"] = str(c["resume_url"] or "").strip()
                c["source_file"] = path.name
                c["base_dir"] = str(path.parent)  # resolves local resume paths like "resumes/x.pdf"
                key = c["email"] or c["phone"] or c["name"]
                if key in seen:
                    warnings.append(f"Duplicate skipped: {c['name']} ({path.name})")
                    continue
                seen.add(key)
                c["id"] = f"c{len(candidates) + 1}"
                candidates.append(c)
    return candidates, warnings


def candidates_from_files(paths, start_id=0):
    """Candidates from directly uploaded resume files (no Excel). Name is a placeholder
    from the filename; Gemini fills in the real name from the resume during scoring."""
    out = []
    for i, p in enumerate(paths, start_id + 1):
        p = Path(p)
        c = {f: None for f in ALIASES}
        c.update(
            id=f"c{i}",
            name=re.sub(r"[_\-]+", " ", p.stem).strip().title() or "Unknown",
            email="", phone="", resume_url=p.name, source_file="uploaded resume",
            base_dir=str(p.parent), name_from_resume=True,
        )
        out.append(c)
    return out
