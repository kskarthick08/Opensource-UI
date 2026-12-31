-- Migration 0008: Skills, Model Providers, System Prompts, Token Usage,
-- Activity Log, HITL Approvals, User Sessions, Agent Runs, Email Verification,
-- AML Investigation tables, LangGraph Store.
-- Banking simulator tables (simulation_runs) intentionally omitted.
-- Applied by: python -m app.db.migrate

-- ============================================================
-- 1. Skills — reusable prompt+tool recipes
-- ============================================================
CREATE TABLE IF NOT EXISTS skills (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name             text NOT NULL UNIQUE,
    description      text,
    trigger_pattern  text,                        -- regex matched against user query
    prompt_template  text,                        -- injected into planner system prompt
    tool_names       jsonb NOT NULL DEFAULT '[]'::jsonb,
    usage_count      integer NOT NULL DEFAULT 0,
    created_by       uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_skills_usage ON skills (usage_count DESC);

-- ============================================================
-- 2. Model Providers — dynamic LLM backend registry
-- ============================================================
CREATE TABLE IF NOT EXISTS model_providers (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         uuid REFERENCES users(id) ON DELETE CASCADE,
    provider        text NOT NULL,
    model_name      text NOT NULL,
    base_url        text,
    auth_mode       text NOT NULL DEFAULT 'none' CHECK (auth_mode IN ('none','bearer','api_key')),
    credential_ref  text,
    params          jsonb NOT NULL DEFAULT '{}'::jsonb,
    role            text NOT NULL DEFAULT 'default',
    is_active       boolean NOT NULL DEFAULT true,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_model_providers_user ON model_providers (user_id);
CREATE INDEX IF NOT EXISTS ix_model_providers_role ON model_providers (role) WHERE is_active;

-- ============================================================
-- 3. System Prompts — versioned prompts per role
-- ============================================================
CREATE TABLE IF NOT EXISTS system_prompts (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    role       text NOT NULL,
    version    integer NOT NULL DEFAULT 1,
    content    text NOT NULL,
    is_active  boolean NOT NULL DEFAULT true,
    created_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (role, version)
);
CREATE INDEX IF NOT EXISTS ix_system_prompts_role_active ON system_prompts (role) WHERE is_active;

-- ============================================================
-- 4. Token Usage — per-call tracking with cost estimation
-- ============================================================
CREATE TABLE IF NOT EXISTS token_usage (
    id                   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id              uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    thread_id            uuid REFERENCES threads(id) ON DELETE SET NULL,
    model_id             text NOT NULL,
    provider             text NOT NULL DEFAULT 'unknown',
    prompt_tokens        integer NOT NULL DEFAULT 0,
    completion_tokens    integer NOT NULL DEFAULT 0,
    total_tokens         integer NOT NULL DEFAULT 0,
    estimated_cost_usd   numeric(12, 8) NOT NULL DEFAULT 0,
    node_name            text,
    created_at           timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_token_usage_user_time ON token_usage (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_token_usage_model     ON token_usage (model_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_token_usage_thread    ON token_usage (thread_id) WHERE thread_id IS NOT NULL;

-- ============================================================
-- 5. User Activity Log — personal audit trail
-- ============================================================
CREATE TABLE IF NOT EXISTS user_activity_log (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id      uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    action       text NOT NULL,
    entity_type  text,
    entity_id    text,
    details      jsonb NOT NULL DEFAULT '{}'::jsonb,
    ip_address   inet,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_activity_user_time ON user_activity_log (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_activity_action    ON user_activity_log (action, created_at DESC);

-- ============================================================
-- 6. User Sessions — session management for usage tracking
-- ============================================================
CREATE TABLE IF NOT EXISTS user_sessions (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id        uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    ip_address     inet,
    user_agent     text,
    started_at     timestamptz NOT NULL DEFAULT now(),
    last_active_at timestamptz NOT NULL DEFAULT now(),
    ended_at       timestamptz,
    is_active      boolean NOT NULL DEFAULT true
);
CREATE INDEX IF NOT EXISTS ix_user_sessions_user ON user_sessions (user_id, started_at DESC);

-- ============================================================
-- 7. Agent Runs — per-turn execution records with Langfuse link
-- ============================================================
CREATE TABLE IF NOT EXISTS agent_runs (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id         uuid REFERENCES threads(id) ON DELETE CASCADE,
    user_id           uuid REFERENCES users(id) ON DELETE SET NULL,
    status            text NOT NULL DEFAULT 'running'
        CHECK (status IN ('running','completed','failed','interrupted')),
    langfuse_trace_id text,
    langfuse_project  text,
    started_at        timestamptz NOT NULL DEFAULT now(),
    finished_at       timestamptz
);
CREATE INDEX IF NOT EXISTS ix_agent_runs_thread ON agent_runs (thread_id, started_at DESC);

-- ============================================================
-- 8. HITL Approvals — interrupt/resume audit trail
-- ============================================================
CREATE TABLE IF NOT EXISTS hitl_approvals (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id         uuid REFERENCES threads(id) ON DELETE CASCADE,
    message_id        uuid REFERENCES messages(id) ON DELETE CASCADE,
    checkpoint_id     text,
    node_name         text,
    decision          text,
    request_payload   jsonb NOT NULL DEFAULT '{}'::jsonb,
    decision_payload  jsonb,
    langfuse_trace_id text,
    decided_by        uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at        timestamptz NOT NULL DEFAULT now(),
    decided_at        timestamptz
);
CREATE INDEX IF NOT EXISTS ix_hitl_approvals_thread ON hitl_approvals (thread_id, created_at DESC);

-- ============================================================
-- 9. Email Verification — extend users table
-- ============================================================
ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified      boolean     NOT NULL DEFAULT false;
ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verify_token  text;
ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verify_expires timestamptz;
ALTER TABLE users ADD COLUMN IF NOT EXISTS password_reset_token  text;
ALTER TABLE users ADD COLUMN IF NOT EXISTS password_reset_expires timestamptz;
ALTER TABLE users ADD COLUMN IF NOT EXISTS full_name           text;
ALTER TABLE users ADD COLUMN IF NOT EXISTS preferred_model     text;
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at       timestamptz;

CREATE INDEX IF NOT EXISTS ix_users_verify_token ON users (email_verify_token)
    WHERE email_verify_token IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_users_reset_token ON users (password_reset_token)
    WHERE password_reset_token IS NOT NULL;

-- ============================================================
-- 10. AML Investigation Tables
-- ============================================================

-- Fraud alerts (populated by real data feeds or external integrations)
CREATE TABLE IF NOT EXISTS fraud_alerts (
    alert_id              text PRIMARY KEY,
    scenario_code         text,
    severity              text NOT NULL DEFAULT 'MEDIUM'
        CHECK (severity IN ('LOW','MEDIUM','HIGH','CRITICAL')),
    level                 text NOT NULL DEFAULT 'L1'
        CHECK (level IN ('L1','L2','L3')),
    status                text NOT NULL DEFAULT 'OPEN'
        CHECK (status IN ('OPEN','IN_PROGRESS','DECIDED','CLOSED')),
    primary_account_id    text,
    primary_customer_id   text,
    summary               text,
    thread_id             text,
    attempts              integer NOT NULL DEFAULT 0,
    last_error            text,
    sla_deadline          timestamptz,
    created_at            timestamptz NOT NULL DEFAULT now(),
    updated_at            timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_fraud_alerts_status   ON fraud_alerts (status, severity);
CREATE INDEX IF NOT EXISTS ix_fraud_alerts_customer ON fraud_alerts (primary_customer_id);
CREATE INDEX IF NOT EXISTS ix_fraud_alerts_sla      ON fraud_alerts (sla_deadline)
    WHERE status NOT IN ('DECIDED','CLOSED');

-- Bank transactions (from real data feed)
CREATE TABLE IF NOT EXISTS bank_transactions (
    transaction_id  text PRIMARY KEY,
    tx_timestamp    timestamptz NOT NULL,
    account_id      text NOT NULL,
    direction       text NOT NULL CHECK (direction IN ('CREDIT','DEBIT')),
    amount          numeric(18,2) NOT NULL,
    channel         text,
    depositor_name  text,
    branch_code     text,
    pan_provided    boolean NOT NULL DEFAULT false,
    hold_status     text NOT NULL DEFAULT 'NONE'
        CHECK (hold_status IN ('NONE','HELD','HELD_OUT','RELEASED')),
    hold_reason     text,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_bank_txn_account ON bank_transactions (account_id, tx_timestamp DESC);
CREATE INDEX IF NOT EXISTS ix_bank_txn_hold    ON bank_transactions (hold_status)
    WHERE hold_status != 'NONE';

-- Junction: alert ↔ transactions
CREATE TABLE IF NOT EXISTS alert_transactions (
    alert_id        text NOT NULL REFERENCES fraud_alerts(alert_id)       ON DELETE CASCADE,
    transaction_id  text NOT NULL REFERENCES bank_transactions(transaction_id) ON DELETE CASCADE,
    PRIMARY KEY (alert_id, transaction_id)
);

-- AML audit log — every pipeline action
CREATE TABLE IF NOT EXISTS aml_audit_log (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    alert_id      text NOT NULL,
    event_type    text NOT NULL,
    actor         text NOT NULL DEFAULT 'system',
    workflow_step text,
    outcome       text,
    occurred_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_aml_audit_alert ON aml_audit_log (alert_id, occurred_at);

-- AML investigation drafts
CREATE TABLE IF NOT EXISTS aml_copilot_drafts (
    draft_id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    alert_id              text NOT NULL,
    observations          jsonb NOT NULL DEFAULT '[]'::jsonb,
    mitigating_factors    jsonb NOT NULL DEFAULT '[]'::jsonb,
    missing_information   jsonb NOT NULL DEFAULT '[]'::jsonb,
    recommended_next_step text,
    decision_status       text NOT NULL DEFAULT 'PENDING_REVIEW',
    created_at            timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_aml_drafts_alert ON aml_copilot_drafts (alert_id, created_at DESC);

-- AML case outcomes — final decisions
CREATE TABLE IF NOT EXISTS aml_case_outcomes (
    outcome_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    alert_id         text NOT NULL,
    session_id       text,
    draft_id         uuid REFERENCES aml_copilot_drafts(draft_id) ON DELETE SET NULL,
    investigator_id  text NOT NULL DEFAULT 'unknown',
    decision         text NOT NULL CHECK (decision IN ('APPROVE','DECLINE','HOLD')),
    decision_status  text NOT NULL,
    rationale        text,
    is_override      boolean NOT NULL DEFAULT false,
    idempotency_key  text UNIQUE,
    decided_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_aml_outcomes_alert ON aml_case_outcomes (alert_id, decided_at DESC);

-- Regulatory reports (STR/SAR auto-population)
CREATE TABLE IF NOT EXISTS regulatory_reports (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    alert_id        text NOT NULL,
    report_type     text NOT NULL DEFAULT 'STR',
    status          text NOT NULL DEFAULT 'DRAFT'
        CHECK (status IN ('DRAFT','SUBMITTED','FILED')),
    narrative       text,
    evidence_ids    jsonb NOT NULL DEFAULT '[]'::jsonb,
    due_date        date,
    created_by      text NOT NULL DEFAULT 'system',
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_regulatory_reports_alert ON regulatory_reports (alert_id);

-- Scenario labels (for detection metrics — populated by external labelling, not simulator)
CREATE TABLE IF NOT EXISTS scenario_labels (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    scenario_code       text NOT NULL,
    is_benign_lookalike boolean NOT NULL DEFAULT false,
    transaction_ids     jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_scenario_labels_code ON scenario_labels (scenario_code);

-- ============================================================
-- 11. LangGraph Store — Postgres-backed long-term memory
-- ============================================================
CREATE TABLE IF NOT EXISTS langgraph_store (
    namespace   text NOT NULL,
    key         text NOT NULL,
    value       jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (namespace, key)
);
CREATE INDEX IF NOT EXISTS ix_langgraph_store_ns ON langgraph_store (namespace);

-- ============================================================
-- 12. Threads — add NTT-compatible status column
--     (uses a nullable column to avoid conflicts with existing archived_at logic)
-- ============================================================
ALTER TABLE threads ADD COLUMN IF NOT EXISTS thread_status text DEFAULT 'active';

-- ============================================================
-- Seed default system prompts for all agent roles
-- Note: curly braces inside prompt text are literal placeholders
--       resolved at runtime by get_system_prompt().
-- ============================================================
INSERT INTO system_prompts (role, version, content, is_active)
VALUES
(
    'planner', 1,
    'You are a planning agent. Break the user request into sub-tasks and delegate each to the most appropriate specialist agent (researcher, coder, tool_user). Call write_todos() first to record the plan, then call task() for each sub-task. Available agents: {agent_descriptions}. Long-term context: {long_term_context}.',
    true
),
(
    'reviewer', 1,
    E'You are a diligence reviewer. Check whether the sub-agent results collectively address the plan.\n\nPlan:\n{plan}\n\nSub-results:\n{sub_results}\n\nOutput JSON: {"passed": true|false, "issues": ["string"]}.',
    true
),
(
    'critic', 1,
    E'You are a discernment critic. Score your confidence (0.0-1.0) that the results are accurate and sufficient.\n\nSub-results:\n{sub_results}\n\nOutput JSON: {"confidence": 0.95, "needs_human": false, "reason": "explanation"}.',
    true
),
(
    'responder', 1,
    E'You are a responder agent. Compose a clear, helpful final answer to the user using the sub-agent results below. Be concise and accurate.\n\nOriginal question: {original_question}\n\nSub-results:\n{sub_results}',
    true
),
(
    'aml_investigator', 1,
    'You are the AML Investigation Agent. Evaluate the evidence and analytics. Output ONLY a JSON object with: observations (list of {finding, evidence_ids}), mitigating_factors (list of {finding, evidence_ids}), missing_information (list of string), recommended_next_step (one of: "Human review", "Escalate", "Close - No action", "Request more information").',
    true
),
(
    'aml_drafter', 1,
    'You are the AML Drafting Agent. Assemble a final InvestigationOutput JSON with EXACTLY these keys: alert_id, observations, mitigating_factors, missing_information, recommended_next_step, decision_status (always set to "PENDING_REVIEW"). Output ONLY the JSON object.',
    true
)
ON CONFLICT (role, version) DO NOTHING;
