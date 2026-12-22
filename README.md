# FiscalGuard ZW

FiscalGuard helps Zimbabwean SMEs check supplier invoices before posting input VAT. Upload a PDF or receipt, inspect the fiscal identifiers and arithmetic, correct exceptions alongside the original, and export a ledger with USD and ZiG kept separate.

A supplier invoice may look complete but lack the identifiers needed to match a fiscal receipt in ZIMRA's Fiscalisation Data Management System (FDMS) with records used for tax administration in TaRMS. FiscalGuard identifies local inconsistencies for an accountant to investigate. **Local approval does not establish that ZIMRA received a receipt, authenticate a QR signature or guarantee VAT eligibility.** The application has no live FDMS or TaRMS connection.

## Quickstart

Use Python 3.11+ from the repository root. On Debian or Ubuntu install the native dependencies first (on newer Ubuntu releases the ZBar package may be called `libzbar0t64`).

```bash
sudo apt-get update
sudo apt-get install -y libzbar0 tesseract-ocr
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
streamlit run src/app.py
```

On Streamlit Community Cloud select `src/app.py` as the entry point. The root `packages.txt` and `requirements.txt` supply system and Python dependencies. No API key is needed for the demo.

1. Pick Harare Hardware for a valid invoice or Missing device for an exception.
2. In the queue, inspect the original. For the fictional missing-device exercise enter device ID `30009` and revalidate. For real missing details request a corrected invoice from the supplier. Never invent fiscal identifiers.
3. Filter the ledger by currency or supplier. The audit CSV includes all matching statuses by default. Choose **Posting only** to omit sample, rejected and flagged records. Map columns to the current destination template and preserve identifiers as text. Direct import into Pastel or ZIMRA has not been certified.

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
  K --> L[Plotly + CSV]
```

- Upload a single unlocked PDF page or one PNG/JPEG/HEIC/HEIF, up to 12 MiB and 16 megapixels for images. Split multi-page documents before upload. ZBar decodes the first readable QR. An unavailable ZBar library triggers a warning and extraction continues.
- Offline mode reads embedded PDF text or uses local Tesseract and English label patterns. It sends non-sample uploads for review even when arithmetic passes. Check all fields and net lines before confirming transcription. Confirmation sets reviewed confidence to 1 and still requires every validation rule to pass.
- To enable optional vision extraction set `GEMINI_API_KEY` or `OPENAI_API_KEY` in the process environment or Cloud secrets. See `.env.example` for names. Local .env files are not automatically loaded. Select the provider explicitly to send the rendered page externally. Gemini tries `gemini-2.5-flash` first and retries once with `gemini-2.0-flash` on API errors. Override the OpenAI model with `OPENAI_MODEL`. Model output and confidence estimates require oversight.
- The configured screening profile uses a 10-digit TIN, 1–10 digit device ID, positive fiscal day and receipt counter up to nine digits and a 16-character hexadecimal verification code. All-zero identifiers fail. These are local assumptions to reconcile with supplier formats before rollout.
- The requested VAT profile uses 15% on standard net lines and excludes zero-rated and exempt lines. Decimal calculations check quantity times unit price, subtotal, VAT and grand total with a 0.02 tolerance. Confidence below 0.85 triggers review. Verify the applicable rates and rules for each tax period before business use.
- Successful ingestion stores the original, extraction and validation together with PENDING, EXTRACTED and APPROVED or FLAGGED history in a single transaction. Failed reads can be retried. Review preserves prior snapshots, checks for concurrent changes and records MANUALLY_APPROVED, FLAGGED or REJECTED. Identical bytes reuse the existing record even if renamed. Different scans of the same transaction require manual duplicate checks.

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

The default `fiscalguard.db` stores original documents and history unencrypted. Each browser session gets an isolated ledger view. A reload can lose access while files remain on disk. Set `FISCALGUARD_DB` to a persistent private path and `FISCALGUARD_WORKSPACE` to a stable name only for a trusted private deployment. Everyone accessing that instance then shares that ledger. Community Cloud local storage can disappear on restart.

Use fictional data on public demos. Before processing sensitive documents, enforce authentication and user permissions upstream, restrict storage access, establish retention, encryption and backups, control provider access and verify local tax settings and export mappings with the responsible accountant. Review PyMuPDF licensing for your deployment.
