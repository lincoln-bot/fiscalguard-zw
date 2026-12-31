# 🛡️ FiscalGuard ZW

**FiscalGuard ZW helps Zimbabwean finance teams reconcile supplier receipts against a monthly TaRMS input tax schedule.** The Accountant Work Queue separates USD and ZiG, highlights missing fiscal details and shows the next action for each invoice.

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB)
![FastAPI](https://img.shields.io/badge/FastAPI-009688)
![React + Vite + Tailwind](https://img.shields.io/badge/React%20%2B%20Vite%20%2B%20Tailwind-155e75)
![Pydantic v2](https://img.shields.io/badge/Pydantic-v2-E92063)
![SQLite](https://img.shields.io/badge/SQLite-003B57)
![PWA](https://img.shields.io/badge/PWA-installable-5436aa)

## Local demo and architecture

| Local web app / PWA | Interactive FastAPI Docs (`/docs`) | Demo Walkthrough |
| --- | --- | --- |
| [Local app](http://localhost:5173) | [Local docs](http://127.0.0.1:8100/docs) | [Watch the queue](assets/fiscalguard_demo.mp4) · [Try two invoices](#demo-walkthrough) |

[Architecture](#architecture) · [Verified results](#verified-results) · [Quickstart](#local-quickstart) · [API reference](docs/api.md) · [Deployment](docs/deployment.md)

## Why invoice matching matters

A printed receipt can balance even when the supplier has left off the fiscal device ID. Without a matching fiscal record in ZIMRA’s Fiscalisation Data Management System (FDMS), a buyer may lose an input VAT deduction when reconciling records for TaRMS. Mixing USD and ZiG amounts in a spreadsheet can hide the shortfall.

For example, [sample 01](data/sample_invoices/01-USD-valid.pdf) records **USD 41.00 net + USD 6.15 VAT = USD 47.15**. The ledger keeps that VAT separate from ZiG. A missing device ID would send the receipt to review even if every amount balanced.

> **Scope** — **Passed checks** describes local validation. **Ready to claim** also requires a unique match in the imported schedule, compatible currency and a VAT difference of at most 0.05. FiscalGuard has no live FDMS or TaRMS connection. It cannot authenticate QR signatures, determine legal eligibility or submit claims. Confirm the applicable rules for each invoice date.

## Demo walkthrough

The recorded video uses seeded synthetic records with extraction mocked. It demonstrates navigation, not live OCR.

After [local setup](#local-quickstart), sign in with your personal administrator key in a separate sample workspace. Set the demo buyer TIN to `2000123456`. They count toward the monthly totals. No provider key is needed.

1. Choose VAT period `2025-10`. Under **Add receipts**, select [sample 01](data/sample_invoices/01-USD-valid.pdf) and [sample 09](data/sample_invoices/09-USD-missing-device.pdf). Choose **Offline OCR** and **Process receipts**.
2. Use **Import TaRMS** with the [example CSV](docs/api.md#monthly-tarms-reconciliation). Sample 01 moves from **At risk** to **Ready to claim** with USD 6.15 VAT.
3. Open **Request new invoice** for sample 09. Compare the missing device ID with the original and copy the supplier message. Correct only transcription errors, giving a reason. Your account name identifies you in the audit log.
4. Choose **Export schedule** to download the entire period as CSV or Excel, including unresolved rows.

## Imports and filing

**Import TaRMS** accepts a single-sheet XLSX or CSV. **Export schedule** offers a reconciliation report and a separate draft from the original Excel file. The draft requires both editable columns named in [ZIMRA’s guidance](https://www.zimra.co.zw/public-notices/tax-corner?download=4523:taxman-corner-tax-invoice-management). It omits unresolved and non-claimable rows and caps each amount at the smaller of receipt VAT, schedule VAT and any existing claim. Review the draft in Excel before filing, especially credits, partial claims and rows marked No. Confirm the workbook layout with TaRMS. The app has no live filing connection.

Under **Import TaRMS → Compare bank or purchase records**, upload a normalized CSV or XLSX to download a separate comparison for the month. See [record formats](docs/api.md#record-comparisons).

## Architecture

### Ingestion and review

All receipts use the same extraction and validation rules. Monthly reconciliation runs after local validation and includes exceptions in the schedule export.

```mermaid
flowchart LR
    A["PDF or photo"] --> B{"SQLite<br/>SHA-256 hit?"}
    B -->|Yes| C["Reuse record"]
    B -->|New or forced| D["Render pages<br/>Decode QR via pyzbar"]
    D --> E["Vision API<br/>Model retries"]
    D --> F["PDF text<br/>or local OCR"]
    E --> H
    F --> H
    H["Pydantic + local rules<br/>USD / ZiG normalization<br/>FDMS field checks<br/>Net and gross VAT math"]
    H --> J[("SQLite<br/>audit history")]
    J -->|Approved| K["CSV export"]
    J -->|Flagged| L["Human review"]
    L -->|Correct| H
    L -->|Reject| J
```

### Live audit request

The sequence follows an online upload in the [Vercel and Render deployment](docs/deployment.md). Offline extraction skips the provider call.

```mermaid
sequenceDiagram
    participant UI as React PWA (Vercel)
    participant API as FastAPI (Render)
    participant AI as Vision provider
    participant DB as SQLite
    UI->>API: POST /api/audit/upload with file, provider and X-Workspace
    API->>DB: Look up workspace and SHA-256
    DB-->>API: Existing ID and revision or no match
    alt Duplicate without force
        API-->>UI: Existing audit with duplicate=true
    else New or forced audit
        API->>API: Render pages and decode QR locally
        loop Until valid extraction or models exhausted
            API->>AI: Send rendered images and invoice schema
            AI-->>API: Structured data or error
        end
        alt Extraction succeeded
            API->>API: Validate fiscal fields, currency and totals
            API->>DB: Commit invoice and history atomically
            DB-->>API: Saved record
            API-->>UI: APPROVED or FLAGGED with reasons and next step
        else Extraction failed
            API-->>UI: Provider error, ledger unchanged
        end
    end
```

## Phase 1 validation

Use synthetic data only. [Phase 0](docs/phase-0.md) records the original failures and source checks. Workspace reads require sign-in on the Phase 5 branch. This application performs local checks against uploaded documents and imported schedules. It has no live FDMS or TaRMS connection.

### Checking a receipt

- **Unit prices.** For a 2026 invoice, two units at 5.00 with a printed total of 10.00 can reconcile to 8.66 net and 1.34 VAT. If the prices are exclusive, 10.00 net plus 1.55 VAT reconciles to 11.55. A gross subtotal requires the printed line sum and final total to support that reading. Stored amounts are never rewritten by the comparison.
- **Printed tax rows.** The offline reader accepts separate rows in rate, net, VAT and optional gross order, for example `15.5% 8.66 1.34 10.00`. Reviewers can correct those values. Rows drive the comparison to invoice totals. Each row is also checked against its own group of lines, invoice-date rate and printed gross. Incomplete, duplicated, ambiguous and contradictory rows require review. Use separate zero-rated and exempt classifications when both occur.
- **Rounding.** The local screen uses decimal half-up cents. VAT must match either rounded aggregate tax or the sum of individually rounded taxes. A line can contribute up to half a cent of rounding before summation. For example, two 0.04 standard lines in 2026 can show 0.02 line-rounded VAT or 0.01 aggregate VAT. When a table is present the invoice VAT must match the printed table exactly. Ordinary standard-only receipts without a table retain the existing 0.10 line extension and 0.02 subtotal and total margins. Mixed and table checks use exact cents. These margins are product settings, not ZIMRA allowances.
- **Adjustments.** Keep signed line or bill discounts as separate rows in the relevant tax group. A mixed bill discount needs a printed or reviewed allocation. Service charges, levies, tips and deposits need an explicit classification. Use “Outside VAT subtotal” only for a separately identified amount added after the VAT subtotal. Signed rounding adjustments apply to the final total. Unclear classifications and unsigned discounts require review. No tax treatment is inferred from a supplier name.
- **Tender.** Recognised cash, card, payment and change rows are recorded separately from goods. Multiple currencies are preserved. Payment values do not set the invoice currency or change VAT. The app does not derive an exchange rate or verify settlement.
- **Missing amounts.** Unknowns remain null and require review, including exempt receipts with no printed VAT. Known zero remains distinct. Dashboard sums omit unknown values while retaining review counts. Reprocess older scans to apply new checks. No automatic historical revalidation is performed.

### Fiscal identifiers and applicability

[ZIMRA FDMS API specification v7.2, §11 and getConfig](https://zimra.co.zw/downloads/category/9-domestic-taxes?download=3807:fiscalisation-api-documentation) uses a configured QR URL and the global receipt number. The daily counter stays separate for duplicate detection and existing schedule matching. The parser recognises HTTPS links on the [Notice 80 of 2024](https://zimra.co.zw/public-notices?download=4107) portal host `fdms.zimra.co.zw` and the specification example host `invoice.zimra.co.zw`. It never follows them. Neither the exhaustive current host list nor the live configuration was verified.

[VAT Act s.20(4)](https://zimlii.org/akn/zw/act/2002/12/eng@2019-02-20) and [Notice 30 of 2025](https://zimra.co.zw/public-notices?download=4340:public-notice-30-of-2025-buyer-details-on-fdms-fiscal-tax-invoice) inform the full tax invoice checks. Confirm applicability and buyer VAT registration in review. A standalone “Tax Invoice” or “Fiscal Tax Invoice” heading sets the full-invoice flag in offline extraction. When applicable, supplier VAT registration and buyer address are required. Buyer VAT is checked for a known registered buyer on a tax invoice unless explicitly out of scope. The buyer TIN is not proof of registration. Legacy records with unknown applicability do not trigger the new full-invoice checks automatically. Current amendments, exceptions, registration status and individual adjustment treatments require confirmation. A local pass does not establish claim eligibility.

Run `pytest -q tests/test_phase0.py tests/test_phase1.py tests/test_phase2.py` for the audit and regression cases. Anonymous ledger access is now covered by a passing denial test.

## Phase 2 scanning and offline extraction

Use synthetic receipts until privacy, security and real-layout checks are complete. The server retains the original uploaded bytes, including any embedded metadata, plus the transcription and scan evidence. Treat the raw text as sensitive, even when a field was not recognised. No provider key is needed for offline scanning. Reinstall the Python requirements for NumPy and headless OpenCV.

### Capture and review

1. Under **Add receipts**, choose a PDF or photos, or take a photo. The browser checks a local thumbnail for darkness, blur and possible clipping. Retake individual photos before uploading. These warnings are estimates. If the browser cannot decode a format such as HEIC, check the original manually.
2. Separate files are separate receipts by default. For one long receipt, select the photos from top to bottom or use **Photograph next part**. Include at least two matching lines between sections. Check the displayed order and enable **Combine these photos**. The limit is two to six images and 12 MiB combined. Exact adjacent overlaps of two to sixty lines are deduplicated for parsing. The transcription keeps every part. Always check the join in review, especially when purchases repeat or the OCR differs.
3. Leave **Offline OCR** selected to process on the FiscalGuard server without external AI. A network connection to that server is still required. Selecting an external provider in the app requires consent for the chosen files. A change of selection, provider or grouping resets that consent.
4. Open a flagged receipt to inspect **Original transcription**, **Scan confidence by field**, the original image preview and individual failure reasons. A QR conflict names the disputed printed identifier or date. Arithmetic checks show expected and printed amounts separately. QR parsing is local and does not establish that ZIMRA accepted a receipt.

### Reading rules and limits

- Original and enhanced image passes are compared on weak or incomplete scans. The fallback looks for a paper quadrilateral, corrects perspective and modest skew, levels uneven illumination and expands contrast. The scanner compares the quantity of recognised text and OCR confidence. Conflicting readings of subtotal, VAT or total stay null for review. This cannot recover ink or edges absent from the image.
- Local QR decoding tries the original page, contrast changes, crops, scaling and rotations. PDF pages use embedded text when available, otherwise OCR. Mixed text and image PDFs and A4 pages share the existing 24-megapixel combined limit at 200 DPI. Different fiscal QR codes between pages trigger review.
- The offline parser accepts labels on separate lines, aliases such as `INV #`, timestamps, ISO and day-first dates, decimal quantities, grouped prices, and one- or two-line items such as `BREAD 2 @ 5.00 10.00 A`. It treats `02/11/2026` as 2 November. It never tries US month-first ordering. A/B/C codes require a printed legend. No supplier-specific mapping is assumed. Printed zero percent alone does not distinguish exempt from zero-rated. Unrecognised tax codes need review. Common promotional, loyalty, cashier and till lines remain available in the transcription.
- Field scores are heuristics from matched OCR rows, with a document-score fallback where row evidence is unavailable. Missing fields score zero. Inferred labels receive lower scores. Financial totals, invoice number, date and supplier TIN with matched OCR rows below 60% prompt review. The existing document threshold is 85%. These are local review settings, not statutory limits or calibrated probabilities. Checking the source can clear scan warnings but cannot make missing amounts or failed arithmetic pass.
- The parser supports representative layouts. Unusual tax tables, overlapping text, severely faded or clipped slips and unsupported page layouts still need manual review. Scan quality on supplier documents and physical phones remains unmeasured. See [the Phase 0 source notes](docs/phase-0.md) and Phase 1 above for fiscal sources and outstanding legal questions.

## Engineering decisions

| Decision | Implementation |
| --- | --- |
| Separate transcription from validation | [The extractor](src/extractor.py) replaces any model-supplied QR value with the local `pyzbar` result. [Pydantic v2](src/schemas.py) rejects unexpected fields and invalid types. [Python rules](src/validator.py) recompute amounts with `Decimal` and half-up cent rounding. |
| Screen fiscal identifiers | Check supplier TIN, device ID, fiscal day, receipt counter and verification code. All documents require the buyer name and workspace TIN. A valid FDMS QR matching the date, device and any printed global number can stand in for an absent verification code. |
| Reconcile retail receipts | Map `$`, `US$` and `USD` to USD and `ZiG` or `ZWG` to ZiG. Preserve credit note signs. [TaRMS matching](src/tarms.py) uses supplier TIN and the supplied invoice number or receipt counter. When both identifiers appear, both must agree. |
| Handle mixed VAT | The [screening profile](src/config.py) uses 15% before 1 January 2026 and 15.5% from that date. Zero-rated and exempt lines contribute no taxable base. Compare printed VAT per rate using the rounding rules above. |
| Keep reviewers in control | Low extraction confidence (below 0.85) triggers review. Corrections preserve the original confidence and QR payload. [Revision checks and field history](src/ingest.py) guard against stale edits and record who changed each value and why. |
| Avoid repeat processing | SQLite reuses identical uploads by workspace and SHA-256. A matching supplier TIN, device ID, fiscal day and receipt counter can also identify a duplicate. Explicit reprocessing keeps the audit history. |
| Support mobile capture | [Local photo checks](frontend/src/capture.ts) run before upload. The API retains originals and uses resized working copies. The installed PWA caches the app shell. Receipt processing and the queue require API connectivity. |

## Verified results

Measured on Python 3.12 with the [test suite](tests/), six PDFs and six PNGs in [sample_invoices](data/sample_invoices/) and the committed [ground truth](data/ground_truth.json).

| Check | Observed | Rate |
| --- | ---: | ---: |
| Nonempty QR payload recovered | 10/12 | 83.3% |
| Exact invoice fields excluding scan metadata | 11/12 | 91.7% |
| Decision agreement | 12/12 | 100% |
| Expected passes / expected flags | 6/6 and 6/6 | 100% |

[The evaluation](tests/eval_pipeline.py) processes the twelve synthetic files through a temporary SQLite ledger. The blurry sample lost its line items and was flagged as expected. These results cover the bundled fixtures only. Real-world OCR, live model performance and fiscal authenticity remain unmeasured. Provider tests use mocks.

```bash
pytest -q
node --test tests/*.test.mjs
python tests/eval_pipeline.py
python -m pip install coverage
coverage run --branch --source=src.validator -m pytest -q
coverage report -m
```

## Repository layout

```text
fiscalguard-zw/
|-- src/
|   |-- api.py                 FastAPI routes
|   |-- extractor.py           Rendering, QR, OCR and vision adapters
|   |-- schemas.py             Invoice and validation models
|   |-- config.py              Screening constants and data paths
|   |-- validator.py           Arithmetic, fiscal rules and explanations
|   |-- ingest.py              SQLite transactions and review history
|   |-- generate_samples.py    Synthetic invoice generator
|   `-- tarms.py               Monthly schedule matching and export
|-- backend/
|   |-- dashboard.py           Reporting and ledger summaries
|   `-- Dockerfile             Render API image
|-- frontend/
|   |-- src/                   Work queue, uploads, receipt review and PWA install
|   |-- public/                Install icons
|   `-- vite.config.ts         PWA cache and local API proxy
|-- data/
|   |-- sample_invoices/       Synthetic PDF and PNG receipts
|   `-- ground_truth.json      Expected fields and verdicts
|-- tests/                     eval_pipeline.py and pytest modules
|-- docs/                      API and deployment guides
`-- requirements.txt           Python development dependencies
```

## Local quickstart

Use Python 3.11+ and Node.js 24. The commands below assume Debian or Ubuntu, with both terminals starting in the repository root.

**Terminal 1 — FastAPI**

```bash
sudo apt-get update
sudo apt-get install -y libzbar0 tesseract-ocr tesseract-ocr-eng python3-venv
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
# Fresh setup only. Save the personal key shown once.
python -m src.manage init Owner
uvicorn src.api:app --no-access-log --reload --port 8100
```

Use `libzbar0t64` on Ubuntu releases that renamed the library. The Vite proxy expects port 8100. For the default `uvicorn src.api:app --reload` port, set `VITE_API_URL=http://127.0.0.1:8000` in `frontend/.env.local`.

**Terminal 2 — React**

```bash
cd frontend
npm install && npm run dev
```

Open [the app](http://localhost:5173), enter the personal key printed during initial setup, and configure the sample workspace’s buyer TIN once. The app forgets your key on refresh or sign-out. For an existing installation, follow the [migration and recovery guide](docs/deployment.md) before running the updated API. See [Swagger UI](http://127.0.0.1:8100/docs) for the API. Run `npm run build` in `frontend/` to type-check and generate the PWA.

## Configuration and provider fallback

Supply backend values in the server environment. FastAPI also loads the root `.env` without overriding process variables. See [.env.example](.env.example). Only the API origin belongs in Vite.

| Variable | Where | Purpose |
| --- | --- | --- |
| `FISCALGUARD_DB_KEY` | FastAPI and backups | Required random 32-byte key in hexadecimal. Keep it outside the database and never regenerate it during redeploys |
| `FISCALGUARD_ACCOUNT_FILE` | FastAPI | Private account registry path, default root `.accounts.json` |
| `FISCALGUARD_ACCOUNTS` | FastAPI | Optional JSON registry from a secret manager, overriding the file |
| `FISCALGUARD_ORIGINS` | FastAPI | Comma-separated allowed UI origins. Explicitly configure trusted origins for deployment |
| `OPENAI_API_KEY` | FastAPI | Credential for the selected OpenAI-compatible service |
| `OPENAI_BASE_URL` | FastAPI | Service endpoint, e.g. `https://api.groq.com/openai/v1`. Omit for native OpenAI |
| `OPENAI_MODEL` | FastAPI | First model to try on that endpoint |
| `GEMINI_API_KEY` | FastAPI | Enables Gemini |
| `FISCALGUARD_DB` | FastAPI | SQLCipher database path, default `fiscalguard.db` |
| `VITE_API_URL` | Vite | API origin without trailing slash or `/api`. Unset uses the local proxy in development |

**Privacy and consent** — Review applicable POTRAZ data protection requirements and obtain user consent before sharing personal or tax data. **Add receipts** defaults to **Offline OCR**, which processes uploads on the FiscalGuard server. External AI requires explicit consent for the selected files and provider. Rendered pages may contain names, TINs and financial details.

The following model IDs reflect code configuration. Availability depends on the provider and account.

| Selection | Extraction order |
| --- | --- |
| Offline | Tesseract scores every scan. PDF text is used for transcription where available. Explicitly checking all fields and lines during review can clear low confidence while retaining the original score. To retry with external AI, select the original file again and enable reprocessing with consent |
| Gemini | `gemini-3.8-flash` |
| OpenAI with Groq | Configured model if set, then `qwen/qwen3.8-27b` unless already tried. Falls back to Gemini if configured |
| OpenAI with OpenRouter | `https://openrouter.ai` expands to `/api/v1`. After any configured model, try `google/gemma-3-27b-it:free` and `mistralai/mistral-small-3.1-24b-instruct:free`, skipping duplicates |
| Native OpenAI or another compatible endpoint | Configured model or `gpt-4.1-mini`. Requires structured Responses API support |

Exhausted retries leave the ledger unchanged. Select **Offline OCR** to retry locally. See [API behavior and limits](docs/api.md).

**Deployment boundary** — Follow the [deployment checklist](docs/deployment.md) and [privacy notice](docs/privacy.md) before onboarding clients.

## Phase 3 · local evaluation

Run `python scripts/evaluate_receipts.py` from the project root. The first run creates a private, git-ignored `data/private-receipts/ground_truth.json` with an empty list. Keep this folder on a protected local disk. The evaluator reads files directly in offline mode without submitting to a workspace or external AI.

Use the array format in [the synthetic layout references](tests/layouts/reference.json). Supply an anonymous layout code, ordered relative filenames in `files`, independently reviewed `status` (APPROVED or FLAGGED), and the expected `fields` as typed JSON values. Include nulls for missing amounts. The optional `buyer_tin` selects a workspace buyer for comparison. Omit the synthetic generator's `lines`. Do not commit customer files, identifiers, real labels or keys.

Only labelled fields are counted. Lists are compared by length and position. The JSON report gives exact-match counts, denominators and fractions overall and per layout. A false approval means an expected flag passed. A false flag means an expected approval failed. Extraction errors count as missed fields and incorrect decisions. Errors, false approvals and empty datasets produce nonzero exit status. Empty data is unmeasured. Run `pytest -q tests/test_phase3.py` for synthetic thermal, two-line and A4 examples. No client dataset was supplied.

## Phase 4 · accountant workflow

Choose a period and use the queue, import or export actions independently. Saved changes recalculate the period. Filter by supplier, status, currency or text and expand VAT at risk for the current selection. Missing VAT is counted separately. Reviewing a receipt supports zoom, source line hints on focus, side-by-side comparison, line editing and save-and-next. Source hints search the transcription and can match a repeated label. Unsaved review fields stay in the current tab for that revision until sign-out. Saved changes and supplier follow-up statuses enter the audit log. Prior approved corrections for the same supplier TIN and label sequence are optional suggestions. Never accept one without checking the image.

Upload results appear beside each file. Retry individual failures before closing the dialog. While signed in, offline scans without external AI or forced reprocessing can queue in encrypted IndexedDB. Keep the app open or sign back in with the same credential on the same device to resume. Key rotation or clearing site data can make pending uploads unrecoverable. Retain the originals. The browser needs connectivity for first load, sign-in, imports, AI and server-side OCR. Opening WhatsApp transfers the draft to WhatsApp. Review it before sending and record the follow-up status manually.

## Phase 5 · accounts and storage

Personal bearer keys replace the shared password. Each key belongs to one named administrator, reviewer or viewer in a specific workspace. The server checks permissions and records the account performing an edit. A workspace ID alone cannot grant access. Health and bundled fictional samples remain public.

The [Compose configuration](compose.yaml) mounts persistent ledger and backup volumes. SQLCipher encrypts database pages and verified backup copies. The separate worker takes daily snapshots. Set up independent off-host replication and restore testing before using real data. Local development with only Uvicorn does not start the backup worker. Use [operator commands](docs/deployment.md) to provision and revoke accounts, migrate existing data, manage retention or restore a snapshot. Read the [plain-language notice and POTRAZ checklist](docs/privacy.md).

Testing covers synthetic layouts and local recovery. Zero false approvals on real receipts remains unmeasured. Do not treat this release as a compliance certification.
