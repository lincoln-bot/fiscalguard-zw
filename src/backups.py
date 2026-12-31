"""Run as a single scheduled worker alongside the API, with a separate backup volume."""

import logging
import os
import time
from datetime import UTC, datetime
from pathlib import Path

from src.manage import snapshot

log = logging.getLogger(__name__)


def run_once(source, folder, keep_days=None):
    if not source.is_file():
        return False
    if keep_days is not None and keep_days < 1:
        raise ValueError("Backup retention must be positive.")
    now = datetime.now(UTC)
    snapshot(source, folder / now.strftime("fiscal-%Y%m%d-%H%M%S-%f.enc"))
    if keep_days:
        for old in folder.glob("fiscal-????????-??????-??????.enc"):
            if old.stat().st_mtime < now.timestamp() - 86400 * keep_days:
                old.unlink()
    return True


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    os.umask(0o077)
    path = Path(os.environ["FISCALGUARD_DB"])
    folder = Path(os.environ["FISCALGUARD_BACKUP_DIR"])
    days = os.getenv("FISCALGUARD_BACKUP_DAYS")
    while True:
        try:
            ready = run_once(path, folder, int(days) if days else None)
            log.info("Encrypted snapshot verified." if ready else "Waiting for ledger.")
            time.sleep(86400 if ready else 60)
        except Exception as exc:  # noqa: BLE001 - prevent private exception details reaching logs
            log.error(
                "Backup failed (%s). Retrying in five minutes.", type(exc).__name__
            )
            time.sleep(300)
