-- 0004_enable_rag: roadmap phase 4 ships the rag MCP server, so its built-in registry row is switched on.
-- The server is still only offered to a run that has collections in scope (see app.mcp.registry.mode_allows).
UPDATE mcp_servers SET is_enabled = true, updated_at = now() WHERE scope = 'builtin' AND name = 'rag';
