-- 0005_enable_sandbox: roadmap phase 5 ships the sandbox MCP server, so its built-in registry row is switched on.
-- It is still only offered to a run with the Code pill on (see app.mcp.registry.mode_allows), and the server itself
-- requires the `sandbox:run` scope in the tool token.
UPDATE mcp_servers SET is_enabled = true, updated_at = now() WHERE scope = 'builtin' AND name = 'sandbox';
