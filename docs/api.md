# FiscalGuard API

[Swagger UI](http://127.0.0.1:8100/docs) exposes the request schemas. Every route under `/api` requires `Authorization: Bearer <APP_ADMIN_SECRET>` and a stable UUID in `X-Workspace`. The public health check is `GET /`. Missing or invalid tokens return 401. Unconfigured authentication returns 503.

## Monthly reconciliation

The optional query parameter `period=YYYY-MM` defaults to the current Harare month. Always specify it for historical imports and exports. The first row of a single worksheet or UTF-8 CSV must contain headers. Case, punctuation and spacing are ignored in headers. This example uses an invoice number and a receipt counter. Supply at least one and ensure both agree when present. Include currency and invoice date when available. Dates can be Excel dates or ISO dates.

```csv
supplier_tin,invoice_number,receipt_counter,vat_amount,currency,invoice_date
2000123456,A-1,41,15.50,USD,2026-01-01
```

| Method | Route | Response |
| --- | --- | --- |
| POST | `/api/tarms/import?period=2026-01` | Upload multipart field `file` ending in .xlsx or .csv. Returns the refreshed dashboard. |
| GET | `/api/dashboard?period=2026-01` | Currency totals in `ready_to_claim`, `risk` and `needs_review`, counts, daily trend, recent purchases and reconciled `items`. |
| GET | `/api/tarms/export?period=2026-01` | CSV with receipt and schedule VAT, category, tag, problem and next action. |
| GET | `/api/ledger/export?period=2026-01` | Matched claim CSV. Use `samples=true` separately for local sample passes across all periods. |

Imports reject formulas, empty schedules, contradictory dates, unsupported currencies, invalid numbers and duplicate headers. Uploads are limited to 12 MiB. A workbook may contain up to 64 MiB uncompressed. The importer accepts up to 50,000 rows including the header and 256 columns. Failed imports preserve the previous schedule. Imports are scoped to the selected workspace and period. Preserve leading zeros in text columns when opening exports.

## Receipts

| Method | Route | Request |
| --- | --- | --- |
| POST | `/api/audit/upload` | Multipart `file`, one unlocked PDF, JPEG or PNG. Query `provider` defaults to `Offline`. Online choices require `consent=true`. |
| POST | `/api/audit/sample/{sample_name}` | Bundled filename, processed offline. |
| POST | `/api/preview` | Multipart receipt file to preview as JPEG. |
| GET | `/api/preview/sample/{name}` or `/api/preview/{id}` | Sample or stored JPEG preview. |
| GET | `/api/ledger` or `/api/exceptions` | All workspace receipts or flagged receipts across periods. |
| POST | `/api/exceptions/{id}/resolve` | Current integer `revision`, nonblank `edited_by` and `reason`, plus `edited` as invoice fields or null to reject. Omit `confidence_score` and `qr_payload_raw` from the fields. |

Audit responses include local state, extracted values, reasons, summary, revision and duplicate flag. An identical upload with `force=true` reprocesses the original while retaining history. A stale edit or rescan returns 409. Review changes and the append-only audit log commit in one transaction. Low-confidence transcriptions need a better scan.

## Provider configuration

`OpenAI` uses `OPENAI_API_KEY`, optional `OPENAI_BASE_URL` and `OPENAI_MODEL`. The Groq endpoint defaults to `qwen/qwen3.8-27b`. Native OpenAI defaults to `gpt-4.1-mini`. OpenRouter uses the configured model followed by the [listed fallback models](../src/extractor.py). `Gemini` uses `GEMINI_API_KEY` and `gemini-3.8-flash`. Only `OpenAIThenGemini` requests cross-provider fallback. This choice requires both keys and consent to both services. A provider failure leaves the previous audit intact.
