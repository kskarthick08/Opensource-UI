ALTER TABLE chat_runs
    ADD COLUMN output_message_id UUID,
    ADD COLUMN error_code TEXT,
    ADD CONSTRAINT chat_runs_output_message_fk
        FOREIGN KEY (thread_id, output_message_id)
        REFERENCES chat_messages(thread_id, id) ON DELETE NO ACTION;

CREATE UNIQUE INDEX chat_runs_one_active_per_thread_idx
    ON chat_runs (thread_id)
    WHERE status IN ('queued', 'running');
