# FiscalGuard ZW

FiscalGuard helps Zimbabwean SMEs check supplier invoices before posting input VAT. Upload a PDF or receipt, inspect the fiscal identifiers and arithmetic, correct exceptions alongside the original, and export a ledger with USD and ZiG kept separate.

A supplier invoice may look complete but lack the identifiers needed to match a fiscal receipt in ZIMRA's Fiscalisation Data Management System (FDMS) with records used for tax administration in TaRMS. FiscalGuard identifies local inconsistencies for an accountant to investigate. **Local approval does not establish that ZIMRA received a receipt, authenticate a QR signature or guarantee VAT eligibility.** The application has no live FDMS or TaRMS connection.

## Run the web app

Use Python 3.12 and Node.js 24. The FastAPI entry point is `src/api.py`. The `backend/` directory holds reporting, API dependencies and the Render Dockerfile. The React and TypeScript app in `frontend/` uses Vite, Tailwind CSS, Framer Motion, Recharts and Lucide.

From the repository root on Debian or Ubuntu, run the following commands. On newer Ubuntu releases use `libzbar0t64` if needed.

```bash
sudo apt-get update
sudo apt-get install -y libzbar0 tesseract-ocr tesseract-ocr-eng
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q
python -m uvicorn src.api:app --reload --port 8100
```

In a second terminal, start Vite from the repository root.

```bash
cd frontend
npm ci
npm run build
npm run dev
```

Open http://localhost:5173. Vite proxies `/api` to port 8100. The API reference is at http://127.0.0.1:8100/docs. To run the legacy prototype separately use `streamlit run src/app.py`.

- The empty overview illustrates a fictional workspace. Your first saved audit replaces the illustration. Run any of the 12 Sample Invoices without a key. For a review exercise, open sample 09 and enter the fictional device ID `30009` before saving. For actual missing details request a corrected document from the supplier.
- Live Scanner defaults to offline extraction. Its sweep and three stages simulate progress while the API processes the file. Results come from the ledger. Click the preview to enlarge it. In Exception Triage, correct fields and lines, verify confidence and revalidate or reject. A correction must pass every rule to gain manual approval.
- The chart groups approved VAT by original audit day in Harare. The gauge excludes rejected records. Pending is normally zero because ingestion commits all stages together. Tax Copilot uses local rules and the selected or latest invoice. Today's risk sums VAT on still-flagged audits created today in each supported currency. Saved samples count toward dashboard totals. Use a separate browser profile for demos.
- Ledger → Export CSV includes approved and manually approved non-sample invoices. Sample CSV is separate. Map the date, supplier, invoice number, TIN, currency, subtotal, VAT and total columns to your Pastel or QuickBooks import template. Preserve identifiers as text. Direct import has not been certified.

## Deploy a free demo

Use fictional data. Free availability depends on plan eligibility. Vercel Hobby is for personal, non-commercial projects. Check the [Hobby terms](https://vercel.com/docs/plans/hobby) before business use. [Render Free](https://render.com/docs/free) can spin down when idle and its filesystem is ephemeral. SQLite records and originals can disappear on restart, redeploy or spin-down.

1. In Render select **New → Web Service** and connect `lincoln-bot/fiscalguard-zw` on `main`. Choose **Docker** and **Free**. Leave Root Directory empty, set Dockerfile Path to `./backend/Dockerfile` and Docker Build Context Directory to `.`. Leave the Docker command empty. The image installs ZBar and Tesseract and runs `uvicorn src.api:app` on Render's `PORT`. Set Health Check Path to `/`. Deploy and copy the public service origin, for example `https://your-api.onrender.com`.
2. In Vercel select **Add New → Project** and import the same repository. Select **Hobby** if eligible, set Root Directory to `frontend`, framework to **Vite**, Node.js to **24.x**, install command to `npm ci`, build command to `npm run build` and output directory to `dist`. Set the production environment variable `VITE_API_URL` to the Render origin without a trailing slash or `/api`. Deploy.
3. Check that the Render service root (`/`) returns `{"status":"ok","service":"FiscalGuard ZW API"}`. The API allows requests from any origin, including Vercel previews, with CORS credentials disabled. If the API origin changes, update Vercel and rebuild the frontend.
4. Load the Vercel URL, allow time for a cold start and run sample 01. Verify approval, then run sample 09 and check Exception Triage. Keep paid provider keys off a public demo. CORS does not prevent direct API usage.

## REST API

Use a random UUID v4 as the `X-Workspace` header for all ledger and audit requests. Keep it private and reuse it across requests. To try the API locally with a new workspace, run the following in the activated Python environment.

```bash
workspace=$(python -c 'import uuid; print(uuid.uuid4())')
curl -X POST -H "X-Workspace: $workspace" http://localhost:8100/api/audit/sample/01-USD-valid.pdf
curl -H "X-Workspace: $workspace" http://localhost:8100/api/dashboard
```

| Method and route | Behavior |
| --- | --- |
| GET /api/dashboard?days=30 | KPIs, percentages, daily amounts, recent runs and sample filenames |
| POST /api/audit/upload?provider=Offline&force=false | Multipart field `file`. Providers are Offline, Gemini and OpenAI |
| POST /api/audit/sample/{sample_name} | Audit a bundled filename including its extension |
| GET /api/exceptions | Open flagged records |
| POST /api/exceptions/{id}/resolve | JSON with current `revision` and `edited` set to the complete extracted invoice or null to reject. Stale reviews return 409 |
| GET /api/ledger | All saved records in this workspace |
| GET /api/ledger/export | Posting CSV. Use `?samples=true` for approved samples only |

## Processing

```mermaid
flowchart LR
  A[PDF or image] --> B{SHA-256 already in workspace?}
  B -->|Yes| C[Existing record]
  B -->|No| D[PyMuPDF or Pillow + ZBar]
  D --> E[Demo QR, local text/OCR or selected vision provider]
  E --> F[Pydantic invoice]
  F --> G[FDMS fields + VAT checks]
  G -->|Pass| H[Approved]
  G -->|Fail| I[Clerk review]
  I -->|Edit and revalidate| G
  I -->|Reject| J[Rejected]
  H --> K[(SQLite audit ledger)]
  I --> K
  J --> K
  K --> L[React + CSV]
```

- Upload one receipt as an unlocked PDF or one PNG/JPEG, up to 12 MiB and 16 megapixels for images. React compresses photos over 1.5 MiB when possible. The ledger stores the uploaded copy, so retain the full-resolution original separately. Photo requests use JPEG quality 85 with a maximum side of 1600 pixels. PDF pages are sent in order as separate 200 DPI RGB PNG images. The combined PDF preview is limited to 24 megapixels. ZBar decodes the first readable QR. An unavailable ZBar library triggers a warning and extraction continues.
- Offline mode reads embedded PDF text or uses local Tesseract and English label patterns. It sends non-sample uploads for review even when arithmetic passes. Check all fields and net lines before confirming transcription. Setting reviewed confidence to 1 records your confirmation and still requires every validation rule to pass.
- To enable optional vision extraction set `GEMINI_API_KEY` or `OPENAI_API_KEY` in the process environment or Cloud secrets. See `.env.example` for names. Local .env files are not automatically loaded. Select the provider explicitly to send the rendered page externally. Gemini tries `gemini-3.8-flash` first and retries once with `gemini-2.5-flash` on API errors. Override the OpenAI model with `OPENAI_MODEL`. Model output and confidence estimates require oversight.
- For OpenRouter set `OPENAI_BASE_URL=https://openrouter.ai` (the SDK client is configured with `/api/v1` automatically), use an OpenRouter key in `OPENAI_API_KEY` and select a vision-capable `OPENAI_MODEL`. A failed extraction triggers attempts with `google/gemma-3-27b-it:free` and `mistralai/mistral-small-3.1-24b-instruct:free` on the configured endpoint. The native OpenAI endpoint does not serve these models. If all vision attempts fail, the API reports the primary HTTP status and distinct provider messages and leaves the ledger unchanged. Choose Offline explicitly for local OCR.
- Each audit returns `audit_summary` with a verdict, explanation and next step. These checks do not establish tax eligibility or confirm registration with ZIMRA.
- The configured screening profile uses a 10-digit TIN, 1–10 digit device ID, positive fiscal day and receipt counter up to nine digits and a 16-character hexadecimal verification code. All-zero identifiers fail. These are local assumptions to reconcile with supplier formats before rollout.
- The requested VAT profile uses 15% on standard net lines and excludes zero-rated and exempt lines. Decimal calculations check quantity times unit price, subtotal, VAT and grand total with a 0.02 tolerance. Mixed VAT receipts allow a 0.05 difference between subtotal plus VAT and the grand total. Confidence below 0.85 triggers review. Verify the applicable rates and rules for each tax period before business use.
- Successful ingestion stores the original, extraction and validation together with PENDING, EXTRACTED and APPROVED or FLAGGED history in a single transaction. Failed reads can be retried. Review preserves prior snapshots, checks for concurrent changes and records MANUALLY_APPROVED, FLAGGED or REJECTED. Identical bytes reuse the existing record even if renamed. To replace a cached audit, select the desired extraction method in Live Scanner, upload the same file and choose **Re-Scan Fresh** beside **Already audited**. This sends `force=true`, preserves the receipt ID and history, and increments the revision on success. Different scans of the same transaction require manual duplicate checks.

## Reproduce the evaluation

The 12 samples and expected records are committed. Regeneration replaces the generated examples and truth file.

```bash
python src/generate_samples.py
python tests/eval_pipeline.py
pytest -q
```

Measured locally with Python 3.12 on six PDFs and six PNGs.

| Check | Observed | Rate |
| --- | ---: | ---: |
| QR payload decoded | 12/12 | 100% |
| Exact structured record excluding raw QR | 12/12 | 100% |
| Correct approvals | 6/6 | 100% |
| Correct flags | 6/6 | 100% |
| Overall decision agreement | 12/12 | 100% |

The evaluation reads real files through the offline pipeline and SQLite, then compares with `data/ground_truth.json`. Only byte-identical bundled samples use the synthetic FG1 QR containing the invoice fields and simulated confidence. Cases include mixed tax treatment, VAT, subtotal and total errors, missing identifiers and a blurred receipt. This benchmark measures QR recovery and rule execution on controlled examples. It does **not** measure OCR accuracy, live model performance, blur detection or authenticity. Provider tests use mocks.

## Deployment and privacy

The default `fiscalguard.db` stores original documents and history unencrypted. The React client keeps a random workspace key in browser local storage. Clearing it loses access while records may remain on disk. Anyone with this key can access the workspace. This is demo isolation only. For private self-hosting set FISCALGUARD_DB to a writable persistent path. FISCALGUARD_WORKSPACE applies only to the legacy Streamlit app.

Use fictional data on public demos. Before processing sensitive documents, enforce authentication and user permissions upstream, restrict storage access, establish retention, encryption and backups, control provider access and verify local tax settings and export mappings with the responsible accountant. Review PyMuPDF licensing for your deployment.
