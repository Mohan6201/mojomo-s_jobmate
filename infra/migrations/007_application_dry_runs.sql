CREATE TABLE application_dry_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id smallint NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    profile_revision_id bigint NOT NULL REFERENCES profile_revisions(id) ON DELETE CASCADE,
    job_id bigint NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    preferences_hash text NOT NULL,
    job_signature text NOT NULL,
    ats_type text NOT NULL,
    destination text NOT NULL,
    state text NOT NULL DEFAULT 'queued' CHECK (
        state IN ('queued', 'inspecting', 'needs_approval', 'approved', 'rejected', 'failed')
    ),
    draft jsonb,
    fields jsonb,
    answers jsonb,
    reason text,
    audit jsonb NOT NULL DEFAULT '[]',
    review_version integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    lease_token uuid,
    lease_expires_at timestamptz
);
CREATE INDEX application_dry_runs_queue ON application_dry_runs(created_at)
    WHERE state = 'queued' OR state = 'inspecting';
CREATE INDEX application_dry_runs_owner ON application_dry_runs(owner_id, created_at DESC);
CREATE UNIQUE INDEX application_dry_runs_active ON application_dry_runs(owner_id, job_id)
    WHERE state IN ('queued', 'inspecting', 'needs_approval');

CREATE TABLE dry_run_artifacts (
    run_id uuid NOT NULL REFERENCES application_dry_runs(id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('fields', 'preview')),
    image bytea NOT NULL CHECK (octet_length(image) <= 1500000),
    PRIMARY KEY (run_id, kind)
);
