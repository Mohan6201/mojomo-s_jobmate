-- Verified robots-compliant India product companies & APAC-remote GCC / engineering boards
INSERT INTO job_boards (source, board, company, enabled, poll_interval_seconds) VALUES
    ('lever', 'hevodata', 'Hevo Data (Bengaluru)', true, 600),
    ('greenhouse', 'fivetran', 'Fivetran (Bengaluru / India)', true, 600),
    ('greenhouse', 'canonical', 'Canonical (India / APAC Remote)', true, 900),
    ('greenhouse', 'pagerduty', 'PagerDuty (India / Remote)', true, 900),
    ('greenhouse', 'contentful', 'Contentful', true, 900),
    ('ashby', 'supabase', 'Supabase (Remote Worldwide / APAC)', true, 600),
    ('ashby', 'langchain', 'LangChain', true, 900),
    ('ashby', 'coder', 'Coder (Remote)', true, 900)
ON CONFLICT (source, board) DO UPDATE SET
    enabled = true,
    company = excluded.company,
    poll_interval_seconds = excluded.poll_interval_seconds;
