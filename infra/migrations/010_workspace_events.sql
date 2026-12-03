CREATE FUNCTION notify_workspace_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_notify('jobmate_workspace', '');
    RETURN NULL;
END;
$$;

CREATE TRIGGER workspace_job_changed
AFTER INSERT OR DELETE ON jobs
FOR EACH ROW EXECUTE FUNCTION notify_workspace_change();

CREATE TRIGGER workspace_job_details_changed
AFTER UPDATE OF title, company ON jobs
FOR EACH ROW WHEN (OLD.title IS DISTINCT FROM NEW.title OR OLD.company IS DISTINCT FROM NEW.company)
EXECUTE FUNCTION notify_workspace_change();

CREATE TRIGGER workspace_observation_changed
AFTER INSERT OR DELETE ON job_observations
FOR EACH ROW EXECUTE FUNCTION notify_workspace_change();

CREATE TRIGGER workspace_observation_status_changed
AFTER UPDATE OF expired_at, job_id ON job_observations
FOR EACH ROW WHEN (OLD.expired_at IS DISTINCT FROM NEW.expired_at OR OLD.job_id IS DISTINCT FROM NEW.job_id)
EXECUTE FUNCTION notify_workspace_change();

CREATE TRIGGER workspace_preview_changed
AFTER INSERT OR UPDATE OF state OR DELETE ON application_dry_runs
FOR EACH ROW EXECUTE FUNCTION notify_workspace_change();

CREATE TRIGGER workspace_application_changed
AFTER INSERT OR DELETE ON application_tracking_events
FOR EACH ROW EXECUTE FUNCTION notify_workspace_change();
