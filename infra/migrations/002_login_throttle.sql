ALTER TABLE owner ADD COLUMN failed_attempts integer NOT NULL DEFAULT 0;
ALTER TABLE owner ADD COLUMN last_failure_at timestamptz;
ALTER TABLE owner ADD COLUMN locked_until timestamptz;
