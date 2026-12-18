-- Add LinkedIn-style standardized job categorization (category & seniority) and explicit user feedback intent loop
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS category text;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS seniority text;

CREATE INDEX IF NOT EXISTS jobs_category_idx ON jobs (category) WHERE category IS NOT NULL;
CREATE INDEX IF NOT EXISTS jobs_seniority_idx ON jobs (seniority) WHERE seniority IS NOT NULL;

CREATE TABLE IF NOT EXISTS job_feedback (
    owner_id bigint NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    job_id bigint NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    signal text NOT NULL CHECK (signal IN ('interested', 'dismissed', 'not_relevant')),
    reason text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id, job_id)
);

CREATE INDEX IF NOT EXISTS job_feedback_owner_signal_idx ON job_feedback (owner_id, signal);
ALTER TABLE job_feedback ENABLE ROW LEVEL SECURITY;
