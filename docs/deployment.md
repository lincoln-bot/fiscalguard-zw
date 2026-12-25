# Deploy the FiscalGuard demo

[Return to the project guide](../README.md)

Use fictional data. Free availability depends on plan eligibility. Vercel Hobby is for personal, non-commercial projects. Check the [Hobby terms](https://vercel.com/docs/plans/hobby) before business use. [Render Free](https://render.com/docs/free) can spin down when idle and its filesystem is ephemeral. SQLite records and originals can disappear on restart, redeploy or spin-down.

1. In Render select **New → Web Service** and connect `lincoln-bot/fiscalguard-zw` on `main`. Choose **Docker** and **Free**. Leave Root Directory empty, set Dockerfile Path to `./backend/Dockerfile` and Docker Build Context Directory to `.`. Leave the Docker command empty. The image installs ZBar and Tesseract and runs `uvicorn src.api:app` on Render's `PORT`. Set Health Check Path to `/`. Set a fresh random `APP_ADMIN_SECRET` (at least 24 characters) in the Render environment. Deploy and copy the public service origin, for example `https://your-api.onrender.com`.
2. In Vercel select **Add New → Project** and import the same repository. Select **Hobby** if eligible, set Root Directory to `frontend`, framework to **Vite**, Node.js to **24.x**, install command to `npm ci`, build command to `npm run build` and output directory to `dist`. Set the production environment variable `VITE_API_URL` to the Render origin without a trailing slash or `/api`. Deploy.
3. Check that the Render service root (`/`) returns `{"status":"ok","service":"FiscalGuard ZW API"}`. The API allows requests from any origin, including Vercel previews, with CORS credentials disabled. If the API origin changes, update Vercel and rebuild the frontend.
4. Load the Vercel URL, allow time for a cold start and follow the [queue walkthrough](../README.md#demo-walkthrough) with samples 01 and 09. Keep paid provider keys off a public demo. CORS does not prevent direct API usage.

## Storage and access

The default `fiscalguard.db` stores original documents and history unencrypted. The React client keeps a random workspace key in browser local storage. Clearing it loses access while records may remain on disk. Anyone with the workspace ID can read receipts, original images and audit history. Writes and sensitive downloads also require the shared admin secret. For private self-hosting set `FISCALGUARD_DB` to a writable persistent path. The login form sends the secret as a bearer token. Use HTTPS. Never put the secret in Vite or Git.

Use fictional data on public demos. Before processing sensitive documents, enforce authentication and user permissions upstream, restrict storage access, establish retention, encryption and backups, control provider access and verify local tax settings and export mappings with the responsible accountant.

## Building behind a TLS proxy

The Dockerfile's optional BuildKit mount supplies trusted CA certificates to pip during installation. It is separate from the runtime admin password. If your build host uses a managed TLS proxy, use its trusted public CA bundle.

```bash
docker build --secret id=ca,src=/etc/ssl/certs/ca-certificates.crt -f backend/Dockerfile -t fiscalguard .
```

Pass the admin secret at runtime through the hosting environment. The build context excludes the root `.env`.
