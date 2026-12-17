CREATE TABLE IF NOT EXISTS job_boards (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source text NOT NULL CHECK (source IN ('greenhouse', 'lever', 'ashby')),
    board text NOT NULL CHECK (board ~ '^[a-zA-Z0-9_-]{1,100}$'),
    company text NOT NULL CHECK (length(btrim(company)) BETWEEN 1 AND 200),
    enabled boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source, board)
);

INSERT INTO job_boards (source, board, company) VALUES
    ('greenhouse', 'gitlab', 'GitLab'),
    ('lever', 'palantir', 'Palantir'),
    ('lever', 'valgenesis', 'ValGenesis'),
    ('ashby', 'linear', 'Linear')
ON CONFLICT (source, board) DO NOTHING;

ALTER TABLE job_route_evidence
    ADD COLUMN IF NOT EXISTS contact_label text;

CREATE TABLE IF NOT EXISTS outreach_drafts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id smallint NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    job_id bigint REFERENCES jobs(id) ON DELETE SET NULL,
    application_id uuid REFERENCES tracked_applications(id) ON DELETE SET NULL,
    company text NOT NULL CHECK (length(btrim(company)) BETWEEN 1 AND 220),
    role_title text NOT NULL CHECK (length(btrim(role_title)) BETWEEN 1 AND 220),
    recipient_name text NOT NULL DEFAULT '',
    recipient_channel text NOT NULL CHECK (recipient_channel IN ('email', 'linkedin', 'other')),
    tone text NOT NULL CHECK (tone IN ('warm', 'concise', 'formal', 'confident')),
    subject text NOT NULL DEFAULT '',
    body text NOT NULL CHECK (length(btrim(body)) BETWEEN 1 AND 4000),
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'ready', 'sent')),
    sent_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS outreach_drafts_owner ON outreach_drafts(owner_id, updated_at DESC);

CREATE OR REPLACE FUNCTION notify_workspace_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_notify('jobmate_workspace', TG_TABLE_NAME);
    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION notify_job_ingest() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_notify('jobmate_ingest', TG_TABLE_NAME);
    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS workspace_boards_changed ON job_boards;
CREATE TRIGGER workspace_boards_changed
AFTER INSERT OR UPDATE OR DELETE ON job_boards
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();

DROP TRIGGER IF EXISTS workspace_ingestion_changed ON ingestion_status;
CREATE TRIGGER workspace_ingestion_changed
AFTER INSERT OR UPDATE OR DELETE ON ingestion_status
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();

DROP TRIGGER IF EXISTS workspace_route_evidence_changed ON job_route_evidence;
CREATE TRIGGER workspace_route_evidence_changed
AFTER INSERT OR UPDATE OR DELETE ON job_route_evidence
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();

DROP TRIGGER IF EXISTS workspace_outreach_changed ON outreach_drafts;
CREATE TRIGGER workspace_outreach_changed
AFTER INSERT OR UPDATE OR DELETE ON outreach_drafts
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();

DROP TRIGGER IF EXISTS workspace_reviews_changed ON job_reviews;
CREATE TRIGGER workspace_reviews_changed
AFTER INSERT OR UPDATE OR DELETE ON job_reviews
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();

DROP TRIGGER IF EXISTS ingest_observation_notify ON job_observations;
CREATE TRIGGER ingest_observation_notify
AFTER INSERT OR UPDATE ON job_observations
FOR EACH STATEMENT EXECUTE FUNCTION notify_job_ingest();
