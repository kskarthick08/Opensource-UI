-- Migration 0009: Banking simulator cleanup.
-- simulation_runs was removed from migration 0008 before it was ever applied,
-- so this migration is a no-op. It is kept in the sequence to preserve
-- the migration version numbering.
-- Applied by: python -m app.db.migrate

-- No-op: DROP TABLE IF EXISTS is safe even if the table doesn't exist.
DROP TABLE IF EXISTS simulation_runs;
