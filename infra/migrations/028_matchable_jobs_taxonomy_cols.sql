-- Expose category and seniority columns cleanly on the matchable_jobs view
CREATE OR REPLACE VIEW matchable_jobs AS
 SELECT id,
    apply_url,
    company,
    title,
    company_title_hash,
    locations,
    workplace,
    description,
    ats_type,
    first_seen_at,
    last_seen_at,
    md5(jsonb_build_array(title, description, locations, workplace)::text) AS signature,
    category,
    seniority
   FROM jobs
  WHERE (EXISTS ( SELECT 1
           FROM job_observations
          WHERE job_observations.job_id = jobs.id AND job_observations.expired_at IS NULL));
