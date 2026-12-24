# Deployment

Build the API image from the repository root with `docker build -f backend/Dockerfile -t fiscalguard-api .`. The non-root process runs on port 8100 unless `PORT` is set. The image installs Poppler, ZBar and Tesseract. Inject a high-entropy `APP_ADMIN_SECRET` at runtime. Use a secret manager and HTTPS. See [configuration](../.env.example) for optional provider variables.

Mount a persistent directory writable by the container's fiscal user at `/app/storage` or set `FISCALGUARD_DB` to a protected persistent SQLite path. Back up the database before rollout. Initial access migrates existing receipts, preserves history and sends non-rejected historical records back to review. Store backups securely. SQLite triggers protect the audit log against ordinary updates and deletes. An administrator with filesystem or schema access can still alter the database.

Build the frontend with Node.js 24 and `npm ci && npm run build` in `frontend/`. Serve `dist/` over HTTPS. Route `/api` to FastAPI or set `VITE_API_URL` to the trusted API origin before building. Never put administrator tokens or provider keys in Vite variables. The browser stores a workspace UUID and holds the token in memory. Clearing site data loses the local workspace reference.

Use a private deployment. The shared administrator token does not identify individual reviewers. Add individual authentication, workspace authorization, restricted origins, rate limits, encrypted storage and retention controls for a multi-user deployment. Use fictional data until the [privacy checks](../README.md#privacy-and-deployment) are complete.
