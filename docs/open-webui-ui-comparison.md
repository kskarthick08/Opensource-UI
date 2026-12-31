# Open WebUI: UI functionality and layout comparison

## Scope

Reviewed Open WebUI on 31 December 2026 at commit [`8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4`](https://github.com/open-webui/open-webui/commit/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4), and compared its public README and frontend source structure with this repository's current frontend. The Open WebUI application was **not** run or tested; component names indicate available UI areas, not that every feature is enabled or visible for every user. Availability depends on configuration, provider capabilities, permissions and version.

This is a design and capability assessment, not an implementation plan or a claim of backend compatibility. The current frontend's authenticated features have not been verified end to end against a running backend.

## Open WebUI: product and UI overview

Open WebUI describes itself as a self-hosted, extensible AI platform supporting local Ollama models, OpenAI-compatible APIs and agents through ACP ([README](https://github.com/open-webui/open-webui/blob/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/README.md)). Its frontend separates the main chat experience into [sidebar](https://github.com/open-webui/open-webui/tree/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/layout), [chat](https://github.com/open-webui/open-webui/tree/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/chat) and [workspace](https://github.com/open-webui/open-webui/tree/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/workspace) components.

Important patterns visible in the source include:

- **Persistent navigation:** sidebar components for chats, folders, pinned items, search and user menu; separate search and chat modals.
- **Focused chat surface:** distinct navbar, model selector, message list, composer, status, settings and sharing components.
- **Composer controls:** the source includes a model selector, optional multiple-model selection, send/stop, voice input and conditional voice mode. Attachment, webpage and file-related components are organized under the composer.
- **Richer responses:** separate Markdown, code block, citation, error and multiple-response components. Their presence does not establish a specific provider's support.
- **Workspace and settings:** source areas for models, knowledge, prompts, tools and skills, plus settings for interface, account, audio, data controls and shortcuts.
- **Additional areas:** upstream routes include library, channels, notes, tasks, teams, automations, artifacts, playground and administration. These are broader product areas, not prerequisites for a useful chat UI.

## Feature comparison

**Status key:** **Present** = UI and wiring exist in this frontend; **Partial** = narrower or conditional implementation; **Not found** = no corresponding UI found in the inspected local files. These statuses do not imply backend verification.

| Area | Open WebUI finding | Current project | Suggested direction |
| --- | --- | --- | --- |
| Navigation | Sidebar, search, folders and pinned-item components ([source](https://github.com/open-webui/open-webui/tree/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/layout/Sidebar)) | **Partial:** collapsible sidebar, new chat and history; search is marked unavailable; no folders or pins found | Keep new chat and history prominent. Add search before introducing folders or pins. |
| Chat management | Chat item/menu and share/tag components ([sidebar](https://github.com/open-webui/open-webui/tree/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/layout/Sidebar), [chat](https://github.com/open-webui/open-webui/tree/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/chat)) | **Partial:** load and rename conversations; no local share, delete, tags or archive control found | Add a per-chat action menu only for operations supported by the backend; confirm destructive actions. |
| Model selection | Model selector and optional multiple-model selection in the composer ([selector](https://github.com/open-webui/open-webui/blob/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/chat/ModelSelector.svelte), [input](https://github.com/open-webui/open-webui/blob/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/chat/MessageInput.svelte)) | **Partial:** one selected model; OpenAI selection limited to server allowlist; Gemini/Vertex remain server-configured | Place a compact, labelled model selector consistently near the composer or chat header. Show provider, availability and why switching is disabled. |
| Multi-model comparison | Multiple-model selection and multiple-response components exist ([input](https://github.com/open-webui/open-webui/blob/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/chat/MessageInput.svelte), [messages](https://github.com/open-webui/open-webui/tree/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/chat/Messages)) | **Not found:** no simultaneous model comparison UI | Future: allow explicit comparison with labelled responses and per-model errors, only after backend supports independent calls and persistence. |
| Attachments | File and webpage-related composer components ([source](https://github.com/open-webui/open-webui/tree/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/chat/MessageInput)) | **Partial:** one JPEG/PNG/WebP image on supported streaming models; `.txt` is separately indexed, not attached to a turn | Keep an attachment menu and visible removable file chip. Clearly distinguish “Attach image to this turn” from “Index a document”; show format, size, privacy and capability limits. |
| Knowledge and documents | Dedicated knowledge workspace component ([source](https://github.com/open-webui/open-webui/tree/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/workspace/Knowledge)) | **Partial:** text document index/list/delete panel, conditional on backend | Move document management out of the composer into a workspace drawer or page; retain clear indexing and deletion states. PDF/DOCX require backend support. |
| Conversation display | Message, Markdown, code, citations, structured output and error components ([source](https://github.com/open-webui/open-webui/tree/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/chat/Messages)) | **Partial:** plain-text user/model messages, copy and prompt edit | Add safely rendered Markdown and code blocks first; add citations only when the backend returns source metadata. Preserve readable plain-text fallback. |
| Generation state | Send/stop and response-related state components ([input](https://github.com/open-webui/open-webui/blob/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/chat/MessageInput.svelte)) | **Partial:** loading indicator, streamed tokens and stop when streaming; uncertain-result reload | Make the pending, stopped, failed and saved states explicit. Do not imply cancellation guarantees that a turn was not saved. |
| Voice | Voice recording and conditional call/voice controls ([source](https://github.com/open-webui/open-webui/blob/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/chat/MessageInput.svelte)) | **Not found** | Later: add dictation or read-aloud only with configured services, consent, permission handling and a non-voice alternative. |
| Memory | Personalization settings area ([source](https://github.com/open-webui/open-webui/tree/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/chat/Settings/Personalization)) | **Partial:** opt-in memory controls, entries and optional extraction; backend-dependent | Relocate to Settings; retain explicit consent, view/delete controls and provider disclosure. |
| Account, settings and shortcuts | Account, interface, data, audio and shortcuts settings components ([source](https://github.com/open-webui/open-webui/tree/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/chat/Settings)) | **Partial:** login/register/recovery UI, profile dialog, theme and shortcuts | Organize settings into compact sections; keep inaccessible features hidden or explain availability rather than presenting dead controls. |
| Workspace extensions | Models, knowledge, prompts, tools and skills components; broader routes include administration and tasks ([workspace](https://github.com/open-webui/open-webui/tree/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/workspace), [routes](https://github.com/open-webui/open-webui/tree/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/routes/%28app%29)) | **Partial:** documents and memory only; no general workspace or admin UI found | Consider a dedicated Workspace entry later, gated by backend capabilities and authorization. Avoid importing every upstream section. |
| Responsive layout | Navbar source contains mobile-specific chat controls; individual components contain responsive classes ([source](https://github.com/open-webui/open-webui/blob/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/chat/Navbar.svelte)) | **Partial:** responsive CSS and collapsible sidebar; 900×600 preview inspected, other sizes unverified | Use a desktop sidebar, mobile overlay and scrollable content regions. Verify narrow, short, zoomed and keyboard-only layouts. |

## Current UI layout and code structure

```text
Login / registration / recovery
└── Workspace
    ├── Sidebar: new chat, history, rename, profile, theme, shortcuts
    └── Main area
        ├── Welcome screen
        └── Chat
            ├── Model selector and status
            ├── Conversation and message actions
            └── Composer: image menu, text, send/stop, error/reload
                └── Documents and memory panels
```

Implementation entry points:

- `frontend/src/pages/login/`: authentication form, validation, styling and password visibility.
- `frontend/src/pages/landing/`: welcome screen, chat layout, model picker, conversation and composer.
- `frontend/src/features/sidebar/`: navigation, history, theme and account menus.
- `frontend/src/features/chat-tools/`: document indexing and memory settings.
- `frontend/src/services/api.ts` and `frontend/src/config/api.ts`: API contracts and endpoint paths.

Unlike Open WebUI's larger Svelte component tree, this project uses a smaller Vite/TypeScript frontend. Reuse the **interaction patterns**, not its component implementation, unless licensing and integration are explicitly reviewed.

## Proposed layout

### Desktop

```text
┌───────────────────┬─────────────────────────────────────────────────┐
│ Logo / collapse   │ Chat title                     Model ▾   ⋯      │
│ + New chat        ├─────────────────────────────────────────────────┤
│ Search chats      │                                                 │
│                   │ Conversation, code and citations (scrollable)   │
│ Recent chats      │                                                 │
│ • Conversation 1  │                                                 │
│ • Conversation 2  │                                                 │
│                   ├─────────────────────────────────────────────────┤
│ Workspace         │ Attachment chips / upload status                │
│                   │ ＋  Ask a question…                   Send/Stop │
│ Profile / settings│ Model and privacy / capability status           │
└───────────────────┴─────────────────────────────────────────────────┘
```

- Keep chat readable with a bounded central column; let the sidebar and conversation scroll independently.
- Give the active chat and selected model persistent, accessible labels.
- Keep the composer visible while messages scroll. Use an attachment menu for supported sources, and display selected files, progress, removal, errors and size limits.
- Move document indexing and memory from expandable content below the composer to a dedicated drawer or Settings/Workspace page. This prevents them from consuming the chat viewport.
- Keep theme choices compact, with a single settings entry and a focusable, viewport-aware submenu.

### Mobile and short screens

```text
┌──────────────────────────┐
│ ☰  Chat title   Model ▾  │
├──────────────────────────┤
│ Conversation             │
│ (scrollable)             │
│                          │
├──────────────────────────┤
│ Attachment chips         │
│ ＋  Message…        Send │
└──────────────────────────┘
```

- Open the sidebar as a dismissible overlay with backdrop, Escape handling and restored focus; don't let it permanently consume the content width.
- Use the available viewport height, including dynamic browser UI and on-screen keyboard; keep long forms and dialogs scrollable.
- Stack menus or use a bottom sheet when flyouts do not fit. Respect safe-area insets and avoid horizontal scrolling.
- Test at 320–1440 px widths, short heights, 200% zoom, touch, keyboard and screen readers. These are test targets, not claims of current support.

## Recommended delivery order

1. **Foundations:** verify responsive breakpoints, keyboard focus order, visible focus, loading/error states, autofill and short-screen behavior. Fix clipping before adding features.
2. **Everyday chat:** improve model availability messaging, attachment chips and upload errors; add chat search and per-chat actions when their APIs exist.
3. **Content quality:** introduce sanitized Markdown and code blocks, then source citations if the backend provides reliable metadata.
4. **Workspace:** move documents and memory into dedicated, permission-aware panels. Clearly separate indexed account documents from per-turn attachments.
5. **Advanced capabilities:** design multi-model comparison, broader files, voice and workspace extensions only after backend contracts, storage, privacy, provider support and permissions are defined.

## Dependencies and guardrails

- The inspected reference backend advertises one active provider at a time. Its OpenAI mode supplies an allowlist; Gemini graph mode supports streaming image input. It does **not** establish arbitrary client-side provider switching or simultaneous multi-model responses.
- Existing chat image input is conditional and limited to one supported image per turn. Text indexing is a separate account-level workflow, not a general document attachment. Confirm deployed backend capabilities before changing UI promises.
- Model capabilities may differ by model even within a provider. The server should report supported file types, limits, streaming and other capabilities; do not infer them from model names.
- Protect user data with explicit upload destinations, retention notices, deletion controls and consent for memory. Do not expose API keys in the frontend.
- When rendering model output, treat Markdown, links, code and citations as untrusted. Sanitize rendered content, validate links and avoid executing generated code.
- Open WebUI's README states that its license includes branding requirements and earlier contributions may have different terms. Review the [license](https://github.com/open-webui/open-webui/blob/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/LICENSE) and [license history](https://github.com/open-webui/open-webui/blob/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/LICENSE_HISTORY) before copying code or assets; this report is not legal advice.

## Sources

- [Open WebUI repository and README](https://github.com/open-webui/open-webui/tree/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4)
- [Chat component tree](https://github.com/open-webui/open-webui/tree/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/chat)
- [Sidebar and layout components](https://github.com/open-webui/open-webui/tree/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/layout)
- [Workspace components](https://github.com/open-webui/open-webui/tree/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/src/lib/components/workspace)
- [Open WebUI documentation](https://docs.openwebui.com/) (live documentation may change)
- Local frontend files listed above; reference backend `backend/app/api/chat.py` in the adjacent reference project.
