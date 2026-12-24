"""HTTP adapter for the FiscalGuard ledger."""

import csv
import io
import os
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from backend.dashboard import APPROVED, SAMPLE_FILES, invoice, summary
from src.errors import AuditConflict, InvalidDocument, VisionError
from src.extractor import render_document
from src.ingest import Ledger
from src.schemas import ExtractedInvoice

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
    field = " ".join(map(str, issue["loc"][1:])) or "Request"
    return JSONResponse({"detail": f"{field} — {issue['msg']}"}, status_code=422)


@app.exception_handler(Exception)
async def unexpected_error(request, exc):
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


def ledger(x_workspace: Annotated[str, Header(pattern=r"^[a-f0-9-]{36}$")]):
    return Ledger(os.getenv("FISCALGUARD_DB", "fiscalguard.db"), x_workspace)


Store = Annotated[Ledger, Depends(ledger)]


def lookup(store, id):
    for row in store.rows():
        if row["id"] == id:
            return invoice(row)
    raise HTTPException(404, "Invoice not found.")


@app.get("/api/dashboard")
def dashboard(store: Store, days: int = Query(30, ge=1, le=90)):
    return summary([invoice(row) for row in store.rows()], days)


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
    provider: Literal["Offline", "Gemini", "OpenAI"] = "Offline",
    force: bool = False,
):
    data = read_file(file)
    if provider != "Offline" and not os.getenv(provider.upper() + "_API_KEY"):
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
def uploaded_preview(file: UploadFile):
    return preview(read_file(file))


@app.get("/api/preview/sample/{name}")
def sample_preview(name: str):
    return preview(sample_bytes(name))


@app.get("/api/preview/{id}")
def original(store: Store, id: int):
    lookup(store, id)
    return preview(store.source(id))


@app.get("/api/exceptions")
def exceptions(store: Store):
    return [invoice(row) for row in store.rows() if row["state"] == "FLAGGED"]


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    edited: ExtractedInvoice | None
    edited_by: str = "unspecified"
    reason: str = "Manual review"


@app.post("/api/exceptions/{id}/resolve")
def resolve(store: Store, id: int, review: Review):
    lookup(store, id)
    try:
        store.review(
            id,
            review.revision,
            review.edited,
            edited_by=review.edited_by,
            reason=review.reason,
        )
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return lookup(store, id)


def safe_text(value):
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


@app.get("/api/ledger/export")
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
