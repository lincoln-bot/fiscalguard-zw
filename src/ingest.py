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
from src.validator import validate_invoice


def fiscal_key(inv):
    if (
        inv.supplier_tin
        and inv.device_id
        and inv.device_id.isascii()
        and inv.device_id.isdigit()
        and inv.receipt_counter
    ):
        return json.dumps(
            [inv.supplier_tin, inv.device_id.lstrip("0"), inv.receipt_counter]
        )
    return None


def changes(old, new, path=""):
    if isinstance(old, dict) and isinstance(new, dict):
        for key in sorted(old.keys() | new.keys()):
            yield from changes(
                old.get(key), new.get(key), f"{path}.{key}" if path else key
            )
    elif isinstance(old, list) and isinstance(new, list):
        from itertools import zip_longest

        for index, (a, b) in enumerate(zip_longest(old, new)):
            yield from changes(a, b, f"{path}[{index}]")
    elif old != new:
        yield path, json.dumps(old), json.dumps(new)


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
            CREATE TABLE IF NOT EXISTS audit_log(
              id INTEGER PRIMARY KEY, invoice_id INTEGER NOT NULL REFERENCES invoices(id),
              edited_by TEXT NOT NULL CHECK(length(trim(edited_by))>0),
              reason TEXT NOT NULL CHECK(length(trim(reason))>0), field_name TEXT NOT NULL,
              old_value TEXT NOT NULL, new_value TEXT NOT NULL,
              timestamp TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
              BEGIN SELECT RAISE(ABORT, 'Audit log is append-only'); END;
            CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
              BEGIN SELECT RAISE(ABORT, 'Audit log is append-only'); END;
            CREATE TRIGGER IF NOT EXISTS audit_no_replace BEFORE INSERT ON audit_log
              WHEN EXISTS (SELECT 1 FROM audit_log WHERE id=NEW.id)
              BEGIN SELECT RAISE(ABORT, 'Audit log is append-only'); END;
            CREATE TABLE IF NOT EXISTS schedules(
              workspace TEXT NOT NULL, period TEXT NOT NULL, entries TEXT NOT NULL,
              PRIMARY KEY(workspace, period));
            """)
            if db.execute("PRAGMA user_version").fetchone()[0] < 1:
                db.execute("BEGIN IMMEDIATE")
                if db.execute("PRAGMA user_version").fetchone()[0] < 1:
                    self._migrate(db)

    def _migrate(self, db):
        db.execute("ALTER TABLE invoices ADD COLUMN fiscal_key TEXT")
        db.execute(
            "CREATE UNIQUE INDEX fiscal_identity ON invoices(workspace,fiscal_key)"
        )
        # Recheck historical decisions under current rules. Preserve the original history.
        for row in db.execute(
            "SELECT * FROM invoices WHERE extracted IS NOT NULL ORDER BY id"
        ):
            data = json.loads(row["extracted"])
            for item in data["line_items"]:
                if item.get("tax") == "zero":
                    item["tax"] = "zero_rated"
            inv = ExtractedInvoice.model_validate(data)
            result = validate_invoice(inv)
            key = fiscal_key(inv)
            if db.execute(
                "SELECT 1 FROM invoices WHERE workspace=? AND fiscal_key=?",
                (row["workspace"], key),
            ).fetchone():
                key = None
                result.status = "FLAGGED"
                result.failure_reasons.append("Duplicate fiscal identity.")
            state = "REJECTED" if row["state"] == "REJECTED" else "FLAGGED"
            db.execute(
                """UPDATE invoices SET fiscal_key=?,extracted=?,validation=?,state=?,
                       revision=revision+1 WHERE id=?""",
                (
                    key,
                    inv.model_dump_json(),
                    result.model_dump_json(),
                    state,
                    row["id"],
                ),
            )
            self.record(db, row["id"])
        db.execute("PRAGMA user_version=1")

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.row_factory = sqlite3.Row
            yield db

    def rows(self, db=None) -> list[sqlite3.Row]:
        if db is None:
            with self.connect() as conn:
                return self.rows(conn)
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
        key = fiscal_key(inv)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            other = db.execute(
                "SELECT id FROM invoices WHERE workspace=? AND fiscal_key=?",
                (self.workspace, key),
            ).fetchone()
            if other and (not existing or existing["id"] != other["id"]):
                if existing:
                    raise AuditConflict(
                        "Another receipt already has this fiscal identity."
                    )
                return other["id"], True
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
                "UPDATE invoices SET state='EXTRACTED',extracted=?,fiscal_key=? WHERE id=?",
                (inv.model_dump_json(), key, id),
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
        edited_by: str,
        reason: str,
    ) -> str:
        if not reason.strip() or not edited_by.strip():
            raise ValueError("Reviewer and reason are required.")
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
            key = row["fiscal_key"]
            edits = []
            if edited is not None:
                inv = ExtractedInvoice.model_validate(edited.model_dump())
                original = ExtractedInvoice.model_validate_json(extracted)
                if (
                    inv.confidence_score != original.confidence_score
                    or inv.qr_payload_raw != original.qr_payload_raw
                ):
                    raise ValueError(
                        "Extraction confidence and QR evidence are read-only."
                    )
                key = fiscal_key(inv)
                if db.execute(
                    "SELECT 1 FROM invoices WHERE workspace=? AND fiscal_key=? AND id<>?",
                    (self.workspace, key, id),
                ).fetchone():
                    raise ValueError("Duplicate fiscal identity.")
                result = validate_invoice(inv)
                state = (
                    "MANUALLY_APPROVED" if result.status == "APPROVED" else "FLAGGED"
                )
                extracted, validation = inv.model_dump_json(), result.model_dump_json()
                edits.extend(changes(original.model_dump(), inv.model_dump()))
            if state != row["state"]:
                edits.extend(changes(row["state"], state, "state"))
            db.execute(
                """UPDATE invoices SET state=?,extracted=?,validation=?,fiscal_key=?,
                       revision=revision+1,updated_at=CURRENT_TIMESTAMP WHERE id=?""",
                (state, extracted, validation, key, id),
            )
            db.executemany(
                """INSERT INTO audit_log(invoice_id,edited_by,reason,field_name,old_value,new_value)
                            VALUES (?,?,?,?,?,?)""",
                [(id, edited_by.strip(), reason.strip(), *edit) for edit in edits],
            )
            self.record(db, id)
            return state
