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

Sign-in and account recovery require the authentication backend. The new backend does not implement the chat, model, document, or memory APIs; those features remain unavailable without a compatible service. No backend credentials or API keys should be placed in frontend configuration.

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

Run a TypeScript check and production build with:

```sh
npm --prefix frontend run build
```
