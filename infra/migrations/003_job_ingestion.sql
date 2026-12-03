CREATE TABLE jobs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    apply_url text NOT NULL UNIQUE,
    company text NOT NULL,
    title text NOT NULL,
    company_title_hash char(64) NOT NULL,
    locations text[] NOT NULL,
    workplace text,
    description text NOT NULL,
    ats_type text NOT NULL CHECK (ats_type IN ('greenhouse', 'lever', 'ashby')),
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX jobs_company_title_hash ON jobs(company_title_hash);

CREATE TABLE job_observations (
    source text NOT NULL,
    board text NOT NULL,
    external_id text NOT NULL,
    job_id bigint NOT NULL REFERENCES jobs(id),
    listing_url text NOT NULL,
    source_timestamp timestamptz,
    source_timestamp_kind text CHECK (source_timestamp_kind IN
      ('first_published', 'last_published', 'provider_created')),
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    missed_snapshots integer NOT NULL DEFAULT 0,
    expired_at timestamptz,
    CHECK ((source_timestamp IS NULL) = (source_timestamp_kind IS NULL)),
    PRIMARY KEY (source, board, external_id)
);

CREATE INDEX job_observations_active ON job_observations(job_id) WHERE expired_at IS NULL;

CREATE TABLE ingestion_status (
    source text NOT NULL,
    board text NOT NULL,
    last_success_at timestamptz,
    last_attempt_at timestamptz NOT NULL,
    failures integer NOT NULL DEFAULT 0,
    observed_count integer,
    error_category text,
    PRIMARY KEY (source, board)
);
