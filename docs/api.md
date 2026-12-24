# FiscalGuard API

[Project guide](../README.md) · [Local Swagger UI](http://127.0.0.1:8100/docs) · [FastAPI routes](../src/api.py)

Send a private UUID v4 in `X-Workspace` and reuse it across requests. The browser stores this value locally. Health, upload preview and sample preview work without a workspace ID.

When the server sets `APP_ADMIN_SECRET`, send `Authorization: Bearer <secret>` on every `/api` request, including previews. The health check remains public. Without a configured secret, anyone who knows the workspace ID can access that workspace. Keep the secret on a trusted server and out of frontend builds.

## Run an audit without a provider key

With the [local stack running](../README.md#local-quickstart), use a fresh workspace in the activated Python environment.

```bash
api=http://127.0.0.1:8100
workspace=$(python -c 'import uuid; print(uuid.uuid4())')
curl -fsS -X POST -H "X-Workspace: $workspace" "$api/api/audit/sample/09-USD-missing-device.pdf"
curl -fsS -H "X-Workspace: $workspace" "$api/api/exceptions"
```

The first response includes `state`, `extracted`, `validation`, `audit_summary`, `revision` and `duplicate`. The second returns the flagged invoice. Repeating the POST returns the same ID with `duplicate=true`.

## Routes

| Method | Path | Contract |
| --- | --- | --- |
| GET | `/` | Health check |
| POST | `/api/audit/upload` | Multipart `file`. Query `provider` accepts `Offline` (default), `Gemini` or `OpenAI` |
| POST | `/api/audit/sample/{sample_name}` | Bundled filename with extension, processed locally |
| POST | `/api/preview` | Multipart `file` to JPEG without saving |
| GET | `/api/preview/sample/{name}` | Bundled sample as JPEG |
| GET | `/api/preview/{id}` | Stored upload as JPEG |
| GET | `/api/dashboard` | Metrics, recent runs and sample names. `days` defaults to 30 and accepts 1–90 |
| POST | `/api/tarms/import?period=2025-10` | Multipart `file` containing a TaRMS Input Tax schedule. Returns the monthly dashboard |
| GET | `/api/tarms/export?period=2025-10&format=xlsx` | Reconciled schedule with both VAT amounts, category, problem and next action. Formats are `csv` (default) and `xlsx` |
| GET | `/api/ledger` | Saved invoices in the workspace |
| GET | `/api/ledger/export` | CSV of receipts that passed local checks. Use `?samples=true` for samples only |
| GET | `/api/ledger/{id}` | One saved receipt with its full extraction, revision and validation errors |
| GET | `/api/exceptions` | Records in `FLAGGED` state |
| POST | `/api/exceptions/{id}/resolve` | JSON with current `revision` and `edited` containing the full [invoice](../src/schemas.py) or `null` to reject. Edits require nonblank `edited_by` and `reason` |

## Monthly TaRMS reconciliation

Use the same `period=YYYY-MM` on import, dashboard and export. The two TaRMS routes default to the current month in Harare. Without a period, the dashboard keeps its existing scan-based view.

Upload a single-sheet XLSX workbook or a UTF-8 CSV with a header row. Include the ten-digit supplier TIN, VAT amount and at least one of invoice number or receipt counter. If both identifiers are supplied, both must agree. Keep leading zeros as text. Currency and invoice date are optional. Use ISO dates or Excel date cells within the selected month.

```csv
supplier_tin,invoice_number,receipt_counter,vat_amount,currency,invoice_date
2000000001,ZW-2101,1,6.15,USD,2025-10-01
```

A successful import replaces just that workspace's schedule for the month. Invalid uploads leave the previous schedule intact. The dashboard and export reconcile again after new scans or reviews.

`GET /api/dashboard?period=2025-10` returns `schedule_imported`, reconciled `items` and separate USD and ZiG totals for the full invoice month. Undated exceptions use their Harare intake month. The `days` parameter does not shorten a selected month.

- `ready_to_claim` includes receipts that passed checks with a unique match and a VAT difference of at most 0.05.
- `at_risk` (also `risk`) includes receipts that passed checks but have missing, ambiguous or differing matches.
- `needs_review` includes receipts awaiting local review. Rejected receipts and schedule-only entries contribute nothing to these totals.

Saved demo receipts participate in reconciliation. Use a separate workspace for demos.

## Failure and retry behavior

- Both audit routes accept `?force=true` to reprocess identical bytes. A successful re-scan keeps the ID and history and increments the revision. A failed extraction leaves the prior record intact.
- A review preserves the original QR payload and extraction confidence. Revalidation yields `MANUALLY_APPROVED` or `FLAGGED`. Rejection yields `REJECTED`. On a stale revision (`409`), reload the record before retrying.
- Upload one unlocked PDF or single PNG/JPEG per request. The API rejects uploads over 12 MiB (`413`) and unsupported signatures (`415`). Rendering limits are 16 megapixels after image decoder reduction and 24 megapixels for the combined PDF canvas at 200 DPI.
- An unconfigured remote provider returns `503`. If model attempts fail, the API surfaces the provider error or `502`. Choose `Offline` explicitly to retry with local extraction.

## Reporting

The Accountant Work Queue uses the monthly dashboard. Schedule exports include all reconciled rows for that period, regardless of the active table filters. The legacy dashboard without a period groups receipts by audit day in Harare and uses `Passed checks` for successful local checks. Preserve identifiers as text when importing exports into accounting software.
