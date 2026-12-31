# Frontend

Vite and TypeScript frontend for the login, welcome, sidebar and chat workspace.

## Run locally

From the repository root:

```sh
npm --prefix frontend install
npm --prefix frontend run dev
```

Open the URL printed by Vite.

## Local mock preview

Mock mode is enabled by default in development and disabled by default in production builds. On the login screen select **Open preview workspace**; no backend or credentials are required. Do not enter real credentials in preview mode. The profile, conversations, documents, memories, responses, and model choices are fictional. Changes are kept in memory and reset when the page reloads. Account management is not available, document indexing and automatic memory extraction are simulated, and image contents are not analyzed.

Try `?mockScenario=empty` for empty chat history or `?mockScenario=error` for simulated model and history errors. Requests and streamed responses have short simulated delays.

Sample records are in `src/mocks/mockData.ts`; the in-memory adapter and `USE_MOCK_DATA` flag are in `src/mocks/mockService.ts`. `src/services/api.ts` routes requests to the mock adapter or the existing backend interface.

To use the real backend instead, create `frontend/.env.local` with:

```dotenv
VITE_USE_MOCK_DATA=false
```

Restart Vite after changing the file. For a production build, set the variable at build time and rebuild. Never deploy a real application with mock mode enabled: preview sign-in is not authentication.

## Authentication

With mock mode disabled, the workspace requires a successful login or restored session. The new authentication backend and local Docker setup are documented in `../backend/README.md`. They are development drafts and have not been validated end to end.

## API configuration

- `src/config/api.ts` contains the same-origin API base path, endpoint paths, dynamic path builders and default development backend origin.
- `src/config/constants.ts` contains shared functional limits and UI timing.
- `src/services/api.ts` sends requests using the configured paths and passes the required parameters to the backend.
- `vite.config.ts` proxies development requests under `/api` to the backend. The default target is `http://localhost:8000`; override it with `DEV_API_PROXY_TARGET` in `frontend/.env.local`. It must be an HTTP(S) origin without a path or credentials.
- For production, configure the web server to route `/api` to the backend using the same origin.

With mock mode disabled, sign-in and account recovery require the authentication backend. The new backend does not implement the chat, model, document, or memory APIs; those features remain unavailable without a compatible service. No backend credentials or API keys should be placed in frontend configuration.

## Models and attachments

The model selector uses the server's configured model. When the server returns multiple allowed OpenAI models, users can select one for subsequent turns. Gemini and Vertex models remain server-configured.

The composer offers image selection only when the authenticated backend model supports streaming image input. The document option opens the existing document-indexing form; it can populate the form from a `.txt` file, and sends the text only after **Index document** is selected. PDF, DOCX, and arbitrary file attachments are not currently supported.

## Structure

- `src/pages/login/` — login markup, TypeScript and styles.
- `src/pages/landing/` — welcome and chat workspace.
- `src/features/sidebar/` — sidebar markup, styles, navigation, theme and shortcuts.
- `src/features/chat-tools/` — document and memory controls.
- `src/assets/` — reference visual assets.
- `src/main.ts` — application entry point and page navigation.

To preview a production build with mock data on Windows Command Prompt:

```cmd
set VITE_USE_MOCK_DATA=true
npm --prefix frontend run build
npm --prefix frontend run preview
```

Open the URL printed by Vite. The preview server serves the built assets; rebuild after making changes. Clear the environment variable (`set VITE_USE_MOCK_DATA=`) and rebuild before deploying a real application.
