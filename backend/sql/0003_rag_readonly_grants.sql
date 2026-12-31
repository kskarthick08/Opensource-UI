-- 0003_rag_readonly_grants: least-privilege access for the rag MCP server (role created by infra/postgres/init/01-roles.sh).
-- The role may only SELECT the tables the hybrid search query touches. The tool token's `cols` claim decides
-- which collections a query may read; this grant is the second layer (no writes, no access to users/messages).
DO $$
BEGIN
  IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'moa_rag_ro') THEN
    GRANT USAGE ON SCHEMA public TO moa_rag_ro;
    GRANT SELECT ON document_chunks, documents, collections TO moa_rag_ro;
  ELSE
    RAISE NOTICE 'role moa_rag_ro not found; skipping rag grants (create the role, then re-run grants manually)';
  END IF;
END
$$;
