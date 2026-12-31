"""HTTP adapter for the FiscalGuard ledger."""

import calendar
import csv
import io
import logging
import os
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from dotenv import load_dotenv
from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from backend.dashboard import APPROVED, SAMPLE_FILES, invoice, summary
from src import records, tarms
from src.config import SUPPORTED_CURRENCIES, vat_rate
from src.errors import AuditConflict, InvalidDocument, VisionError
from src.extractor import render_document
from src.ingest import Ledger
from src.manage import erase
from src.scanning import pack_photos
from src.schemas import ExtractedInvoice, signed_amount
from src.security import RateLimit, authorize
from src.workflow import guidance

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

logger = logging.getLogger(__name__)


api = APIRouter(prefix="/api")
public = APIRouter(prefix="/api")
app = FastAPI(title="FiscalGuard ZW")
limits = RateLimit()


@app.middleware("http")
async def protect(request: Request, call_next):
    path = request.url.path
    if request.method == "OPTIONS" or not path.startswith("/api/"):
        return await call_next(request)
    ip = request.client.host if request.client else "unknown"
    login = path == "/api/auth/login"
    if not limits.allowed((ip, login), 20 if login else 240):
        return JSONResponse(
            {"detail": "Too many requests. Retry in a minute."},
            429,
            headers={"Retry-After": "60"},
        )
    if (
        request.headers.get("transfer-encoding")
        or request.method == "POST"
        and "content-length" not in request.headers
    ):
        return JSONResponse({"detail": "Send a known content length."}, 411)
    length = request.headers.get("content-length", "0")
    if not length.isdecimal() or len(length) > 10 or int(length) > 13 * 1024**2:
        return JSONResponse({"detail": "Request exceeds upload limit."}, 413)
    if not (
        request.method == "GET"
        and (path == "/api/samples" or path.startswith("/api/preview/sample/"))
    ):
        try:
            request.state.person = authorize(request)
        except HTTPException as exc:
            return JSONResponse(
                {"detail": exc.detail}, exc.status_code, headers=exc.headers
            )
    try:
        response = await call_next(request)
    except Exception as exc:  # noqa: BLE001 - do not propagate receipt content to server logs
        return await unexpected_error(request, exc)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("FISCALGUARD_ORIGINS", "*").split(","),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["WWW-Authenticate"],
)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    issue = exc.errors()[0]
    field = " ".join(map(str, issue["loc"][1:])) or "Request"
    return JSONResponse({"detail": f"{field} — {issue['msg']}"}, status_code=422)


@app.exception_handler(Exception)
async def unexpected_error(request, exc):
    logger.error(
        "Unhandled %s in %s %s",
        type(exc).__name__,
        request.method,
        getattr(request.scope.get("route"), "path", "unknown"),
    )
    return JSONResponse(
        {
            "detail": "The audit service encountered an error. Refresh the workspace and try again."
        },
        status_code=500,
    )


@app.get("/")
def healthcheck():
    return {"status": "ok", "service": "FiscalGuard ZW API"}


# Keep existing unhyphenated workspace IDs alongside the browser's UUIDs.
Workspace = Annotated[
    str,
    Header(
        pattern=r"^([a-f0-9]{36}|[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})$"
    ),
]


def workspace_store(request: Request, x_workspace: Workspace):
    if not x_workspace.strip("0-"):
        raise HTTPException(422, "Invalid workspace.")
    store = Ledger(os.getenv("FISCALGUARD_DB", "fiscalguard.db"), x_workspace)
    store.actor = request.state.person.name
    return store


WorkspaceStore = Annotated[Ledger, Depends(workspace_store)]


@public.get("/samples")
def samples():
    return list(SAMPLE_FILES)


@api.post("/auth/login")
def login(request: Request):
    person = request.state.person
    store = workspace_store(request, person.workspace)
    return {
        "configured": bool(store.buyer()),
        "name": person.name,
        "workspace": person.workspace,
        "role": person.role,
    }


@api.get("/session")
def session(store: WorkspaceStore, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return {"configured": bool(store.buyer())}


class Buyer(BaseModel):
    tin: str = Field(pattern=r"^[0-9]{10}$")


@api.post("/buyer")
def configure_buyer(store: WorkspaceStore, buyer: Buyer):
    try:
        store.configure_buyer(buyer.tin)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"configured": True}


def ledger(store: WorkspaceStore):
    if not store.buyer():
        raise HTTPException(409, "Set the workspace buyer TIN before continuing.")
    return store


Store = Annotated[Ledger, Depends(ledger)]


def lookup(store, id):
    for row in store.rows():
        if row["id"] == id:
            return invoice(row)
    raise HTTPException(404, "Invoice not found.")


Period = Annotated[str | None, Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]


def selected_period(period: Period = None):
    if period and period.startswith("0000"):
        raise HTTPException(422, "Invalid VAT period.")
    return period


def period_snapshot(store, period, schedule=None):
    active = (invoice(row) for row in store.rows() if row["state"] != "REJECTED")
    receipts = [row for row in active if tarms.receipt_period(row) == period]
    if schedule is None:
        schedule = tarms.schedule_for(store, period)
    return receipts, tarms.reconcile(receipts, schedule)


def period_report(store, period, schedule=None):
    if schedule is None:
        schedule = tarms.schedule_for(store, period)
    receipts, items = period_snapshot(store, period, schedule)
    first = date.fromisoformat(period + "-01")
    zero = dict.fromkeys(SUPPORTED_CURRENCIES, Decimal(0))
    trend = {
        f"{period}-{day:02d}": zero.copy()
        for day in range(1, calendar.monthrange(first.year, first.month)[1] + 1)
    }
    totals = {
        label: zero.copy() for label in ("Ready to claim", "At risk", "Needs review")
    }
    counts = dict.fromkeys(totals, 0)
    for item in items:
        if item["invoice_id"] is None:
            continue
        category = item["category"]
        counts[category] += 1
        currency = item["currency"]
        if currency in zero and item["vat_amount"] is not None:
            amount = Decimal(str(item["vat_amount"]))
            if category == "Ready to claim" and item.get("claim_amount") is not None:
                amount = Decimal(item["claim_amount"])
            totals[category][currency] += amount
            if category == "Ready to claim":
                day = date.fromisoformat(item["invoice_date"]).isoformat()
                trend[day][currency] += amount
    for currency in zero:
        totals["At risk"][currency] += totals["Needs review"][currency]
    total = len(receipts)
    return {
        "period": period,
        "schedule_imported": bool(schedule),
        "total": total,
        "counts": counts,
        "percentages": {
            k: round(v * 100 / total, 1) if total else 0 for k, v in counts.items()
        },
        "ready_to_claim": totals["Ready to claim"],
        "protected": totals["Ready to claim"],
        "at_risk": totals["At risk"],
        "risk": totals["At risk"],
        "needs_review": totals["Needs review"],
        "trend": [dict(date=day, **amounts) for day, amounts in trend.items()],
        "recent": receipts[:5],
        "samples": list(SAMPLE_FILES),
        "rate": vat_rate(first),
        "items": items,
    }


@public.get("/dashboard")
def dashboard(
    store: WorkspaceStore,
    days: int = Query(30, ge=1, le=90),
    period: str | None = Depends(selected_period),
):
    if period:
        return period_report(store, period)
    return summary([invoice(row) for row in store.rows()], days)


def period_audit(store, period, *, count_only=False):
    # Use the receipt's current VAT period, including rejected receipts and
    # the same intake-month fallback as the queue for undated documents.
    def receipt_period(day, created):
        return tarms.receipt_period(
            {"extracted": {"invoice_date": day}, "created_at": created}
        )

    source = """
        FROM audit_log AS a JOIN invoices AS i ON i.id = a.invoice_id
        WHERE i.workspace = ?
          AND receipt_period(json_extract(i.extracted, '$.invoice_date'), i.created_at) = ?
    """
    with store.connect() as db:
        db.create_function("receipt_period", 2, receipt_period, deterministic=True)
        args = (store.workspace, period)
        if count_only:
            return db.execute("SELECT COUNT(*) " + source, args).fetchone()[0]
        rows = db.execute(
            """SELECT a.rowid AS id, a.invoice_id, a.timestamp, a.edited_by, a.reason,
                      a.field_name, a.old_value, a.new_value, i.filename,
                      json_extract(i.extracted, '$.invoice_number') AS invoice_number
            """
            + source
            + " ORDER BY a.rowid DESC",
            args,
        )
        return [dict(row) for row in rows]


@public.get("/work-queue")
def work_queue(
    store: WorkspaceStore,
    response: Response,
    period: str | None = Depends(selected_period),
):
    period = period or tarms.current_period()
    schedule = tarms.schedule_for(store, period)
    report = period_report(store, period, schedule)
    # Keep extracted documents and field-level audit data out of the overview.
    keys = (
        "period",
        "rate",
        "total",
        "counts",
        "schedule_imported",
        "items",
        "ready_to_claim",
        "at_risk",
        "needs_review",
    )
    response.headers["Cache-Control"] = "no-store"
    return {
        **{k: report[k] for k in keys},
        "schedule_count": len(schedule),
        "audit_count": period_audit(store, period, count_only=True),
    }


@public.get("/audit-log")
def audit_log(store: WorkspaceStore, period: str | None = Depends(selected_period)):
    return JSONResponse(
        period_audit(store, period or tarms.current_period()),
        headers={"Cache-Control": "no-store"},
    )


@public.get("/ledger")
def entries(store: WorkspaceStore):
    return [invoice(row) for row in store.rows()]


def audit(store, name, data, provider="Offline", force=False):
    try:
        id, duplicate = store.audit(name, data, provider, force=force)
    except AuditConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except VisionError as exc:
        status = exc.status if exc.status and 400 <= exc.status < 600 else 502
        raise HTTPException(status, str(exc)) from exc
    except InvalidDocument as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        logger.error("Audit extraction failed with %s", type(exc).__name__)
        raise HTTPException(
            502, "Extraction failed. Check your provider or try offline OCR."
        ) from exc
    record = lookup(store, id)
    return dict(**record, duplicate=duplicate, period=tarms.receipt_period(record))


def read_upload(file):
    data = file.file.read(12 * 1024**2 + 1)
    if len(data) > 12 * 1024**2:
        raise HTTPException(413, "File exceeds 12 MiB.")
    return data


def read_file(file):
    data = read_upload(file)
    if data[4:12] not in (
        b"ftypheic",
        b"ftypheix",
        b"ftypmif1",
    ) and not data.startswith((b"%PDF", b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")):
        raise HTTPException(415, "Choose a PDF, PNG, HEIC or JPEG.")
    return data


@api.post("/audit/upload")
def upload(
    store: Store,
    file: UploadFile,
    parts: list[UploadFile] | None = None,
    provider: Literal["Offline", "Gemini", "OpenAI"] = "Offline",
    force: bool = False,
):
    data = read_file(file)
    if parts:
        if len(parts) > 5:
            raise HTTPException(422, "Combine up to six photos.")
        photos = [data]
        for part in parts:
            photos.append(read_file(part))
            if sum(map(len, photos)) > 12 * 1024**2:
                raise HTTPException(413, "Combined photos exceed 12 MiB.")
        try:
            data = pack_photos(photos)
        except InvalidDocument as exc:
            raise HTTPException(422, str(exc)) from exc
    if provider != "Offline" and not os.getenv(provider.upper() + "_API_KEY"):
        raise HTTPException(503, f"{provider} is not configured. Choose offline OCR.")
    return audit(store, file.filename, data, provider, force)


def sample_bytes(name):
    if name not in SAMPLE_FILES:
        raise HTTPException(404, "Unknown sample.")
    return SAMPLE_FILES[name].read_bytes()


@api.post("/audit/sample/{sample_name}")
def sample(store: Store, sample_name: str, force: bool = False):
    return audit(store, sample_name, sample_bytes(sample_name), force=force)


def preview(data):
    try:
        image = render_document(data)
    except (ValueError, OSError, RuntimeError) as exc:
        raise HTTPException(422, "Unreadable document.") from exc
    image.thumbnail((1100, 1500))
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=90)
    return Response(
        out.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "no-store"}
    )


@api.post("/preview")
def uploaded_preview(file: UploadFile):
    return preview(read_file(file))


@public.get("/preview/sample/{name}")
def sample_preview(name: str):
    return preview(sample_bytes(name))


@public.get("/preview/{id}")
def original(store: WorkspaceStore, id: int):
    lookup(store, id)
    return preview(store.source(id))


@public.get("/exceptions")
def exceptions(store: WorkspaceStore):
    return [invoice(row) for row in store.rows() if row["state"] == "FLAGGED"]


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    revision: int = Field(ge=0)
    confirmed: bool = Field(default=False, strict=True)
    edited: ExtractedInvoice | None
    edited_by: str = Field(default="unspecified", min_length=1)
    reason: str = Field(default="Manual review", min_length=1)


@api.post("/exceptions/{id}/resolve")
def resolve(store: Store, id: int, review: Review):
    lookup(store, id)
    if (
        review.edited is not None
        and not {"edited_by", "reason"} <= review.model_fields_set
    ):
        raise HTTPException(422, "Include the reviewer name and reason for the edit.")
    try:
        store.review(
            id,
            review.revision,
            review.edited,
            edited_by=store.actor,
            reason=review.reason,
            confirmed=review.confirmed,
        )
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    record = lookup(store, id)
    return dict(**record, period=tarms.receipt_period(record))


@api.get("/ledger/export")
def export(store: Store, samples: bool = False):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Date",
            "Supplier",
            "Invoice Number",
            "TIN",
            "Currency",
            "Subtotal",
            "VAT",
            "Total",
        ]
    )
    for row in store.rows():
        if row["state"] in APPROVED and (row["provider"] == "Demo") == samples:
            inv = invoice(row)["extracted"]
            writer.writerow(
                [
                    inv["invoice_date"],
                    tarms.safe_text(inv["supplier_name"]),
                    tarms.safe_text(inv["invoice_number"]),
                    inv["supplier_tin"],
                    inv["currency"],
                    *(
                        f"{signed_amount(inv, key):.2f}"
                        for key in ("subtotal", "vat_amount", "total_amount")
                    ),
                ]
            )
    filename = "samples.csv" if samples else "fiscalguard.csv"
    return Response(
        buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@public.get("/ledger/{id}")
def receipt(store: WorkspaceStore, id: int):
    row = lookup(store, id)
    return {**row, **guidance(store, row)}


class FollowUp(BaseModel):
    status: Literal["Draft", "Sent", "Received", "Resolved"]


@api.post("/ledger/{id}/follow-up")
def follow_up(store: Store, id: int, update: FollowUp):
    lookup(store, id)
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute(
            "SELECT new_value FROM audit_log WHERE invoice_id=? AND field_name='supplier_status' ORDER BY rowid DESC LIMIT 1",
            (id,),
        ).fetchone()
        db.execute(
            """INSERT INTO audit_log(invoice_id,edited_by,reason,field_name,old_value,new_value)
            VALUES(?,?, 'Supplier follow-up','supplier_status',?,?)""",
            (
                id,
                getattr(store, "actor", "Reviewer"),
                previous[0] if previous else "Draft",
                update.status,
            ),
        )
    return {"status": update.status}


@api.delete("/ledger/{id}")
def delete_receipt(store: Store, id: int, revision: int, confirm: Literal["delete"]):
    lookup(store, id)
    result = erase(store, receipt=id, revision=revision, apply=True)
    if not result["receipts"]:
        raise HTTPException(409, "Receipt changed. Reload before deleting.")
    return result


@api.post("/tarms/import")
def import_tarms(
    store: Store, file: UploadFile, period: str | None = Depends(selected_period)
):
    period = period or tarms.current_period()
    data = read_upload(file)
    try:
        schedule = tarms.parse_schedule(data, file.filename or "", period)
    except tarms.InvalidSchedule as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        # Malformed ZIP/XML and CSV errors can contain private cell values.
        logger.warning("Unreadable TaRMS schedule (%s)", type(exc).__name__)
        raise HTTPException(422, "Unreadable TaRMS schedule.") from exc
    report = period_report(store, period, schedule)
    template = (
        data
        if (file.filename or "").lower().endswith(".xlsx")
        and "source_row" in schedule[0]
        else None
    )
    tarms.schedule_for(store, period, replace_with=schedule, workbook=template)
    return report


@api.post("/records/{source}")
def compare_records(
    store: Store,
    source: Literal["bank", "purchases"],
    file: UploadFile,
    period: str | None = Depends(selected_period),
):
    period = period or tarms.current_period()
    data = read_upload(file)
    receipts, _ = period_snapshot(store, period, [])
    try:
        report = records.compare(source, data, file.filename or "", period, receipts)
    except tarms.InvalidSchedule as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(422, "Unreadable records file.") from exc
    return Response(
        report,
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{source}-{period}.csv"',
            "Cache-Control": "no-store",
        },
    )


@api.get("/tarms/claims")
def claims(store: Store, period: str | None = Depends(selected_period)):
    period = period or tarms.current_period()
    try:
        schedule, source = tarms.schedule_for(store, period, template=True)
        _, items = period_snapshot(store, period, schedule)
        content = tarms.claim_draft(source, schedule, items)
    except tarms.InvalidSchedule as exc:
        raise HTTPException(422, str(exc)) from exc
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="claims-draft-{period}.xlsx"',
            "Cache-Control": "no-store",
        },
    )


@api.get("/tarms/export")
def export_tarms(
    store: Store,
    period: str | None = Depends(selected_period),
    format: Literal["csv", "xlsx"] = "csv",
):
    period = period or tarms.current_period()
    _, items = period_snapshot(store, period)
    if format == "xlsx":
        content = tarms.export_xlsx(items)
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        content = tarms.export_csv(items)
        media_type = "text/csv"
    return Response(
        content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="tarms-{period}.{format}"',
            "Cache-Control": "no-store",
        },
    )


app.include_router(api)
app.include_router(public)
