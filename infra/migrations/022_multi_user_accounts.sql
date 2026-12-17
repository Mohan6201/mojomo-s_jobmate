-- Upgrade single-owner schema to multi-user isolated workspaces with organization Google SSO policy.
ALTER TABLE owner DROP CONSTRAINT IF EXISTS owner_id_check;
ALTER TABLE owner ALTER COLUMN id DROP DEFAULT;

CREATE SEQUENCE IF NOT EXISTS owner_id_seq OWNED BY owner.id;
SELECT setval('owner_id_seq', GREATEST(COALESCE((SELECT max(id) FROM owner), 1), 1), true);
ALTER TABLE owner ALTER COLUMN id SET DEFAULT nextval('owner_id_seq');

ALTER TABLE owner
    ADD COLUMN IF NOT EXISTS role text NOT NULL DEFAULT 'member' CHECK (role IN ('admin', 'member')),
    ADD COLUMN IF NOT EXISTS display_name text,
    ADD COLUMN IF NOT EXISTS created_at timestamptz NOT NULL DEFAULT now();

UPDATE owner SET role = 'admin' WHERE id = 1;

CREATE TABLE IF NOT EXISTS org_auth_policy (
    id smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    mode text NOT NULL DEFAULT 'open_google' CHECK (mode IN ('open_google', 'domain_only', 'invite_only', 'owner_only')),
    allowed_domain text,
    allowed_emails text[] NOT NULL DEFAULT '{}',
    updated_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO org_auth_policy (id, mode)
VALUES (1, 'open_google')
ON CONFLICT (id) DO NOTHING;

DROP TRIGGER IF EXISTS workspace_org_policy_changed ON org_auth_policy;
CREATE TRIGGER workspace_org_policy_changed
AFTER INSERT OR UPDATE OR DELETE ON org_auth_policy
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();
