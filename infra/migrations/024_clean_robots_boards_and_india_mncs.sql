-- Keep only robots.txt-compliant, non-429 active boards enabled and add verified India MNC Greenhouse/Lever boards.

UPDATE job_boards
SET enabled = false
WHERE source = 'smartrecruiters'
   OR (source = 'workday' AND board IN (
       'kla.wd1.myworkdayjobs.com|kla|Search|India',
       'cisco.wd5.myworkdayjobs.com|cisco|Cisco_Careers|India',
       'adobe.wd5.myworkdayjobs.com|adobe|external_experienced|India'
   ));

DELETE FROM ingestion_status
WHERE source = 'smartrecruiters'
   OR (source = 'workday' AND board IN (
       'kla.wd1.myworkdayjobs.com|kla|Search|India',
       'cisco.wd5.myworkdayjobs.com|cisco|Cisco_Careers|India',
       'adobe.wd5.myworkdayjobs.com|adobe|external_experienced|India'
   ));

INSERT INTO job_boards (source, board, company, enabled, poll_interval_seconds) VALUES
    ('lever', 'zeta', 'Zeta (India)', true, 600),
    ('lever', 'coupa', 'Coupa (India)', true, 900),
    ('greenhouse', 'coinbase', 'Coinbase (India)', true, 600),
    ('greenhouse', 'samsara', 'Samsara (India)', true, 600),
    ('greenhouse', 'launchdarkly', 'LaunchDarkly (India)', true, 900),
    ('greenhouse', 'figma', 'Figma (India)', true, 900)
ON CONFLICT (source, board) DO UPDATE SET
    enabled = true,
    company = excluded.company;
