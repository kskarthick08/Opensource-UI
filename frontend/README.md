# NTT DATA AI frontend

React and TypeScript UI preview for the NTT DATA login, welcome screen, and chat workspace.

## Run locally

From the repository root:

```cmd
npm --prefix frontend install
npm --prefix frontend run dev -- --port 3000 --strictPort
```

Open http://localhost:3000/ and select **Open preview workspace**. The login form is a simulation and does not authenticate; do not enter real credentials.

## Preview the production build

From the repository root:

```cmd
npm --prefix frontend run build
npm --prefix frontend run preview -- --port 3000 --strictPort
```

Open http://localhost:3000/. Stop any development server using port 3000 before starting the preview. Rebuild after changing the source.

## UI structure

The active React application starts at `index.html`, which loads `src/main.tsx` and renders `src/App.tsx`. `App.tsx` coordinates shared workspace state, keyboard shortcuts, and transitions between the login and chat views.

- `src/components/PreviewLogin.tsx` — login preview, styled by `src/pages/login/login.css`.
- `src/components/WorkspaceSidebar.tsx` — navigation and expanded/collapsed sidebar.
- `src/components/ChatHistory.tsx` — conversation list and thread controls.
- `src/components/ProfileMenu.tsx` — profile, settings, and theme menu.
- `src/components/WorkspaceHeader.tsx` — model selector and preview indicator.
- `src/components/WelcomeContent.tsx` — welcome banner, empty state, and suggestion tiles.
- `src/components/ChatComposer.tsx` — message input and upload controls.
- `src/components/Conversation.tsx` and `ChatMessage.tsx` — conversation and message rendering.
- `src/components/WorkspaceDialogs.tsx` — rename, search, settings, and informational dialogs.
- `src/components/IconButton.tsx` — shared icon button.
- `src/hooks/useMockChats.ts` and `src/mocks/mockChats.ts` — session-only chat state and fictional sample data.

Workspace components share `src/app.css`. Legacy vanilla TypeScript files under `src/pages/` and `src/features/` are retained for reference and are not the active React entry point.

## Preview behavior

This React UI uses fictional, in-memory conversations and simulated responses in both development and production builds. The profile, model selector, feedback, microphone, and attachment controls are mock interactions. No file or audio is sent to a server, and model selection does not connect to Gemini or another provider. Conversations and the default model reset on reload. The theme preference is stored locally when browser storage is available.

After entering the workspace, the welcome banner fades into the chat after three seconds; select the banner to continue sooner. Use **New chat** for a fresh conversation and **Ctrl+K** or **Cmd+K** to search titles and messages. The sidebar collapses to a compact rail. Open the profile menu, then **Settings**, for theme choices, keyboard shortcuts, workspace settings, Profile, Activity, and Help. Log out is available directly in the profile menu. Account and password changes are unavailable in this mock preview.

The Scheduled, Videos, and Images entries are navigation previews only. They do not schedule tasks or generate media. The sidebar is inspired by the publicly accessible Gemini interface; signed-in Gemini features were not inspected.

Sample conversations are defined in `src/mocks/mockChats.ts`. The preview state and simulated streaming are implemented in `src/hooks/useMockChats.ts`. Connecting a real backend requires implementing and integrating an API-backed state layer and real authentication; the previous vanilla TypeScript files are retained for reference but are not the active React entry point.

This is a UI preview, not a production-ready authentication or AI application.
