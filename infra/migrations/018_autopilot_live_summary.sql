-- Live Autopilot Mission Control telemetry & instant WebSocket event triggers

CREATE TABLE IF NOT EXISTS worker_telemetry (
    worker_name text PRIMARY KEY,
    phase text NOT NULL DEFAULT 'idle',
    headline text NOT NULL DEFAULT '',
    detail jsonb NOT NULL DEFAULT '{}'::jsonb,
    updated_at timestamptz NOT NULL DEFAULT now()
);

DROP TRIGGER IF EXISTS workspace_worker_telemetry_changed ON worker_telemetry;
CREATE TRIGGER workspace_worker_telemetry_changed
AFTER INSERT OR UPDATE OR DELETE ON worker_telemetry
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();

-- Ensure step updates inside application_dry_runs.audit (tailoring/inspecting/previewing) push immediately
DROP TRIGGER IF EXISTS workspace_preview_changed ON application_dry_runs;
CREATE TRIGGER workspace_preview_changed
AFTER INSERT OR UPDATE OF state, audit, reason, answers OR DELETE ON application_dry_runs
FOR EACH ROW EXECUTE FUNCTION notify_workspace_change();

DROP TRIGGER IF EXISTS workspace_owner_control_changed ON owner;
CREATE TRIGGER workspace_owner_control_changed
AFTER UPDATE OF previews_paused ON owner
FOR EACH ROW WHEN (OLD.previews_paused IS DISTINCT FROM NEW.previews_paused)
EXECUTE FUNCTION notify_workspace_change();

DROP TRIGGER IF EXISTS workspace_tracked_applications_changed ON tracked_applications;
CREATE TRIGGER workspace_tracked_applications_changed
AFTER INSERT OR UPDATE OF state, receipt_ref OR DELETE ON tracked_applications
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();

DROP TRIGGER IF EXISTS workspace_audit_logs_changed ON security_audit_logs;
CREATE TRIGGER workspace_audit_logs_changed
AFTER INSERT ON security_audit_logs
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();
