ALTER TABLE owner ALTER COLUMN password_hash DROP NOT NULL;
ALTER TABLE owner ADD COLUMN google_subject text UNIQUE;
ALTER TABLE owner ADD CONSTRAINT owner_has_sign_in CHECK
    (password_hash IS NOT NULL OR google_subject IS NOT NULL);

ALTER TABLE sessions ADD COLUMN created_at timestamptz;
ALTER TABLE sessions ADD COLUMN auth_method text CHECK (auth_method IN ('password', 'google'));

CREATE TABLE owner_setup (
    id smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    email text NOT NULL,
    token_digest bytea NOT NULL,
    expires_at timestamptz NOT NULL
);

CREATE TABLE google_login_flows (
    state_digest bytea PRIMARY KEY,
    browser_digest bytea NOT NULL,
    nonce text NOT NULL,
    verifier text NOT NULL,
    link_session_digest bytea,
    expires_at timestamptz NOT NULL
);

CREATE INDEX google_login_flows_expiry ON google_login_flows(expires_at);
