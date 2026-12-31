"""SQLite document store with atomic status history and optimistic review locking."""

import hashlib
import json
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from sqlcipher3 import dbapi2 as sqlite3

from src.errors import AuditConflict
from src.extractor import extract_invoice, is_sample
from src.schemas import ExtractedInvoice
from src.security import db_key
from src.validator import FORMATS, parse_fdms_qr, valid_field, validate_invoice


def file_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Ledger:
    def __init__(self, path: str | Path = "fiscalguard.db", workspace: str = "local"):
        self.path = path
        self.workspace = workspace
        with self.connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS buyers(workspace TEXT PRIMARY KEY, tin TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS invoices(
              id INTEGER PRIMARY KEY AUTOINCREMENT, workspace TEXT NOT NULL, digest TEXT NOT NULL,
              filename TEXT NOT NULL, source BLOB NOT NULL, provider TEXT NOT NULL,
              state TEXT NOT NULL CHECK(state IN ('PENDING','EXTRACTED','APPROVED','FLAGGED','MANUALLY_APPROVED','REJECTED')),
              extracted TEXT, validation TEXT, revision INTEGER NOT NULL DEFAULT 0,
              created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
              UNIQUE(workspace,digest));
            CREATE INDEX IF NOT EXISTS fiscal_receipt ON invoices(
              workspace, json_extract(extracted,'$.supplier_tin'),
              ltrim(json_extract(extracted,'$.device_id'), '0'),
              json_extract(extracted,'$.receipt_counter'));
            CREATE TABLE IF NOT EXISTS audit_log(
              invoice_id INTEGER NOT NULL REFERENCES invoices(id),
              edited_by TEXT NOT NULL, reason TEXT NOT NULL, field_name TEXT NOT NULL,
              old_value TEXT, new_value TEXT, timestamp TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS history(
              event INTEGER PRIMARY KEY, invoice_id INTEGER REFERENCES invoices(id),
              state TEXT, extracted TEXT, validation TEXT, occurred_at TEXT DEFAULT CURRENT_TIMESTAMP);
            """)

    def buyer(self):
        with self.connect() as db:
            row = db.execute(
                "SELECT tin FROM buyers WHERE workspace=?", (self.workspace,)
            ).fetchone()
            return row[0] if row else None

    def configure_buyer(self, tin):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not valid_field("buyer_tin", tin) or self.buyer():
                raise ValueError(
                    "Enter a valid buyer TIN for an unconfigured workspace."
                )
            db.execute("INSERT INTO buyers VALUES(?,?)", (self.workspace, tin))
            # Existing approvals must also satisfy the new ownership and QR checks.
            for row in db.execute(
                "SELECT * FROM invoices WHERE workspace=? AND state IN ('APPROVED','MANUALLY_APPROVED')",
                (self.workspace,),
            ).fetchall():
                inv = ExtractedInvoice.model_validate_json(row["extracted"])
                result = self.review_checks(db, row["id"], inv, tin, False)
                if result.status == "FLAGGED":
                    db.execute(
                        "UPDATE invoices SET state='FLAGGED',validation=?,revision=revision+1 WHERE id=?",
                        (result.model_dump_json(), row["id"]),
                    )
                    self.record(db, row["id"])

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
            db.execute(f"""PRAGMA key = "x'{db_key()}'" """)
            try:
                db.execute("SELECT count(*) FROM sqlite_master").fetchone()
            except (MemoryError, sqlite3.Error) as exc:
                raise sqlite3.DatabaseError(
                    "Unable to unlock ledger. Check the database and encryption key."
                ) from exc
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("PRAGMA secure_delete=ON")
            db.row_factory = sqlite3.Row
            yield db

    def rows(self) -> list[sqlite3.Row]:
        with self.connect() as db:
            return db.execute(
                "SELECT id,filename,state,extracted,validation,revision,created_at,updated_at,provider,digest FROM invoices WHERE workspace=? AND validation IS NOT NULL ORDER BY id DESC",
                (self.workspace,),
            ).fetchall()

    def source(self, id: int) -> bytes:
        with self.connect() as db:
            return db.execute(
                "SELECT source FROM invoices WHERE workspace=? AND id=?",
                (self.workspace, id),
            ).fetchone()[0]

    @staticmethod
    def record(db: sqlite3.Connection, id: int) -> None:
        db.execute(
            "INSERT INTO history(invoice_id,state,extracted,validation) SELECT id,state,extracted,validation FROM invoices WHERE id=?",
            (id,),
        )

    def _duplicate(self, db, inv: ExtractedInvoice, exclude_id: int = 0) -> int | None:
        # The expression index covers existing ledgers and follows corrections.
        fields = ("supplier_tin", "device_id", "receipt_counter", "fiscal_day")
        if not all(valid_field(key, getattr(inv, key)) for key in fields):
            return None
        row = db.execute(
            """SELECT id FROM invoices WHERE workspace=?
               AND json_extract(extracted,'$.supplier_tin')=?
               AND ltrim(json_extract(extracted,'$.device_id'), '0')=?
               AND json_extract(extracted,'$.receipt_counter')=?
               AND json_extract(extracted,'$.fiscal_day')=?
               AND id != ? ORDER BY id LIMIT 1""",
            (
                self.workspace,
                inv.supplier_tin,
                inv.device_id.lstrip("0"),
                inv.receipt_counter,
                inv.fiscal_day,
                exclude_id,
            ),
        ).fetchone()
        return row["id"] if row else None

    def audit(
        self, name: str, data: bytes, provider: str = "Offline", *, force: bool = False
    ) -> tuple[int, bool]:
        digest = file_hash(data)
        with self.connect() as db:
            existing = db.execute(
                "SELECT id,revision FROM invoices WHERE workspace=? AND digest=?",
                (self.workspace, digest),
            ).fetchone()
            if existing and not force:
                return existing[0], True
        # Avoid holding the writer lock during OCR or a remote request.
        inv = extract_invoice(data, provider)
        if is_sample(data):
            provider = "Demo"
        result = validate_invoice(inv, buyer_tin=self.buyer())
        with self.connect() as db:
            # Serialize the fiscal lookup and write, including concurrent uploads.
            db.execute("BEGIN IMMEDIATE")
            duplicate = self._duplicate(db, inv, existing["id"] if existing else 0)
            if duplicate:
                return duplicate, True
            if existing:
                id = existing["id"]
                cur = db.execute(
                    """UPDATE invoices SET filename=?,provider=?,state='PENDING',
                       extracted=NULL,validation=NULL,revision=revision+1,updated_at=CURRENT_TIMESTAMP
                       WHERE workspace=? AND id=? AND revision=?""",
                    (name, provider, self.workspace, id, existing["revision"]),
                )
                if not cur.rowcount:
                    raise AuditConflict(
                        "Receipt changed during re-scan. Refresh and review the latest audit."
                    )
            else:
                cur = db.execute(
                    "INSERT INTO invoices(workspace,digest,filename,source,provider,state) VALUES(?,?,?,?,?,'PENDING') ON CONFLICT(workspace,digest) DO NOTHING",
                    (self.workspace, digest, name, data, provider),
                )
                if not cur.rowcount:
                    return db.execute(
                        "SELECT id FROM invoices WHERE workspace=? AND digest=?",
                        (self.workspace, digest),
                    ).fetchone()[0], True
                id = cur.lastrowid
            self.record(db, id)
            db.execute(
                "UPDATE invoices SET state='EXTRACTED',extracted=? WHERE id=?",
                (inv.model_dump_json(), id),
            )
            self.record(db, id)
            db.execute(
                "UPDATE invoices SET state=?,validation=? WHERE id=?",
                (result.status, result.model_dump_json(), id),
            )
            self.record(db, id)
            return id, False

    @staticmethod
    def review_checks(db, id, inv, tin, confirmed):
        scan = db.execute(
            "SELECT extracted FROM history WHERE invoice_id=? AND state='EXTRACTED' ORDER BY event DESC LIMIT 1",
            (id,),
        ).fetchone()
        source = ExtractedInvoice.model_validate_json(scan[0]) if scan else inv
        if (
            source.verification_code
            and inv.qr_payload_raw
            and not inv.verification_code
        ):
            inv.verification_code = source.verification_code
        if (
            tin
            and valid_field("buyer_tin", source.buyer_tin)
            and source.buyer_tin != tin
        ):
            inv.buyer_tin = source.buyer_tin
        unsupported = (
            not source.device_id
            and bool(inv.device_id)
            and not parse_fdms_qr(inv.qr_payload_raw or "")
        )
        return validate_invoice(
            inv, buyer_tin=tin, confirmed=confirmed, unsupported_device=unsupported
        )

    def review(
        self,
        id: int,
        revision: int,
        edited: ExtractedInvoice | None,
        *,
        edited_by: str = "unspecified",
        reason: str = "Manual review",
        confirmed: bool = False,
    ) -> str:
        if not edited_by.strip() or not reason.strip():
            raise ValueError("Reviewer and reason cannot be blank.")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM invoices WHERE id=? AND workspace=? AND state IN ('FLAGGED','APPROVED','MANUALLY_APPROVED') AND revision=?",
                (id, self.workspace, revision),
            ).fetchone()
            if not row:
                raise ValueError("Review changed. Refresh the queue.")
            state = "REJECTED"
            extracted, validation = row["extracted"], row["validation"]
            changes = []
            if edited is not None:
                inv = ExtractedInvoice.model_validate(edited.model_dump())
                original = ExtractedInvoice.model_validate_json(extracted)
                inv.qr_payload_raw = original.qr_payload_raw
                if inv.receipt_global_no is None and inv.qr_payload_raw:
                    inv.receipt_global_no = original.receipt_global_no
                inv.confidence_score = original.confidence_score
                inv.raw_text = original.raw_text
                inv.field_confidence = original.field_confidence
                inv.scan_warnings = original.scan_warnings
                before = original.model_dump()
                for field, value in inv.model_dump().items():
                    if value == before[field]:
                        continue
                    if field in FORMATS and not valid_field(field, value):
                        raise ValueError(
                            f"Invalid {field}: expected {FORMATS[field][1]}."
                        )
                    changes.append((field, before[field], value))
                if self._duplicate(db, inv, id):
                    raise ValueError("Duplicate fiscal receipt in this workspace.")
                submitted_tin, submitted_code = inv.buyer_tin, inv.verification_code
                result = self.review_checks(db, id, inv, self.buyer(), confirmed)
                if submitted_tin != inv.buyer_tin:
                    raise ValueError(
                        "The original buyer TIN belongs to another business. Request a corrected invoice or rescan."
                    )
                if submitted_code != inv.verification_code:
                    raise ValueError(
                        "Keep the printed verification code for QR comparison."
                    )
                if confirmed:
                    changes.append(
                        ("source_checked", None, "All fields and line items")
                    )
                state = (
                    "MANUALLY_APPROVED" if result.status == "APPROVED" else "FLAGGED"
                )
                extracted, validation = inv.model_dump_json(), result.model_dump_json()
            else:
                changes.append(("state", row["state"], state))
            if not db.execute(
                "UPDATE invoices SET state=?,extracted=?,validation=?,revision=revision+1,updated_at=CURRENT_TIMESTAMP WHERE id=? AND revision=?",
                (state, extracted, validation, id, revision),
            ).rowcount:
                raise ValueError("Review changed. Refresh the queue.")

            def stored(value):
                return json.dumps(value) if isinstance(value, list) else value

            db.executemany(
                """INSERT INTO audit_log(invoice_id, edited_by, reason, field_name,
                   old_value, new_value) VALUES(?,?,?,?,?,?)""",
                [
                    (
                        id,
                        edited_by.strip(),
                        reason.strip(),
                        key,
                        stored(old),
                        stored(new),
                    )
                    for key, old, new in changes
                ],
            )
            self.record(db, id)
            return state
