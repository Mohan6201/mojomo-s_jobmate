-- v3.1 Interview Coach Studio & LinkedIn 4-Part Profile Optimizer

CREATE TABLE IF NOT EXISTS interview_coach_sessions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id smallint NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    job_id bigint REFERENCES jobs(id) ON DELETE SET NULL,
    company text NOT NULL CHECK (length(btrim(company)) BETWEEN 1 AND 200),
    role_title text NOT NULL CHECK (length(btrim(role_title)) BETWEEN 1 AND 220),
    jd_excerpt text NOT NULL DEFAULT '',
    questions jsonb NOT NULL DEFAULT '[]'::jsonb,
    flashcards jsonb NOT NULL DEFAULT '[]'::jsonb,
    overall_score numeric(4, 1),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS interview_coach_owner_idx
    ON interview_coach_sessions(owner_id, updated_at DESC);

DROP TRIGGER IF EXISTS workspace_interview_coach_changed ON interview_coach_sessions;
CREATE TRIGGER workspace_interview_coach_changed
AFTER INSERT OR UPDATE OR DELETE ON interview_coach_sessions
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();

CREATE TABLE IF NOT EXISTS linkedin_profile_audits (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id smallint NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    target_role text NOT NULL DEFAULT '',
    current_profile jsonb NOT NULL DEFAULT '{}'::jsonb,
    sections jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS linkedin_audits_owner_idx
    ON linkedin_profile_audits(owner_id, updated_at DESC);

DROP TRIGGER IF EXISTS workspace_linkedin_audits_changed ON linkedin_profile_audits;
CREATE TRIGGER workspace_linkedin_audits_changed
AFTER INSERT OR UPDATE OR DELETE ON linkedin_profile_audits
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();
