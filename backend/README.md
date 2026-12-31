# Authentication backend — development draft

**Do not deploy this implementation to production.** The authentication and provider integrations require further security and end-to-end review. Review the database migrations and back up data before starting against an existing database.

## Local development

Requirements: Docker Desktop with Compose v2 and Node.js. Bash startup also requires `curl`.

### Full Docker stack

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

The scripts build the images, wait for service health and check the gateway before reporting readiness. Stop preserves containers and the PostgreSQL volume. The gateway is `http://localhost:8080`; the email inbox is `http://localhost:8025`. The inbox contains sensitive reset links and must remain private.

### Windows host development

The host workflow runs PostgreSQL and Mailpit in a **separate** Compose project and volume, with the backend and Vite on the host. It requires Docker Compose v2, Node.js, installed frontend dependencies (`npm ci --prefix frontend`), and an organization-approved Python environment (`uv sync --project backend --locked`). It does not install dependencies automatically.

```powershell
.\app_run_scripts\start-local.ps1
# Close both host server windows and their processes first:
.\app_run_scripts\stop-local.ps1
```

The host frontend is `http://localhost:8080`, backend is on `127.0.0.1:8000`, and Mailpit is `http://localhost:18025`. PostgreSQL and SMTP are exposed only on localhost ports `15432` and `11025`. The launcher refuses occupied ports rather than terminating processes. If startup fails after opening a server window, close the window and run the stop script. Use `-KeepInfrastructure` to leave the host PostgreSQL and Mailpit containers running.

The host and full Docker modes have **different databases**; data and accounts are not shared. They use the same `.env` credentials. Host mode requires unquoted alphanumeric or underscore PostgreSQL values in that file. Do not run both modes on the same application port.

Both configurations explicitly skip MFA, use HTTP, and are for local development only. They are **not production deployment configurations**.

Starting the backend applies migrations `001` through `004` and may create development accounts. Migrations run transactionally under an advisory lock and are recorded with checksums; changing an applied migration causes startup to fail. For legacy databases without a migration ledger, the first two idempotent scripts run again before being recorded. This does not verify that an existing schema matches the expected schema: back up the database and review schema compatibility before upgrading. There is no automatic rollback.

## Authentication design

The draft uses Argon2 password hashing, short-lived signed access JWTs held in frontend memory, rotating HttpOnly refresh cookies and database session checks. Production-mode code requires an email-verification step and authenticator-app TOTP; password reset requires an email link plus TOTP, while password change requires the current password plus TOTP. Password changes revoke sessions. These controls have **not** been validated end to end.

Production additionally needs a separately configured HTTPS gateway, secure cookies, strong independent JWT and MFA encryption keys, a protected PostgreSQL service, and SMTP with STARTTLS. `ENVIRONMENT=production` rejects development MFA bypass and development-account bootstrapping. The supplied Compose stack hardcodes development mode; do not expose it publicly or reuse its credentials.

## LLM providers

Each authenticated user can configure OpenAI, Claude (Anthropic), or Gemini in **Settings → LLM providers**, including their API key and model IDs. The API never returns saved keys. Keys are encrypted at rest with a key derived from `MFA_ENCRYPTION_KEY`, and are bound to the user and provider. Keep that master key backed up separately and restrict access to it: changing or losing it makes saved provider keys unreadable, and compromise of it and the database exposes those keys. Key rotation is not implemented.

Generation sends recent completed turns to the selected provider over HTTPS. Model access, provider charges and data handling depend on the provider account. The persistent-turn API stores messages in PostgreSQL; it and the connected UI have not yet been verified together against a live provider.

### Vertex AI for the development user

The optional Vertex adapter uses Google Application Default Credentials (ADC), project `nttdataips`, location `global`, and the requested model ID `gemini-3.5-flash`. Availability of this model ID and access for your Google account have not been verified. The option is enabled only in development, only for the configured `DEV_USER_EMAIL` account with role `user`, and only when `VERTEX_DEV_ENABLED=true` and development user bootstrapping is enabled. It does not use or replace other users' Gemini API keys.

For Docker on Windows, first establish ADC through your organization's approved Google Cloud login process. The usual interactive command is `gcloud auth application-default login`; this can change your existing ADC file. Ensure the chosen identity is authorized to use Vertex AI in the project and that any required billing and API settings are configured. Do not share or commit the ADC file. Then, in PowerShell, explicitly opt in:

```powershell
$env:GOOGLE_ADC_FILE = Join-Path $env:APPDATA 'gcloud\application_default_credentials.json'
docker compose --env-file .env -f docker-compose.yml -f docker-compose.vertex-dev.yml up --build -d --wait
```

The override mounts the ADC file read-only into the backend; the backend container must be able to read it. Use an account with minimal permissions, and keep this development stack private: the backend process can use the mounted identity and requests may incur charges. Recreate the backend without the override to remove the mount and disable Vertex. No interactive Google login occurs inside the application.

For an approved host Python environment, provide ADC to the backend process and set `VERTEX_DEV_ENABLED=true`, `ENVIRONMENT=development`, and `BOOTSTRAP_DEV_USERS=true` alongside the normal application configuration. The provided `start-local.ps1` does not enable Vertex or configure ADC automatically.

## Known limitations before deployment

- Obtain independent security review and exercise registration, enrollment, login, token refresh, logout, password changes, resets, session revocation, replay and concurrent requests.
- Define MFA recovery, backup codes, account lifecycle, verified ownership during enrollment, audit logging, rate-limit cleanup, and key rotation. The audit table is not yet populated. Refresh-token reuse detection is not implemented.
- The backend's IP rate limit sees the reverse proxy as its peer in the supplied stack; this is a shared limit, not reliable per-client identification. Design a trusted-proxy boundary for the production topology.
- Verification and reset mail delivery is synchronous and has no durable queue or retry mechanism. A verification resend endpoint exists.
- The thread and synchronous turn APIs persist messages and run lifecycle events. The development-only Vertex streaming endpoint persists token events, and the chat UI consumes them via authenticated SSE. Partial output remains in run events after cancellation. Cancellation of a synchronous provider request prevents a late response from being saved but does not interrupt that request or guarantee that charges stop. Persisted turns use a bounded single-model-node LangGraph; tools, ReAct routing and graph checkpointing are not implemented. Browser-to-real-backend and live-provider verification remain outstanding. An abandoned run is marked failed on a subsequent run operation after five minutes and is not automatically retried. Threads and their records persist until the owner deletes the thread or the owning account is deleted; no automatic retention policy is configured.
- The development-only Vertex streaming endpoint starts an in-process task and persists token events for SSE replay. Authorization, completion, retry and cancellation were tested with a mocked provider and disposable PostgreSQL; live Vertex streaming and cancellation remain unverified. Other providers use synchronous generation. The process-local supervisor is not a durable queue: interrupted work is not automatically restarted, and an abandoned run is eventually expired.
- An authenticated, development-user-only synchronous ReAct endpoint supports one allowlisted read-only UTC-time tool. The Agent panel uses this endpoint when the development Vertex model and ReAct mode are selected. Authorization, persistence and a tool-call round trip passed tests with mocked models, and the UI was smoke-tested against a mock server. Browser-to-real-backend and live Vertex tool-call interoperability have not been verified. There is no approval or checkpoint support. Side-effecting tools must remain disabled until durable authorization and human approval are implemented.
- An internal PostgreSQL checkpoint graph prototype was tested against disposable PostgreSQL. It is not initialized on application startup or connected to chat. Its namespaced identifiers are not authorization; before integration, implement owner-checked access and deletion of checkpoints when threads or accounts are deleted. The checkpointer's setup includes concurrent index creation and must be run as a separate, reviewed migration, not in the transactional application migration runner.
- Windows Device Guard blocked the local Python executable, so host-mode startup remains unverified. The provider settings and HTTP authorization tests passed against isolated PostgreSQL in Docker; use an approved runtime to validate host mode.
