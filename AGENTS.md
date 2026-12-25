# Project Rules: FiscalGuard ZW

- **Goal:** Build a Zimbabwean supplier invoice & ZIMRA FDMS compliance reconciler.
- **Tech Stack:** Python 3.11+, Pydantic v2, SQLite (`sqlite3`), `pyzbar`, FastAPI, React, TypeScript, Vite, `pytest`.
- **VAT & Currency Rules:** Use the invoice-date VAT profile (15% before 2026, 15.5% from 2026) and allowed currencies (`USD`, `ZiG`) as constants in `src/config.py`. Never hardcode tax rates inside functions.
- **Testing & Sandbox Rules:** Always write unit tests in `tests/` and run `pytest` before finishing any task. Mock all external LLM API calls in `pytest` (the test sandbox has no internet access).
- **Security:** Never hardcode API keys; always load them via `os.getenv()`.
