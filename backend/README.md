# Authentication backend — development draft

**Do not deploy this implementation to production.** Authentication, migrations, and container startup have not been verified end to end. Review the security design and database migration before running against any valuable data.

## Local development

Requirements: Docker Desktop with Compose, Node.js and Bash or PowerShell.

From the repository root:

```powershell
.\app_run_scripts\start.ps1
.\app_run_scripts\stop.ps1
```

Or:

```bash
bash app_run_scripts/start.sh
bash app_run_scripts/stop.sh
```

The start script creates a root `.env` on first run with random local passwords and keys; it does not overwrite an existing file. Read `DEV_USER_EMAIL`, `DEV_USER_PASSWORD`, `DEV_ADMIN_EMAIL`, and `DEV_ADMIN_PASSWORD` from that file. Keep it private and never commit it. The database volume persists after stopping. Existing account passwords are not changed if `.env` is edited later. Keep `.env` and the database volume together; deleting or changing keys or database credentials can make existing data inaccessible.

The local gateway is `http://localhost:8080`. The local email inbox is `http://localhost:8025`; it contains sensitive reset links and must remain private. Local Compose explicitly skips MFA and is restricted to localhost. These scripts and the local Nginx configuration are **not production deployment configurations**.

Starting the backend automatically runs the draft `migrations/001_initial.sql` and may create development accounts. Review the schema and back up data before starting it against an existing database. There is no migration version tracking or automatic rollback.

## Authentication design

The draft uses Argon2 password hashing, short-lived signed access JWTs held in frontend memory, rotating HttpOnly refresh cookies and database session checks. Production-mode code requires an email-verification step and authenticator-app TOTP; password reset requires an email link plus TOTP, while password change requires the current password plus TOTP. Password changes revoke sessions. These controls have **not** been validated end to end.

Production additionally needs a separately configured HTTPS gateway, secure cookies, strong independent JWT and MFA encryption keys, a protected PostgreSQL service, and SMTP with STARTTLS. `ENVIRONMENT=production` rejects development MFA bypass and development-account bootstrapping. The supplied Compose stack hardcodes development mode; do not expose it publicly or reuse its credentials.

## Known limitations before deployment

- Obtain independent security review and exercise registration, enrollment, login, token refresh, logout, password changes, resets, session revocation, replay and concurrent requests.
- Define MFA recovery, backup codes, account lifecycle, verified ownership during enrollment, audit logging, rate-limit cleanup, and key rotation. The audit table is not yet populated. Refresh-token reuse detection is not implemented.
- The backend's IP rate limit sees the reverse proxy as its peer in the supplied stack; this is a shared limit, not reliable per-client identification. Design a trusted-proxy boundary for the production topology.
- Verification and reset mail delivery is synchronous and has no durable queue or retry mechanism. A verification resend endpoint exists.
- The existing frontend expects chat, model, document and memory APIs. This authentication backend does not implement them; login does not provide chat history or model responses.
- Python runtime import and PostgreSQL integration have not been checked on this machine: Device Guard blocked the local Python executable. Follow your organization's approved process for an authorized Python runtime and validation environment.
