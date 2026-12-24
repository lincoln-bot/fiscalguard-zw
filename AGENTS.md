# FiscalGuard ZW

- Use Python 3.11+, FastAPI, Pydantic v2, SQLite, pyzbar and the React client.
- Keep VAT rates, date cutovers and currency settings in src/config.py. Use Decimal for tax arithmetic.
- Keep local validation and TaRMS claim eligibility separate. Preserve the original evidence and review history.
- Write tests in tests/ and run pytest before finishing. Mock all external LLM APIs.
- Never hardcode credentials. Read server secrets from environment variables.
