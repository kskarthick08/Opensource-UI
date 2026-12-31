CREATE TABLE chat_threads (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_session_id UUID REFERENCES sessions(id) ON DELETE SET NULL,
    title TEXT NOT NULL CHECK (char_length(title) BETWEEN 1 AND 160),
    revision BIGINT NOT NULL DEFAULT 0 CHECK (revision >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX chat_threads_user_updated_idx
    ON chat_threads (user_id, updated_at DESC, id DESC);

CREATE TABLE chat_messages (
    id UUID NOT NULL,
    thread_id UUID NOT NULL REFERENCES chat_threads(id) ON DELETE CASCADE,
    created_session_id UUID REFERENCES sessions(id) ON DELETE SET NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL CHECK (char_length(content) BETWEEN 1 AND 12000),
    position BIGINT NOT NULL CHECK (position >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (thread_id, position),
    PRIMARY KEY (thread_id, id)
);

CREATE TABLE chat_runs (
    id UUID NOT NULL,
    thread_id UUID NOT NULL REFERENCES chat_threads(id) ON DELETE CASCADE,
    created_session_id UUID REFERENCES sessions(id) ON DELETE SET NULL,
    input_message_id UUID NOT NULL,
    provider TEXT NOT NULL CHECK (char_length(provider) BETWEEN 1 AND 128),
    model TEXT NOT NULL CHECK (char_length(model) BETWEEN 1 AND 128),
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (thread_id, id),
    UNIQUE (thread_id, input_message_id),
    FOREIGN KEY (thread_id, input_message_id) REFERENCES chat_messages(thread_id, id) ON DELETE CASCADE
);

CREATE TABLE chat_run_events (
    thread_id UUID NOT NULL,
    run_id UUID NOT NULL,
    sequence BIGINT NOT NULL CHECK (sequence >= 0),
    event_type TEXT NOT NULL CHECK (char_length(event_type) BETWEEN 1 AND 64),
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (thread_id, run_id, sequence),
    FOREIGN KEY (thread_id, run_id) REFERENCES chat_runs(thread_id, id) ON DELETE CASCADE
);
