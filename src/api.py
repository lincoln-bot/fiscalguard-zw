"""HTTP adapter for the FiscalGuard ledger."""

import csv
import hmac
import io
import logging
import os
import secrets
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from backend.dashboard import SAMPLE_FILES, invoice, snapshot, summary
from src.errors import AuditConflict, InvalidDocument, VisionError
from src.extractor import Provider, render_document
from src.ingest import Ledger
from src.schemas import ExtractedInvoice, InvoiceFields
from src.tarms import (
    current_period,
    export_csv,
    parse_schedule,
    safe_text,
    save_schedule,
)

logger = logging.getLogger(__name__)
SALT = secrets.token_bytes(32)


def authenticate(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
):
    secret = os.getenv("APP_ADMIN_SECRET", "")
    if len(secret) < 16 or len(set(secret)) < 2:
        raise HTTPException(503, "Configure a strong APP_ADMIN_SECRET.")
    token = credentials.credentials if credentials else ""

    def digest(value):
        return hmac.digest(SALT, value.encode(), "sha256")

    if not hmac.compare_digest(digest(token), digest(secret)):
        raise HTTPException(
            401, "Invalid administrator token.", headers={"WWW-Authenticate": "Bearer"}
        )


def vat_period(
    period: Annotated[
        str | None, Query(pattern=r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])$")
    ] = None,
):
    return period or current_period()


Period = Annotated[str, Depends(vat_period)]


app = FastAPI(title="FiscalGuard ZW")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    issue = exc.errors()[0]
    logger.warning(
        "request_validation_failed",
        extra={"issue_type": issue["type"], "method": request.method},
    )
    field = " ".join(map(str, issue["loc"][1:])) or "Request"
    return JSONResponse({"detail": f"{field} — {issue['msg']}"}, status_code=422)


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    logger.warning(
        "api_request_failed",
        extra={
            "status_code": exc.status_code,
            "method": request.method,
            "route": request.scope["route"].path,
        },
    )
    return JSONResponse(
        {"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers
    )


@app.exception_handler(Exception)
async def unexpected_error(request, exc):
    logger.error(
        "api_error",
        extra={"exception_type": type(exc).__name__, "method": request.method},
    )
    return JSONResponse(
        {
            "detail": "The audit service encountered an error. Refresh the workspace and try again."
        },
        status_code=500,
        headers={"Access-Control-Allow-Origin": "*"},
    )


@app.get("/")
def healthcheck():
    return {"status": "ok", "service": "FiscalGuard ZW API"}


def ledger(
    x_workspace: Annotated[UUID, Header()], _: Annotated[None, Depends(authenticate)]
):
    return Ledger(os.getenv("FISCALGUARD_DB", "fiscalguard.db"), str(x_workspace))


Store = Annotated[Ledger, Depends(ledger)]


def lookup(store, id):
    for row in store.rows():
        if row["id"] == id:
            return invoice(row)
    raise HTTPException(404, "Invoice not found.")


@app.get("/api/dashboard")
def dashboard(store: Store, period: Period):
    return summary(*snapshot(store, period), period)


@app.get("/api/ledger")
def entries(store: Store):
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
        raise HTTPException(
            502, "Extraction failed. Check your provider or try offline OCR."
        ) from exc
    return dict(**lookup(store, id), duplicate=duplicate)


def read_file(file):
    data = file.file.read(12 * 1024**2 + 1)
    if len(data) > 12 * 1024**2:
        raise HTTPException(413, "File exceeds 12 MiB.")
    if not data.startswith((b"%PDF", b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")):
        raise HTTPException(415, "Choose a PDF, PNG or JPEG.")
    return data


@app.post("/api/audit/upload")
def upload(
    store: Store,
    file: UploadFile,
    provider: Provider = "Offline",
    force: bool = False,
    consent: bool = False,
):
    if provider != "Offline" and not consent:
        raise HTTPException(
            422, "Explicit consent is required for external processing."
        )
    data = read_file(file)
    providers = ("OpenAI", "Gemini") if provider == "OpenAIThenGemini" else (provider,)
    if provider != "Offline" and not all(
        os.getenv(p.upper() + "_API_KEY") for p in providers
    ):
        raise HTTPException(503, f"{provider} is not configured. Choose offline OCR.")
    return audit(store, file.filename, data, provider, force)


def sample_bytes(name):
    if name not in SAMPLE_FILES:
        raise HTTPException(404, "Unknown sample.")
    return SAMPLE_FILES[name].read_bytes()


@app.post("/api/audit/sample/{sample_name}")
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


@app.post("/api/preview")
def uploaded_preview(file: UploadFile, store: Store):
    return preview(read_file(file))


@app.get("/api/preview/sample/{name}")
def sample_preview(name: str, store: Store):
    return preview(sample_bytes(name))


@app.get("/api/preview/{id}")
def original(store: Store, id: int):
    lookup(store, id)
    return preview(store.source(id))


@app.get("/api/exceptions")
def exceptions(store: Store):
    return [invoice(row) for row in store.rows() if row["state"] == "FLAGGED"]


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: int = Field(ge=0)
    edited: InvoiceFields | None
    reason: str = Field(min_length=1, max_length=1000, pattern=r"\S")
    edited_by: str = Field(min_length=1, max_length=120, pattern=r"\S")


@app.post("/api/exceptions/{id}/resolve")
def resolve(store: Store, id: int, review: Review):
    original = lookup(store, id)["extracted"]
    edited = None
    if review.edited is not None:
        edited = ExtractedInvoice(
            **review.edited.model_dump(),
            confidence_score=original["confidence_score"],
            qr_payload_raw=original["qr_payload_raw"],
        )
    try:
        store.review(
            id,
            review.revision,
            edited,
            edited_by=review.edited_by,
            reason=review.reason,
        )
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return lookup(store, id)


@app.post("/api/tarms/import")
def import_tarms(store: Store, period: Period, file: UploadFile):
    data = file.file.read(12 * 1024**2 + 1)
    if len(data) > 12 * 1024**2:
        raise HTTPException(413, "File exceeds 12 MiB.")
    try:
        entries = parse_schedule(data, file.filename or "", period)
    except Exception as exc:
        logger.warning(
            "schedule_parse_failed", extra={"exception_type": type(exc).__name__}
        )
        raise HTTPException(
            422, "Invalid schedule. Check the headers, VAT period and values."
        ) from exc
    save_schedule(store, period, entries)
    return dashboard(store, period)


@app.get("/api/tarms/export")
def export_tarms(store: Store, period: Period):
    _, items = snapshot(store, period)
    return Response(
        export_csv(items),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="tarms-{period}.csv"'},
    )


@app.get("/api/ledger/export")
def export(store: Store, period: Period, samples: bool = False):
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
    rows = (
        [invoice(r) for r in store.rows() if r["provider"] == "Demo"]
        if samples
        else snapshot(store, period)[0]
    )
    for row in rows:
        if (samples and row["state"] in ("APPROVED", "MANUALLY_APPROVED")) or (
            not samples and row["reconciliation"]["tag"] == "CLAIM"
        ):
            inv = row["extracted"]
            writer.writerow(
                [
                    inv["invoice_date"],
                    safe_text(inv["supplier_name"]),
                    safe_text(inv["invoice_number"]),
                    inv["supplier_tin"],
                    inv["currency"],
                    *(
                        f"{inv[key]:.2f}"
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
