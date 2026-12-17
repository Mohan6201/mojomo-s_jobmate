-- v2.0 Multi-Agent, Secrets Vault, Scoped Tokens, Real-Time Alerts & Extended ATS Channels

DO $$
DECLARE
    r record;
BEGIN
    FOR r IN
        SELECT conname
        FROM pg_constraint
        WHERE conrelid = 'jobs'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) LIKE '%ats_type%'
    LOOP
        EXECUTE format('ALTER TABLE jobs DROP CONSTRAINT %I', r.conname);
    END LOOP;

    FOR r IN
        SELECT conname
        FROM pg_constraint
        WHERE conrelid = 'job_observations'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) LIKE '%source_timestamp_kind%'
    LOOP
        EXECUTE format('ALTER TABLE job_observations DROP CONSTRAINT %I', r.conname);
    END LOOP;

    FOR r IN
        SELECT conname
        FROM pg_constraint
        WHERE conrelid = 'job_boards'::regclass
          AND contype = 'c'
          AND (pg_get_constraintdef(oid) LIKE '%source%' OR pg_get_constraintdef(oid) LIKE '%board%')
    LOOP
        EXECUTE format('ALTER TABLE job_boards DROP CONSTRAINT %I', r.conname);
    END LOOP;
END $$;

ALTER TABLE jobs
    ADD CONSTRAINT jobs_ats_type_check
    CHECK (ats_type IN (
        'greenhouse', 'lever', 'ashby', 'workday', 'smartrecruiters',
        'recruitee', 'remotive', 'linkedin', 'naukri', 'external'
    ));

ALTER TABLE job_observations
    ADD CONSTRAINT job_observations_source_timestamp_kind_check
    CHECK (source_timestamp_kind IN (
        'first_published', 'last_published', 'provider_created', 'alert_received', 'captured'
    ));

ALTER TABLE job_boards
    ADD COLUMN IF NOT EXISTS poll_interval_seconds integer NOT NULL DEFAULT 900
        CHECK (poll_interval_seconds BETWEEN 120 AND 86400);

ALTER TABLE job_boards
    ADD CONSTRAINT job_boards_source_check
    CHECK (source IN ('greenhouse', 'lever', 'ashby', 'workday', 'smartrecruiters', 'recruitee', 'remotive'));

ALTER TABLE job_boards
    ADD CONSTRAINT job_boards_board_check
    CHECK (board ~ '^[a-zA-Z0-9_.:|/-]{1,200}$');

INSERT INTO job_boards (source, board, company, poll_interval_seconds) VALUES
    ('remotive', 'devops', 'Remotive DevOps Feed', 600)
ON CONFLICT (source, board) DO NOTHING;

CREATE TABLE IF NOT EXISTS owner_secrets (
    owner_id smallint NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    provider text NOT NULL CHECK (provider ~ '^[a-z0-9_-]{2,40}$'),
    encrypted_blob text NOT NULL,
    masked_hint text NOT NULL DEFAULT '',
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id, provider)
);

CREATE TABLE IF NOT EXISTS api_tokens (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id smallint NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 80),
    token_prefix text NOT NULL,
    token_digest bytea NOT NULL UNIQUE,
    scopes text[] NOT NULL DEFAULT ARRAY['jobs:ingest','profile:read'],
    last_used_at timestamptz,
    expires_at timestamptz,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS api_tokens_owner_idx ON api_tokens(owner_id, created_at DESC);

CREATE TABLE IF NOT EXISTS security_audit_logs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id smallint NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    event_type text NOT NULL,
    actor text NOT NULL DEFAULT 'owner',
    ip_hint text NOT NULL DEFAULT '',
    status text NOT NULL DEFAULT 'ok',
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS security_audit_logs_owner_idx
    ON security_audit_logs(owner_id, created_at DESC);

CREATE TABLE IF NOT EXISTS agent_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id smallint NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    job_id bigint REFERENCES jobs(id) ON DELETE SET NULL,
    workflow_name text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'completed', 'needs_attention', 'failed')),
    summary text NOT NULL DEFAULT '',
    steps jsonb NOT NULL DEFAULT '[]'::jsonb,
    blockers jsonb NOT NULL DEFAULT '[]'::jsonb,
    tailored_kit jsonb NOT NULL DEFAULT '{}'::jsonb,
    interview_prep jsonb NOT NULL DEFAULT '{}'::jsonb,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);

CREATE INDEX IF NOT EXISTS agent_runs_owner_idx ON agent_runs(owner_id, started_at DESC);
CREATE INDEX IF NOT EXISTS agent_runs_job_idx ON agent_runs(owner_id, job_id, started_at DESC);

CREATE TABLE IF NOT EXISTS notification_deliveries (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id smallint NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    channel text NOT NULL CHECK (channel IN ('telegram', 'whatsapp', 'email')),
    job_id bigint REFERENCES jobs(id) ON DELETE SET NULL,
    subject text NOT NULL DEFAULT '',
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    status text NOT NULL CHECK (status IN ('sent', 'failed', 'skipped')),
    external_id text NOT NULL DEFAULT '',
    error_message text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS notification_deliveries_owner_idx
    ON notification_deliveries(owner_id, created_at DESC);

CREATE TABLE IF NOT EXISTS job_alerts_inbox (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id smallint NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    provider text NOT NULL,
    external_message_id text NOT NULL,
    sender text NOT NULL DEFAULT '',
    subject text NOT NULL DEFAULT '',
    parsed_count integer NOT NULL DEFAULT 0,
    received_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_id, provider, external_message_id)
);

CREATE INDEX IF NOT EXISTS job_alerts_inbox_owner_idx ON job_alerts_inbox(owner_id, created_at DESC);

DROP TRIGGER IF EXISTS workspace_owner_secrets_changed ON owner_secrets;
CREATE TRIGGER workspace_owner_secrets_changed
AFTER INSERT OR UPDATE OR DELETE ON owner_secrets
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();

DROP TRIGGER IF EXISTS workspace_api_tokens_changed ON api_tokens;
CREATE TRIGGER workspace_api_tokens_changed
AFTER INSERT OR UPDATE OR DELETE ON api_tokens
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();

DROP TRIGGER IF EXISTS workspace_agent_runs_changed ON agent_runs;
CREATE TRIGGER workspace_agent_runs_changed
AFTER INSERT OR UPDATE OR DELETE ON agent_runs
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();

DROP TRIGGER IF EXISTS workspace_notifications_changed ON notification_deliveries;
CREATE TRIGGER workspace_notifications_changed
AFTER INSERT OR UPDATE OR DELETE ON notification_deliveries
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();

DROP TRIGGER IF EXISTS workspace_job_alerts_changed ON job_alerts_inbox;
CREATE TRIGGER workspace_job_alerts_changed
AFTER INSERT OR UPDATE OR DELETE ON job_alerts_inbox
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();
