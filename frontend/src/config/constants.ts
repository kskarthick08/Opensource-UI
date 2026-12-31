export const UI = {
  welcomeDurationMs: 3000,
  welcomeExitMs: 300,
  sidebarFlyoutCloseMs: 300,
  composerTransitionMs: 450,
  maxMessageLength: 8000,
  maxImagePromptLength: 7950,
  maxImageBytes: 3 * 1024 * 1024,
  maxDocumentTitleLength: 120,
  maxChatTitleLength: 120,
  maxComposerHeight: 160,
  maxDocumentTextLength: 12000,
  maxDocumentFileBytes: 48000,
  maxMemoryValueLength: 300,
  acceptedImageTypes: ['image/jpeg', 'image/png', 'image/webp'],
  sidebarBreakpoint: 650,
  themeStorageKey: 'moa-theme',
} as const

export const TEXT = {
  loading: 'Loading your workspace…',
  modelLoading: 'Loading server model configuration…',
  modelUnavailable: 'Server model configuration could not be loaded.',
  historyError: 'Unable to load chat history. Check the server and database migration.',
  noModel: 'No chat model is configured on the server.',
  chatError: 'Unable to confirm this chat update. Reload the chat before retrying; the request may have completed.',
} as const
