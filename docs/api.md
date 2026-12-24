# FiscalGuard API

[Project guide](../README.md) · [Local Swagger UI](http://127.0.0.1:8100/docs) · [FastAPI routes](../src/api.py)

Send a private UUID v4 in `X-Workspace` and reuse it across requests. The browser stores this value locally. Anyone who knows it can access the workspace. Only health, upload preview and sample preview are public among the routes below.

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
| GET | `/api/ledger` | Saved invoices in the workspace |
| GET | `/api/ledger/export` | Approved and manually approved invoices as CSV. Use `?samples=true` for approved samples only |
| GET | `/api/exceptions` | Records in `FLAGGED` state |
| POST | `/api/exceptions/{id}/resolve` | JSON with current `revision` and `edited` containing the full [invoice](../src/schemas.py) or `null` to reject |

## Failure and retry behavior

- Both audit routes accept `?force=true` to reprocess identical bytes. A successful re-scan keeps the ID and history and increments the revision. A failed extraction leaves the prior record intact.
- A review preserves the original QR payload. Revalidation yields `MANUALLY_APPROVED` or `FLAGGED`. Rejection yields `REJECTED`. On a stale revision (`409`), reload the record before retrying.
- Upload one unlocked PDF or single PNG/JPEG per request. The API rejects uploads over 12 MiB (`413`) and unsupported signatures (`415`). Rendering limits are 16 megapixels after image decoder reduction and 24 megapixels for the combined PDF canvas at 200 DPI.
- An unconfigured remote provider returns `503`. If model attempts fail, the API surfaces the provider error or `502`. Choose `Offline` explicitly to retry with local extraction.

## Reporting

The overview starts with illustrative data. Saved samples count toward dashboard totals, so use a separate browser profile for demos. The VAT chart groups approvals by original audit day in Harare. The ledger separates demo and regular CSV exports. Preserve identifiers as text when mapping exports to accounting software.
