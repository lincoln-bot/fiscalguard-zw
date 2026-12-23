# 🛡️ FiscalGuard ZW

**FiscalGuard ZW automates supplier invoice reconciliation and local ZIMRA FDMS compliance checks for Zimbabwean SMEs.** It helps finance teams protect input VAT recovery and prepare for ITF263 tax clearance by flagging missing fiscal details, currency errors and inconsistent totals before posting.

![Tests](https://img.shields.io/badge/pytest-134%20passed-16803c)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB)
![FastAPI](https://img.shields.io/badge/FastAPI-009688)
![React + Vite + Tailwind](https://img.shields.io/badge/React%20%2B%20Vite%20%2B%20Tailwind-155e75)
![Pydantic v2](https://img.shields.io/badge/Pydantic-v2-E92063)
![SQLite](https://img.shields.io/badge/SQLite-003B57)
![PWA](https://img.shields.io/badge/PWA-installable-5436aa)

## Live demo & architecture

<!-- Replace the three destinations below with the Vercel URL, Render URL ending in /docs and walkthrough URL. -->
| Live Web App / PWA | Interactive FastAPI Docs (`/docs`) | Demo Walkthrough |
| --- | --- | --- |
| Vercel URL pending · [Local app](http://localhost:5173) | Render URL pending · [Local docs](http://127.0.0.1:8100/docs) | Video URL pending · [Try two invoices](#demo-walkthrough) |

[Architecture](#architecture) · [Verified results](#verified-results) · [Quickstart](#local-quickstart) · [API reference](docs/api.md) · [Deployment](docs/deployment.md)

## Why invoice matching matters

A printed receipt can balance even when the supplier has left off the fiscal device ID. Without a matching fiscal record in ZIMRA’s Fiscalisation Data Management System (FDMS), a buyer may lose an input VAT deduction when reconciling records for TaRMS. Mixing USD and ZiG amounts in a spreadsheet can hide the shortfall. Unresolved filing or payment discrepancies can also complicate ITF263 tax clearance.

For example, [sample 01](data/sample_invoices/01-USD-valid.pdf) records **USD 41.00 net + USD 6.15 VAT = USD 47.15**. The ledger keeps that VAT separate from ZiG. A missing device ID would send the receipt to review even if every amount balanced.

> **Scope** — `APPROVED` means the receipt passed local checks. FiscalGuard has no live FDMS or TaRMS connection and cannot authenticate QR signatures, establish VAT eligibility or issue tax clearance. The [screening profile](src/config.py) uses 15% VAT. Confirm the applicable rate and rules for the invoice date before claiming.

## Demo walkthrough

After [local setup](#local-quickstart), open **Sample Invoices**. No provider key is required.

1. Run `01-USD-valid.pdf`. Inspect the approved amounts in **Ledger**. Repeat the audit to see the same record reused.
2. Run `09-USD-missing-device.pdf`. In **Exception Triage**, compare the flagged fields with the original.
3. For this fictional exercise, enter device ID `30009` and choose **Save & revalidate**. The record becomes `MANUALLY_APPROVED` and qualifies for **Sample CSV**. For a real omission, request a corrected supplier receipt.

## Architecture

### Ingestion and review

```mermaid
flowchart LR
    A["PDF or photo"] --> B{"SQLite<br/>SHA-256 hit?"}
    B -->|Yes| C["Reuse record"]
    B -->|New or forced| D["Render pages<br/>Decode QR via pyzbar"]
    D --> E["Vision API<br/>Model retries"]
    D --> F["PDF text<br/>or local OCR"]
    D --> G["Sample QR<br/>FG1 only"]
    E --> H
    F --> H
    G --> H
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

## Engineering decisions

| Decision | Implementation |
| --- | --- |
| Separate transcription from validation | [The extractor](src/extractor.py) replaces any model-supplied QR value with the local `pyzbar` result. [Pydantic v2](src/schemas.py) rejects unexpected fields and invalid types. [Python rules](src/validator.py) recompute amounts with `Decimal` and half-up cent rounding. |
| Screen fiscal identifiers | Require a 10-digit supplier TIN, a 1–10 digit device ID, positive fiscal day and receipt counter up to nine digits, and an 8–32 character alphanumeric verification code after removing spaces and hyphens. All-zero identifiers fail. A decoded nonempty, non-`FG1:` QR can replace only the code check. |
| Reconcile retail receipts | Map `$`, `US$` and `USD` to USD, and `ZiG` or `ZWG` to ZiG without currency conversion. Compare each printed line to the closer of net and VAT-inclusive prices, allowing 0.10 for POS rounding. Check the subtotal against net or printed lines. |
| Handle mixed VAT | Standard lines use 15%. Zero-rated and exempt lines contribute no taxable base. Regular subtotal, VAT and grand total checks allow 0.02. Mixed receipts allow 0.05 on the grand total. When a lower VAT amount balances within that tolerance, the engine skips the full-rate VAT comparison. |
| Keep reviewers in control | Missing supplier, invoice number or lines, an invalid date or confidence below 0.85 triggers review. Edited invoices pass through the same rules. [Revision checks](src/ingest.py) prevent stale edits from overwriting another review. |
| Avoid repeat processing | A unique SQLite key pairs workspace and SHA-256 digest. Renamed identical uploads reuse the audit. **Re-Scan Fresh** preserves history. Different photos of the same purchase still require a duplicate check. |
| Support mobile capture | The [React interface](frontend/src/main.tsx) uses Tailwind and Framer Motion and requests the rear camera. For photos over 1.5 MiB, the [client](frontend/src/api.ts) tries a 1,600-pixel JPEG at 85% quality and sends it only if smaller. The installed PWA caches the app shell. Audits and ledger access require FastAPI connectivity. |

## Verified results

Measured on Python 3.12.14 with the [test suite](tests/), six PDFs and six PNGs in [sample_invoices](data/sample_invoices/) and the committed [ground truth](data/ground_truth.json).

| Check | Observed | Rate |
| --- | ---: | ---: |
| pytest suite, including the pipeline evaluation | 134/134 passed | 100% |
| `src/validator.py` statement coverage | 98/98 | 100% |
| `src/validator.py` branch coverage | 44/44 | 100% |
| Synthetic QR payload recovered | 12/12 | 100% |
| Exact invoice fields excluding raw QR | 12/12 | 100% |
| Decision agreement | 12/12 | 100% |
| Expected approvals / expected flags | 6/6 and 6/6 | 100% |

[The evaluation](tests/eval_pipeline.py) audits the files through a temporary SQLite ledger before comparing results. Byte-identical samples carry structured fields and simulated confidence in `FG1:` QR codes. These results measure fixture decoding and rule execution. Real-world OCR, live model accuracy and fiscal authenticity remain unmeasured. Provider tests use mocks.

```bash
pytest -q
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
|   |-- app.py                 Streamlit prototype
|   `-- ui/                    Streamlit views and assets
|-- backend/
|   |-- dashboard.py           Reporting and ledger summaries
|   `-- Dockerfile             Render API image
|-- frontend/
|   |-- src/                   main.tsx, api.ts, Overview.tsx, InstallApp.tsx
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
uvicorn src.api:app --reload --port 8100
```

Use `libzbar0t64` on Ubuntu releases that renamed the library. The Vite proxy expects port 8100. For the default `uvicorn src.api:app --reload` port, set `VITE_API_URL=http://127.0.0.1:8000` in `frontend/.env.local`.

**Terminal 2 — React**

```bash
cd frontend
npm install && npm run dev
```

Open [the app](http://localhost:5173) or [Swagger UI](http://127.0.0.1:8100/docs). Run `npm run build` in `frontend/` to type-check and generate the PWA. The original Streamlit prototype runs separately with `streamlit run src/app.py` from the root.

## Configuration and provider fallback

Supply backend values in the server environment. A root `.env` is not loaded automatically. See [.env.example](.env.example). Only the API origin belongs in Vite.

| Variable | Where | Purpose |
| --- | --- | --- |
| `OPENAI_API_KEY` | FastAPI | Credential for the selected OpenAI-compatible service |
| `OPENAI_BASE_URL` | FastAPI | Service endpoint, e.g. `https://api.groq.com/openai/v1`. Omit for native OpenAI |
| `OPENAI_MODEL` | FastAPI | First model to try on that endpoint |
| `GEMINI_API_KEY` | FastAPI | Enables Gemini |
| `FISCALGUARD_DB` | FastAPI | SQLite path, default `fiscalguard.db` |
| `VITE_API_URL` | Vite | API origin without trailing slash or `/api`. Unset uses the local proxy in development |

**Live Scanner** defaults to `Offline`. Choosing a remote provider sends rendered receipt images to that service. The following model IDs reflect code configuration. Availability depends on the provider and account.

| Selection | Extraction order |
| --- | --- |
| Offline | Embedded PDF text, then Tesseract if text is absent. Non-sample receipts require review |
| Gemini | `gemini-3.8-flash` then `gemini-2.5-flash` |
| OpenAI with Groq | Configured model if set, then `qwen/qwen3.8-27b` unless already tried |
| OpenAI with OpenRouter | `https://openrouter.ai` expands to `/api/v1`. After any configured model, try `google/gemma-3-27b-it:free` and `mistralai/mistral-small-3.1-24b-instruct:free`, skipping duplicates |
| Native OpenAI or another compatible endpoint | Configured model or `gpt-4.1-mini`. Requires structured Responses API support |

Exhausted retries leave the ledger unchanged. Select **Offline** to retry locally. See [API behavior and limits](docs/api.md).

**Deployment boundary** — Use synthetic data on public demos. The workspace key grants access to unencrypted receipts. Before using client data, add authentication, authorization, durable protected storage, retention controls and provider access limits. Review the [deployment checklist](docs/deployment.md).
