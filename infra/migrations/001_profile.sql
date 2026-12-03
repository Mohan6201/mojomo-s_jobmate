CREATE TABLE owner (
    id smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    email text UNIQUE NOT NULL,
    password_hash text NOT NULL
);

CREATE TABLE sessions (
    token_digest bytea PRIMARY KEY,
    owner_id smallint NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);

CREATE INDEX sessions_expires_at ON sessions(expires_at);

CREATE TABLE resume_uploads (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id smallint NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    filename text NOT NULL,
    sha256 text NOT NULL,
    candidates jsonb NOT NULL,
    uploaded_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_id, id)
);

CREATE TABLE profile_revisions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id smallint NOT NULL REFERENCES owner(id) ON DELETE CASCADE,
    resume_id uuid,
    facts jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (owner_id, resume_id) REFERENCES resume_uploads(owner_id, id)
);

CREATE INDEX profile_revisions_owner_id ON profile_revisions(owner_id, id DESC);

CREATE TABLE preferences (
    owner_id smallint PRIMARY KEY REFERENCES owner(id) ON DELETE CASCADE,
    settings jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
