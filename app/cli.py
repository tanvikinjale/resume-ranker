"""Headless run:  python -m app.cli --excel a.xlsx b.xlsx --jd "Full-Stack Software Engineer.pdf" """
import argparse

from .config import Settings
from .ranker import jd_from_file, run_pipeline


def main():
    ap = argparse.ArgumentParser(description="Rank resumes against a job description with Gemini")
    ap.add_argument("--excel", nargs="+", required=True)
    ap.add_argument("--jd", required=True, help="JD file (.pdf/.docx/.txt)")
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--shortlist", type=int, default=30)
    args = ap.parse_args()

    s = Settings(top_k=args.top, llm_shortlist=args.shortlist)

    def progress(kind, **kw):
        if kind == "stage":
            print(f"\n== {kw['stage']}")
        elif kind == "log":
            print("  " + kw["msg"])
        elif kind == "progress":
            print(".", end="", flush=True)

    res = run_pipeline(args.excel, jd_from_file(args.jd), s, progress)
    print("\n\nTOP", len(res["top"]))
    for c in res["top"]:
        print(f"{c['rank']:>2}. {c['name']:<28} {c['final_score']:>6}  {c['summary'][:80]}")
    print("\nExcel:", res["xlsx"])


if __name__ == "__main__":
    main()
