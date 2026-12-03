CREATE TABLE job_route_evidence (
    owner_id smallint NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    job_id bigint NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('referrer', 'recruiter', 'portal')),
    channel text NOT NULL CHECK (channel IN ('email', 'linkedin', 'naukri', 'internshala')),
    destination text,
    verified_at timestamptz NOT NULL,
    revoked_at timestamptz,
    CHECK (
        (kind = 'portal' AND channel IN ('linkedin', 'naukri', 'internshala') AND destination IS NOT NULL)
        OR (kind = 'referrer' AND channel IN ('email', 'linkedin') AND destination IS NULL)
        OR (kind = 'recruiter' AND channel = 'email' AND destination IS NULL)
    ),
    PRIMARY KEY (owner_id, job_id, kind, channel)
);

CREATE TABLE job_action_receipts (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id smallint NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    job_id bigint NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    channel text NOT NULL CHECK (channel IN ('employer_ats', 'email', 'linkedin', 'naukri', 'internshala')),
    action text NOT NULL CHECK (action IN ('application', 'outreach')),
    receipt_ref text NOT NULL CHECK (length(receipt_ref) BETWEEN 1 AND 255),
    occurred_at timestamptz NOT NULL,
    UNIQUE (owner_id, channel, action, receipt_ref)
);
CREATE INDEX job_action_daily ON job_action_receipts(owner_id, occurred_at);
CREATE UNIQUE INDEX job_single_application ON job_action_receipts(owner_id, job_id)
    WHERE action = 'application';

CREATE TABLE job_routes (
    profile_revision_id bigint NOT NULL,
    job_id bigint NOT NULL,
    preferences_hash text NOT NULL,
    algorithm text NOT NULL,
    strategy_revision text NOT NULL,
    job_signature text NOT NULL,
    strategy text NOT NULL CHECK (strategy IN ('DIRECT_ATS', 'REFERRAL_FIRST', 'EMAIL_RECRUITER', 'PORTAL_APPLY', 'SKIP')),
    channel text CHECK (channel IN ('employer_ats', 'email', 'linkedin', 'naukri', 'internshala')),
    reason text NOT NULL,
    evidence jsonb NOT NULL,
    destination text,
    fallback jsonb,
    decided_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (profile_revision_id, job_id, preferences_hash, algorithm, strategy_revision),
    FOREIGN KEY (profile_revision_id, job_id, preferences_hash, algorithm)
        REFERENCES job_matches(profile_revision_id, job_id, preferences_hash, algorithm) ON DELETE CASCADE
);
