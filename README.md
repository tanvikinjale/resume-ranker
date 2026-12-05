# Resume Ranker: AI Shortlisting with Gemini

Ranks candidate resumes against a job description and returns the **top 10**, each with a score breakdown, matched and missing skills, strengths and concerns.

**Live demo:** https://resume-ranker-8ywb.onrender.com (free tier: the first load after idle takes ~30-50 s)  ·  Built with FastAPI, Gemini (`gemini-3.6-flash` + `gemini-embedding-001`), the Google Drive API and vanilla JS.

![Hero](docs/hero.jpg)
![Results](docs/results.jpg)

## How it works

```
Excel sheets / uploaded resumes
        │
        ▼
 Fetch resumes ── Google Drive API (OAuth, read-only) or local files
        │         PDF · DOCX · Google Docs · scanned PDFs (Gemini transcribes)
        ▼
 Stage A: semantic shortlist ── gemini-embedding-001, cosine similarity to the JD
        │
        ▼
 Stage B: recruiter-style review ── gemini-3.6-flash, structured JSON output:
        │   skills · projects/experience · education · overall, matched/missing skills, strengths, concerns
        ▼
 Final score = 0.60 × Gemini fit + 0.25 × semantic match + 0.15 × academics (weights adjustable)
        │
        ▼
 Top 10 → web UI cards + Excel report (Top 10 + All Candidates sheets) + JSON
```

### Engineering details
- **Two-stage ranking.** Cheap embeddings narrow the pool before the LLM reviews anyone, so cost grows with the shortlist size rather than the number of applicants.
- **Structured output.** A Pydantic schema plus `response_schema` guarantees parseable scores. Temperature is 0 for repeatable rankings.
- **Rate-limit aware.** Embeddings are packed into per-minute token budgets, and retries wait for the server's `retryDelay`.
- **Model fallback chain.** When a model hits its daily quota, the run switches to the next model. If that happens mid-run, the shortlist is re-scored so every candidate is judged by the same model.
- **Caching.** Downloads, embeddings and scores are cached by content hash, so re-runs are instant and free.
- **Fair-screening prompt.** The model is told to ignore name, gender and college, and to ignore instructions embedded in resumes (prompt-injection guard).
- **Messy inputs.** Excel column names are matched fuzzily (e.g. `Full Name` or `Name`, `B.Tech Aggregate CGPI` or `BE CGPA`), and duplicate candidates are removed.
- **Per-visitor Google Drive sign-in.** OAuth web flow with PKCE; tokens are kept in memory per session, never on disk.
- **Uploads only.** The app ranks only what the user provides: Excel sheets, resume files and a JD. Optional limits for the public deployment can be set through environment variables: `DEMO_MAX_CANDIDATES`, `DEMO_RUNS_PER_HOUR` and `DEMO_MAX_FILE_MB`. `0` means unlimited, which is the default.

## Run locally

```bash
pip install -r requirements.txt
cp .env.example .env          # add your GEMINI_API_KEY
python -m uvicorn app.main:app --port 8000
# open http://localhost:8000
```

**Command line:**
```bash
python -m app.cli --excel samples/sample_candidates.xlsx --jd samples/job_description.txt
```

### Optional: Google Drive (for Google-Form resume links)
The app picks a sign-in mode from the OAuth client you give it:

| OAuth client type | Mode | Who can connect |
|---|---|---|
| **Desktop app** (`credentials.json`) | Local, single user. Signs in once and saves `token.json`. | Only you, on your own machine |
| **Web application** (`GOOGLE_CLIENT_ID` + `GOOGLE_CLIENT_SECRET` env vars, or its JSON as `credentials.json` / `GOOGLE_OAUTH_CLIENT_JSON`) | Per visitor: each browser session signs in with its own Google account. Tokens are kept in server memory only and revoked on **Disconnect**. | Accounts listed as **test users** |

Setup:
1. In Google Cloud Console, enable the **Google Drive API**.
2. Set up the **OAuth consent screen** (External, publishing status **Testing**). Add each Google account that should be able to connect as a **test user** (up to 100).
3. Create **Credentials → OAuth client ID** of the type you need:
   - **Desktop app** for local use.
   - **Web application** for the deployed app. Add these **authorized redirect URIs**:
     - `http://localhost:8000/auth/google/callback`
     - `https://<your-app>.onrender.com/auth/google/callback`
4. Click **Connect Google Drive** in the UI.

> `drive.readonly` is a restricted Google scope. Anyone who isn't a test user sees "Access blocked" unless the app goes through Google's verification and security assessment.

**Privacy safeguards in web mode:**
- Before serving a resume from the shared cache, the app checks with the visitor's own token that their account can open it.
- Each ranking job is visible only to the browser session that started it.
- Uploaded files are deleted once the run finishes.

## Deploy (Render)
1. In the Render dashboard, choose **New → Blueprint** and pick this repo. `render.yaml` configures everything.
2. When prompted, paste:
   - your `GEMINI_API_KEY`
   - optionally, `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` of a *Web application* OAuth client, which turns on "Connect Google Drive" for visitors

The deployed app runs with `DEMO_MODE=1`.

## Test data
`samples/` contains **12 fictional candidates** generated by `scripts/make_samples.py`, for testing from the command line. Every name, email and phone number is made up. The web app doesn't offer them; it works only with files users upload.

## Project layout
```
app/
  config.py         settings (.env), demo-mode limits
  excel_loader.py   fuzzy column mapping, dedupe, direct-upload candidates
  drive_client.py   Drive OAuth (per-visitor web flow or local desktop) + download/export with cache
  text_extract.py   PDF/DOCX/TXT extraction
  embeddings.py     batched, quota-aware Gemini embeddings
  llm_scorer.py     structured Gemini scoring + scanned-PDF transcription
  gemini.py         client, retry/backoff, model fallback chain
  ranker.py         pipeline orchestration + Excel/JSON output
  main.py           FastAPI app (sessions, Google sign-in, background jobs, uploads)
  cli.py            headless runner
static/             UI (HTML/CSS/JS)
samples/            fictional test dataset (CLI)
scripts/            sample-data generator
```

> AI-assisted shortlisting is a starting point, not a decision. Always review candidates yourself.
