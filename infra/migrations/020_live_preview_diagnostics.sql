ALTER TABLE dry_run_artifacts
    DROP CONSTRAINT IF EXISTS dry_run_artifacts_kind_check;

ALTER TABLE dry_run_artifacts
    ADD CONSTRAINT dry_run_artifacts_kind_check
    CHECK (kind IN ('fields', 'preview', 'live_page'));

ALTER TABLE application_dry_runs
    ADD COLUMN IF NOT EXISTS diagnostics jsonb NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS preflight jsonb NOT NULL DEFAULT '{}'::jsonb;
