-- Reusable candidate screening answer bank & verified India/Chennai MNC boards.

CREATE TABLE IF NOT EXISTS owner_saved_answers (
    owner_id integer NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    question_key text NOT NULL,
    question_label text NOT NULL,
    answer text NOT NULL,
    source text NOT NULL DEFAULT 'owner_saved',
    updated_at timestamp with time zone NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id, question_key)
);

-- Disable persistently IP-blocked Workday wd1 hosts (PayPal/Trimble return Akamai 429 on headless fetches)
-- so board health reflects live active feeds while keeping KLA + wd5/wd12 + Direct India MNC boards active.
UPDATE job_boards
SET enabled = false
WHERE source = 'workday'
  AND (
    board LIKE 'paypal.wd1.myworkdayjobs.com|%'
    OR board LIKE 'trimble.wd1.myworkdayjobs.com|%'
  );

DELETE FROM ingestion_status
WHERE source = 'workday'
  AND (
    board LIKE 'paypal.wd1.myworkdayjobs.com|%'
    OR board LIKE 'trimble.wd1.myworkdayjobs.com|%'
  );

-- Seed verified India-hiring MNC & Chennai/Bengaluru product engineering boards (HTTP 200 tested).
INSERT INTO job_boards (source, board, company, enabled, poll_interval_seconds) VALUES
    ('smartrecruiters', 'Freshworks', 'Freshworks (Chennai / India)', true, 600),
    ('smartrecruiters', 'BoschGroup', 'Bosch Global Software (India)', true, 900),
    ('smartrecruiters', 'Eurofins', 'Eurofins IT Solutions (India)', true, 900),
    ('smartrecruiters', 'Experian', 'Experian (India)', true, 900),
    ('greenhouse', 'okta', 'Okta (India)', true, 600),
    ('greenhouse', 'zscaler', 'Zscaler (India)', true, 600),
    ('greenhouse', 'databricks', 'Databricks (India)', true, 600),
    ('greenhouse', 'stripe', 'Stripe (India)', true, 600),
    ('greenhouse', 'rubrik', 'Rubrik (India)', true, 600),
    ('greenhouse', 'celonis', 'Celonis (India)', true, 600),
    ('greenhouse', 'elastic', 'Elastic (India/Remote)', true, 600),
    ('greenhouse', 'airbnb', 'Airbnb (India)', true, 900),
    ('greenhouse', 'druva', 'Druva (India)', true, 900),
    ('lever', 'paytm', 'Paytm (India)', true, 900),
    ('lever', 'meesho', 'Meesho (Bengaluru)', true, 900),
    ('lever', 'cred', 'CRED (Bengaluru)', true, 900),
    ('workday', 'cisco.wd5.myworkdayjobs.com|cisco|Cisco_Careers|India', 'Cisco (India)', true, 1200),
    ('workday', 'salesforce.wd12.myworkdayjobs.com|salesforce|External_Career_Site|India', 'Salesforce (India)', true, 1200),
    ('workday', 'adobe.wd5.myworkdayjobs.com|adobe|external_experienced|India', 'Adobe (India)', true, 1200)
ON CONFLICT (source, board) DO UPDATE SET
    enabled = true,
    company = excluded.company;

UPDATE job_boards
SET board = 'kla.wd1.myworkdayjobs.com|kla|Search|India',
    company = 'KLA (Chennai / India)',
    poll_interval_seconds = 1200
WHERE source = 'workday' AND board = 'kla.wd1.myworkdayjobs.com|kla|Search|Chennai'
  AND NOT EXISTS (SELECT 1 FROM job_boards WHERE source = 'workday' AND board = 'kla.wd1.myworkdayjobs.com|kla|Search|India');

DELETE FROM ingestion_status
WHERE source = 'workday' AND board = 'kla.wd1.myworkdayjobs.com|kla|Search|Chennai';

ALTER TABLE dry_run_artifacts
    DROP CONSTRAINT IF EXISTS dry_run_artifacts_kind_check;

ALTER TABLE dry_run_artifacts
    ADD CONSTRAINT dry_run_artifacts_kind_check
    CHECK (kind IN ('fields', 'preview', 'live_page', 'filled_live_page'));
