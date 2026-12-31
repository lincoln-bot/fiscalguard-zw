# Secure deployment and recovery

Use synthetic documents until the [privacy checklist](privacy.md) and real-layout evaluation are complete. Run the following commands from the repository root using the backend virtual environment.

## Accounts and secrets

For a new installation run `python -m src.manage init Owner` once. Save the displayed personal key in a password manager and note the workspace UUID. The root `.env` holds the database key. The private `.accounts.json` contains only token digests, roles, names and workspace IDs. Securely back up both files separately from the ledger. Losing the encryption key loses the data. Do not commit or copy either into a frontend build.

Use a distinct name per person. Substitute the UUID shown at setup. Run account commands one at a time as the server operator.

```sh
python -m src.manage add WORKSPACE_UUID Nia reviewer
python -m src.manage add WORKSPACE_UUID Sam viewer
python -m src.manage revoke WORKSPACE_UUID Sam
```

Administrators can configure the buyer, delete receipts and perform all reviewer actions. Reviewers can read, upload, edit, follow up, import and export. Viewers have read-only access without exports. Personal keys are random bearer credentials. Revoke a compromised credential and issue a new one. Provision a second administrator before rotating the first. File registry changes apply on the next request. For environment-based registries update the deployment secret and recreate the API. Revocation does not erase local copies or recover queued uploads.

## Persistent API and daily backups

On a fresh host with Docker Compose and the two local setup files, run

```sh
FISCALGUARD_ACCOUNTS="$(cat .accounts.json)" docker compose up -d --build
docker compose logs backups
```

The API listens on loopback port 8100. Serve the Vite build behind HTTPS. Proxy `/api` to the service or set `VITE_API_URL` before building. Configure `FISCALGUARD_ORIGINS` with exact comma-separated trusted UI origins. Use a trusted reverse proxy with request limits, client IP forwarding and rate limits across workers. Disable request body, query, credential and receipt logging in proxies and monitoring. API limits per client IP and process are 20 login attempts and 240 other API requests per minute. Files are limited to 12 MiB, total requests to 13 MiB including multipart overhead. Send known-length bodies.

Compose uses separate named ledger and snapshot volumes. Keep the project name and volumes across redeploys. Never run `down -v` on a live installation. Mount an encrypted persistent volume at `/app/storage` on hosted services and protect temporary storage, swap and exports. An ephemeral free filesystem is unsuitable. The worker waits for a ledger and makes a verified encrypted snapshot daily. Set `FISCALGUARD_BACKUP_DAYS` to the approved positive number of days to expire worker snapshots after a successful backup. Without it snapshots do not expire automatically. Monitor failures and backup age. Replicate snapshots to a separately controlled off-host destination. Local volumes cannot protect against loss of the host.

For a manual backup use `python -m src.manage backup /secure/backups` with the correct `FISCALGUARD_DB` path. To restore, stop writes, keep the current files, and run `python -m src.manage restore /secure/backups/SNAPSHOT.enc /secure/restored.db` with the original encryption key. The destination must be new. Test the restored copy, point the API and worker at it, restart and verify the workspace. Repeat restore drills regularly. If using a managed TLS proxy for builds, pass the trusted certificate bundle via Docker BuildKit secret `ca`.

## Migrating an older ledger

Preserve the old workspace UUID and stop all writers. Initialise secrets in a fresh checkout without the old ledger or .env present. Run `python -m src.manage encrypt /secure/old.db /secure/new.db` and add the intended administrator to the **old** workspace UUID. Set `FISCALGUARD_DB` to the encrypted destination. Test counts, images, history and schedules before retiring plaintext originals under your approved policy. Existing shared secrets are not accepted. Do not start a fresh, empty workspace over an existing deployment.

## Deletion and retention

The administrator can permanently delete an individual receipt and its history in receipt details after confirmation. Imported schedules have their own lifecycle. Preview expiry with `python -m src.manage expire WORKSPACE_UUID DAYS` and repeat with `--apply` only after checking the counts and any legal hold. Receipts use creation time, schedules use the end of the schedule month. The command also removes related original files, history, audit rows and expired schedule templates. Run it on your approved schedule. Protect backup retention separately and reapply approved deletions after restoration. No tax retention period is assumed.

## Sign-in returns HTTP 503

Check the Python API logs for “Sign-in unavailable”. This check runs before personal key verification. On the API host, correct each flagged setting and restart all API workers.

- For an invalid or missing account registry, set `FISCALGUARD_ACCOUNTS` to the full JSON array from the original private `.accounts.json`. Alternatively unset that variable completely and set `FISCALGUARD_ACCOUNT_FILE` to the path of a readable mounted registry. An empty environment value takes priority over the file. The Docker image excludes local secrets.
- For `FISCALGUARD_DB_KEY`, restore the original 64 hexadecimal characters from the backend .env or secret backup. Paste only the value. A replacement key cannot unlock an existing ledger.

Keep both settings out of Vercel frontend variables and source control. For a new empty deployment use the initialisation procedure above. After restarting, confirm sign-in and verify a known record in the expected workspace. A successful sign-in alone cannot distinguish a fresh ledger from the intended one.
