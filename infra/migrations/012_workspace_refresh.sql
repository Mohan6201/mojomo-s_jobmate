CREATE TRIGGER workspace_scores_changed
AFTER INSERT OR UPDATE OR DELETE ON job_matches
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();

CREATE TRIGGER workspace_preferences_changed
AFTER INSERT OR UPDATE OR DELETE ON preferences
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();

CREATE TRIGGER workspace_profile_changed
AFTER INSERT OR DELETE ON profile_revisions
FOR EACH STATEMENT EXECUTE FUNCTION notify_workspace_change();

CREATE TRIGGER workspace_listing_evidence_changed
AFTER UPDATE OF locations, workplace, description ON jobs
FOR EACH ROW WHEN (OLD.locations IS DISTINCT FROM NEW.locations OR
                   OLD.workplace IS DISTINCT FROM NEW.workplace OR
                   OLD.description IS DISTINCT FROM NEW.description)
EXECUTE FUNCTION notify_workspace_change();
