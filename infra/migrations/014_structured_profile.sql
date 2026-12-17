ALTER TABLE resume_uploads
    ADD COLUMN IF NOT EXISTS extracted_text text,
    ADD COLUMN IF NOT EXISTS char_count integer;

CREATE TABLE IF NOT EXISTS profile_details (
    owner_id smallint PRIMARY KEY REFERENCES owner(id) ON DELETE CASCADE,
    full_name text NOT NULL DEFAULT '',
    phone_country_code text NOT NULL DEFAULT '+91',
    phone_number text NOT NULL DEFAULT '',
    email text NOT NULL DEFAULT '',
    linkedin_url text NOT NULL DEFAULT '',
    github_url text NOT NULL DEFAULT '',
    portfolio_url text NOT NULL DEFAULT '',
    headline text NOT NULL DEFAULT '',
    current_role_title text NOT NULL DEFAULT '',
    current_company text NOT NULL DEFAULT '',
    experience_level text NOT NULL DEFAULT '',
    experience_years smallint,
    experience_months smallint,
    college text NOT NULL DEFAULT '',
    no_degree_story text NOT NULL DEFAULT '',
    skip_strict_degree boolean NOT NULL DEFAULT false,
    work_history jsonb NOT NULL DEFAULT '[]'::jsonb,
    education_entries jsonb NOT NULL DEFAULT '[]'::jsonb,
    skills jsonb NOT NULL DEFAULT '[]'::jsonb,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS saved_documents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id smallint NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('resume', 'cover_letter')),
    title text NOT NULL CHECK (length(btrim(title)) BETWEEN 1 AND 200),
    target_role text NOT NULL DEFAULT '',
    company text NOT NULL DEFAULT '',
    job_id bigint REFERENCES jobs(id) ON DELETE SET NULL,
    content text NOT NULL CHECK (length(btrim(content)) BETWEEN 1 AND 40000),
    is_default boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS saved_documents_owner ON saved_documents(owner_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS candidate_contacts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id smallint NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    full_name text NOT NULL CHECK (length(btrim(full_name)) BETWEEN 1 AND 160),
    company text NOT NULL DEFAULT '',
    title text NOT NULL DEFAULT '',
    email text NOT NULL DEFAULT '',
    linkedin_url text NOT NULL DEFAULT '',
    relationship text NOT NULL DEFAULT 'connection' CHECK (relationship IN ('referrer', 'recruiter', 'connection')),
    source text NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'linkedin_csv')),
    notes text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS candidate_contacts_company ON candidate_contacts(owner_id, lower(company));

DROP TRIGGER IF EXISTS workspace_profile_details_changed ON profile_details;
CREATE TRIGGER workspace_profile_details_changed
AFTER INSERT OR UPDATE OR DELETE ON profile_details
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();

DROP TRIGGER IF EXISTS workspace_saved_documents_changed ON saved_documents;
CREATE TRIGGER workspace_saved_documents_changed
AFTER INSERT OR UPDATE OR DELETE ON saved_documents
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();

DROP TRIGGER IF EXISTS workspace_candidate_contacts_changed ON candidate_contacts;
CREATE TRIGGER workspace_candidate_contacts_changed
AFTER INSERT OR UPDATE OR DELETE ON candidate_contacts
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();
