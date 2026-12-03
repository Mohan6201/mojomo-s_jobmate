CREATE TABLE tracked_applications (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id smallint NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    job_id bigint REFERENCES jobs(id) ON DELETE SET NULL,
    company text NOT NULL,
    title text NOT NULL,
    company_title_hash char(64) NOT NULL,
    posting_url text NOT NULL,
    state text NOT NULL CHECK (state IN ('saved', 'queued', 'needs_approval', 'applied',
        'referral_requested', 'replied', 'interview', 'offer', 'rejected', 'failed')),
    revision integer NOT NULL DEFAULT 1,
    receipt_ref text,
    receipt_source text CHECK (receipt_source IN ('confirmation_page', 'confirmation_email')),
    receipt_excerpt text,
    applied_at timestamptz,
    applied_on date,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_id, company_title_hash),
    CHECK (
        (receipt_ref IS NOT NULL AND receipt_source IS NOT NULL
         AND receipt_excerpt IS NOT NULL AND applied_on IS NOT NULL)
        OR (state <> 'applied' AND receipt_ref IS NULL AND receipt_source IS NULL
            AND receipt_excerpt IS NULL AND applied_at IS NULL AND applied_on IS NULL)
    )
);

CREATE TABLE application_tracking_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    application_id uuid NOT NULL REFERENCES tracked_applications(id) ON DELETE CASCADE,
    state text NOT NULL,
    note text,
    occurred_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX application_tracking_history ON application_tracking_events(application_id, id);

CREATE INDEX tracked_applications_list ON tracked_applications(owner_id, updated_at DESC);
