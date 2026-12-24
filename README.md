# FiscalGuard ZW

FiscalGuard screens Zimbabwean supplier invoices and credit notes locally, then compares them with an uploaded TaRMS Input Tax schedule. It stores original files, review history and monthly schedules in SQLite.

**Claim boundary** — A local pass requires a separate one-to-one TaRMS match before a purchase enters the claims CSV. The application cannot authenticate a fiscal signature, verify the source or completeness of an uploaded schedule, determine legal entitlement or file a return. Confirm the evidence before filing. There is no live FDMS connection.

## Local quickstart

Use Python 3.11+ and Node.js 24. On Debian or Ubuntu, install the native PDF, QR and OCR tools. Some distributions call the ZBar package libzbar0t64.

```bash
sudo apt-get install poppler-utils libzbar0 tesseract-ocr tesseract-ocr-eng python3-venv
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
export APP_ADMIN_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
uvicorn src.api:app --port 8100
```

Use a password manager to supply and retain the generated token for sign-in. In a second terminal run the frontend.

```bash
cd frontend
npm ci
npm run dev
```

Open [FiscalGuard](http://localhost:5173) and enter the server token. The browser keeps it in memory until reload and stores a workspace UUID locally. The token grants administrator access across workspaces. A UUID alone grants no access. Keep the token out of frontend builds, Git and logs.

## Reconcile a VAT period

1. Scan a PDF or photo. Offline mode uses pypdf text or local Tesseract OCR, pdf2image with Poppler for rendering and ZBar for QR decoding. Bundled samples run through the same reader and stay outside purchase totals and claims.
2. In Exception Triage, compare flagged data against the original. Enter the reviewer's name and reason for any correction or rejection. The reviewer name is self-reported under the shared administrator login. Confidence and raw QR evidence are read-only. Request a new fiscal invoice for missing fiscal details.
3. Select the invoice month in Overview. Import a single-sheet XLSX or UTF-8 CSV with supplier TIN, invoice number or receipt counter, and VAT amount. Keep IDs as text. A successful import replaces the selected workspace's schedule for that period. Correct the input and retry if validation fails.
4. Review the results. Download the annotated TaRMS CSV for reconciliation or use Ledger → Export CSV for matched claims only. The annotated file is a working schedule, not an official filing template.

| Result | Decision |
| --- | --- |
| Ready to claim | Local pass and one matching schedule row with the same VAT sign and a difference of at most 0.05. Export tag `CLAIM`. |
| At risk | Missing, conflicting, ambiguous or different schedule data. Export tag `AT_RISK`. |
| Needs review | Failed local checks. A schedule match cannot override them. Export tag `AT_RISK`. |
| Unrecognised in TaRMS | Schedule row without a unique purchase match. Export tag `UNRECOGNISED`. |

Totals separate USD and ZiG by invoice month. Undated exceptions use the Harare intake month. Unsupported currencies remain visible without conversion. Rejected receipts do not enter totals.

## Screening rules

- The [rate table](src/config.py) applies 15% from 1 April 2024 through 31 December 2025 and 15.5% from 1 January 2026 under the Finance Act (No. 7) of 2025. Dates more than one day ahead in Harare fail. Credit notes use negative totals and a supplied original fractional rate when available.
- The validator reconciles quantities, prices, printed lines, net subtotal, VAT and total to the cent with decimal half-up rounding. Only explicitly labelled `zero_rated` and `exempt` lines reduce the taxable base. Supported currency labels are USD, US$, $, ZiG and ZWG.
- Both parties need a name and ten-digit TIN. Fiscal details include a 3–10 digit device ID, positive fiscal day and receipt counter, and a 16-digit hexadecimal verification code. A decoded QR must match the [ZIMRA gateway layout, section 11](https://www.zimra.co.zw/downloads/9-domestic-taxes?download=3807:fiscalisation-api-documentation). The app compares device, date, global receipt number and code. It uses the counter when no separate global number was captured. Verify the number mapping on the original if a device uses different counters.
- A confidence score below 0.85 blocks local approval. Offline scores indicate parser completeness, not measured OCR accuracy. The application preserves provider confidence, including zero. Duplicate detection checks file SHA-256 and the supplier TIN, device and receipt counter within the workspace.
- On upgrade, back up the database first. Previously saved non-rejected receipts return to review under the new rules. Existing history is preserved.

## Privacy and deployment

Obtain **explicit user consent** before sending receipts to an external LLM API, including any fallback provider. Before processing live third-party PII, assess data-controller obligations under Zimbabwe's Cyber and Data Protection Act, including applicable POTRAZ licensing, registration and cross-border transfer requirements. Set access, retention, encryption and deletion controls. SQLite originals and audit values are unencrypted by default.

See [configuration](.env.example), [API contracts](docs/api.md) and [deployment notes](docs/deployment.md). Model availability depends on the provider and account.

## Verification

```bash
pytest -q
pytest -q -s tests/test_bulk_eval.py
cd frontend && npm run build
```

The bulk harness checks synthetic files and deliberately corrupted variants for false approvals. External calls are mocked. Test performance does not establish real-world accuracy. Regenerate the fictional receipts with `python src/generate_samples.py`.

[MIT license](LICENSE) · [Bitstream Vera notice for sample documents](data/bitstream-vera-license.txt)
