-- Broadcast session login/revocation events in real time over /ws/workspace.
DROP TRIGGER IF EXISTS workspace_sessions_changed ON sessions;
CREATE TRIGGER workspace_sessions_changed
AFTER INSERT OR DELETE ON sessions
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();
