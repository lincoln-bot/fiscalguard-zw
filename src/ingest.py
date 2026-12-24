"""SQLite document store with atomic status history and optimistic review locking."""

import hashlib
import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from src.errors import AuditConflict
from src.extractor import extract_invoice, is_sample
from src.schemas import ExtractedInvoice
from src.validator import FORMATS, valid_field, validate_invoice


def file_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Ledger:
    def __init__(self, path: str | Path = "fiscalguard.db", workspace: str = "local"):
        self.path = path
        self.workspace = workspace
        with self.connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS invoices(
              id INTEGER PRIMARY KEY, workspace TEXT NOT NULL, digest TEXT NOT NULL,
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

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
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
        fields = ("supplier_tin", "device_id", "receipt_counter")
        if not all(valid_field(key, getattr(inv, key)) for key in fields):
            return None
        row = db.execute(
            """SELECT id FROM invoices WHERE workspace=?
               AND json_extract(extracted,'$.supplier_tin')=?
               AND ltrim(json_extract(extracted,'$.device_id'), '0')=?
               AND json_extract(extracted,'$.receipt_counter')=?
               AND id != ? ORDER BY id LIMIT 1""",
            (
                self.workspace,
                inv.supplier_tin,
                inv.device_id.lstrip("0"),
                inv.receipt_counter,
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
        result = validate_invoice(inv)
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

    def review(
        self,
        id: int,
        revision: int,
        edited: ExtractedInvoice | None,
        *,
        edited_by: str = "unspecified",
        reason: str = "Manual review",
    ) -> str:
        if not edited_by.strip() or not reason.strip():
            raise ValueError("Reviewer and reason cannot be blank.")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM invoices WHERE id=? AND workspace=? AND state='FLAGGED' AND revision=?",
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
                inv.confidence_score = original.confidence_score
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
                result = validate_invoice(inv)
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
