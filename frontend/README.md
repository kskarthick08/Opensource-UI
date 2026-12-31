# Frontend

Vite and TypeScript frontend for the login, welcome, sidebar and chat workspace.

## Run locally

From the repository root:

```sh
npm --prefix frontend install
npm --prefix frontend run dev
```

Open the URL printed by Vite.

## Authentication

The workspace requires a successful login or restored session. The new authentication backend and local Docker setup are documented in `../backend/README.md`. They are development drafts and have not been validated end to end.

## API configuration

- `src/config/api.ts` contains the same-origin API base path, endpoint paths, dynamic path builders and default development backend origin.
- `src/config/constants.ts` contains shared functional limits and UI timing.
- `src/services/api.ts` sends requests using the configured paths and passes the required parameters to the backend.
- `vite.config.ts` proxies development requests under `/api` to the backend. The default target is `http://localhost:8000`; override it with `DEV_API_PROXY_TARGET` in `frontend/.env.local`. It must be an HTTP(S) origin without a path or credentials.
- For production, configure the web server to route `/api` to the backend using the same origin.

Sign-in and account recovery require the backend. Use **Settings → LLM providers** to save a provider API key and one or more model IDs for your account, then select a configured model in the workspace. Keys are not returned to the browser after saving. Requests send the current conversation to the selected provider; provider charges may apply. No backend credentials or API keys should be placed in frontend configuration.

## Models and conversations

OpenAI, Claude (Anthropic), and Gemini are supported with user-supplied API keys and model IDs. An optional Vertex AI model is available to the configured development user. Model availability depends on your provider account.

The chat interface uses authenticated, user-owned threads stored in PostgreSQL. Threads can be reopened, renamed and deleted; the sidebar currently lists only the 100 most recent threads and the interface displays up to 2,000 messages per thread. The development-user Vertex option can stream saved token events with a Stop control when ReAct mode is off; other providers remain synchronous. Partial output remains in run events after cancellation. Model context is limited to recent completed turns. Response times depend on the provider.

The Agent panel enables a development-only, synchronous ReAct preview by default for the configured Vertex development model. It has one read-only UTC-time tool; live Vertex tool calling has not been verified. Human approvals, durable graph checkpoints, attachments and long-term memory are not implemented.

Voice input uses the browser's speech-recognition API where available. The browser or its speech service may process microphone audio; consent is requested before recognition starts. Stop recording and review the transcript before sending it. Support, languages and privacy depend on the browser; real microphone operation has not yet been verified.

## Structure

- `src/pages/login/` — login markup, TypeScript and styles.
- `src/pages/landing/` — welcome and chat workspace.
- `src/features/sidebar/` — sidebar markup, styles, navigation, theme and shortcuts.
- `src/assets/` — reference visual assets.
- `src/main.ts` — application entry point and page navigation.

Run a TypeScript check and production build with:

```sh
npm --prefix frontend run build
node --test frontend/tests/format.test.mjs frontend/tests/speech.test.mjs frontend/tests/run-events.test.mjs
```

The frontend tests use Node 24's built-in TypeScript support. `node frontend/tests/mock-chat-server.mjs` serves the built UI with a local in-memory mock for manual smoke testing; it is not a real backend. Vertex streaming and cancellation were smoke-tested against the mock; browser-to-real-backend behavior and live Vertex streaming remain unverified.
