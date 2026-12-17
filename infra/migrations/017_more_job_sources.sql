ALTER TABLE job_boards
    DROP CONSTRAINT IF EXISTS job_boards_source_check;

ALTER TABLE job_boards
    ADD CONSTRAINT job_boards_source_check CHECK (
        source = ANY (ARRAY[
            'greenhouse'::text,
            'lever'::text,
            'ashby'::text,
            'workday'::text,
            'smartrecruiters'::text,
            'recruitee'::text,
            'remotive'::text,
            'workable'::text,
            'pinpoint'::text,
            'rippling'::text,
            'himalayas'::text,
            'jobicy'::text,
            'weworkremotely'::text
        ])
    );

ALTER TABLE jobs
    DROP CONSTRAINT IF EXISTS jobs_ats_type_check;

ALTER TABLE jobs
    ADD CONSTRAINT jobs_ats_type_check CHECK (
        ats_type = ANY (ARRAY[
            'greenhouse'::text,
            'lever'::text,
            'ashby'::text,
            'workday'::text,
            'smartrecruiters'::text,
            'recruitee'::text,
            'remotive'::text,
            'workable'::text,
            'pinpoint'::text,
            'rippling'::text,
            'himalayas'::text,
            'jobicy'::text,
            'weworkremotely'::text,
            'linkedin'::text,
            'naukri'::text,
            'external'::text
        ])
    );
