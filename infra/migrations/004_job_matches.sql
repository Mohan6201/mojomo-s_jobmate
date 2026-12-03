CREATE TABLE job_matches (
    profile_revision_id bigint NOT NULL REFERENCES profile_revisions(id) ON DELETE CASCADE,
    job_id bigint NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    preferences_hash text NOT NULL,
    job_signature text NOT NULL,
    algorithm text NOT NULL,
    score integer CHECK (score BETWEEN 0 AND 100),
    coverage integer NOT NULL CHECK (coverage BETWEEN 0 AND 100),
    components jsonb NOT NULL,
    blockers jsonb NOT NULL,
    rationale text NOT NULL,
    scored_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (profile_revision_id, job_id, preferences_hash, algorithm)
);

CREATE INDEX job_matches_ranking ON job_matches
    (profile_revision_id, preferences_hash, algorithm, score DESC NULLS LAST, job_id);

CREATE VIEW matchable_jobs AS
SELECT jobs.*, md5(jsonb_build_array(title, description, locations, workplace)::text) AS signature
FROM jobs
WHERE EXISTS (
    SELECT 1 FROM job_observations
    WHERE job_id = jobs.id AND expired_at IS NULL
);
