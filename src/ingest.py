"""SQLite document store with atomic status history and optimistic review locking."""

import hashlib
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from src.errors import AuditConflict
from src.extractor import extract_invoice, is_sample
from src.schemas import ExtractedInvoice
from src.validator import validate_invoice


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

    def review(self, id: int, revision: int, edited: ExtractedInvoice | None) -> str:
        with self.connect() as db:
            row = db.execute(
                "SELECT * FROM invoices WHERE id=? AND workspace=? AND state='FLAGGED' AND revision=?",
                (id, self.workspace, revision),
            ).fetchone()
            if not row:
                raise ValueError("Review changed. Refresh the queue.")
            state = "REJECTED"
            extracted, validation = row["extracted"], row["validation"]
            if edited is not None:
                inv = ExtractedInvoice.model_validate(edited.model_dump())
                inv.qr_payload_raw = ExtractedInvoice.model_validate_json(
                    extracted
                ).qr_payload_raw
                result = validate_invoice(inv)
                state = (
                    "MANUALLY_APPROVED" if result.status == "APPROVED" else "FLAGGED"
                )
                extracted, validation = inv.model_dump_json(), result.model_dump_json()
            if not db.execute(
                "UPDATE invoices SET state=?,extracted=?,validation=?,revision=revision+1,updated_at=CURRENT_TIMESTAMP WHERE id=? AND revision=?",
                (state, extracted, validation, id, revision),
            ).rowcount:
                raise ValueError("Review changed. Refresh the queue.")
            self.record(db, id)
            return state
