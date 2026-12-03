from __future__ import annotations

import logging
import time
from typing import TypedDict
from urllib.error import URLError
from uuid import uuid4

from langgraph.graph import END, START, StateGraph
import psycopg
from psycopg.types.json import Jsonb

from jobmate.db import connect
from jobmate.dry_run_plan import propose, resume_draft
from jobmate.matches import current_inputs
from jobmate.scoring import ALGORITHM
from .dry_run_forms import fetch_fields, render_review

LOG = logging.getLogger("jobmate.dry-run")


class State(TypedDict, total=False):
    ats_type: str
    destination: str
    facts: list
    matched_skills: list
    preferences: dict
    draft: dict
    fields: list
    images: dict


def tailor(state):
    skills = state["matched_skills"] if state["preferences"].get("tailor_resume", True) else []
    return {"draft": resume_draft(state["facts"], skills)}


def inspect(state):
    fields = fetch_fields(state["ats_type"], state["destination"])
    return {"fields": propose(fields, state["facts"], state["preferences"])}


def preview(state):
    return {"images": render_review(state["fields"])}


def build_workflow():
    workflow = StateGraph(State)
    workflow.add_node("tailor", tailor)
    workflow.add_node("inspect", inspect)
    workflow.add_node("preview", preview)
    workflow.add_edge(START, "tailor")
    workflow.add_edge("tailor", "inspect")
    workflow.add_edge("inspect", "preview")
    workflow.add_edge("preview", END)
    return workflow.compile()


def claim():
    lease = uuid4()
    with connect() as db:
        # The local workspace has one owner. Hold the row lock through the claim so
        # a pause and a claim take effect in a definite order.
        control = db.execute(
            "SELECT previews_paused FROM owner WHERE id = 1 FOR SHARE",
        ).fetchone()
        if control is None or control["previews_paused"]:
            return None
        return db.execute(
            """WITH pending AS (
                   SELECT id FROM application_dry_runs
                   WHERE state = 'queued' OR (state = 'inspecting' AND lease_expires_at <= now())
                   ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1
               )
               UPDATE application_dry_runs AS run SET state = 'inspecting', lease_token = %s,
                   lease_expires_at = now() + interval '5 minutes', updated_at = now(),
                   audit = audit || jsonb_build_array(jsonb_build_object('event','inspecting','at',now()))
               FROM pending WHERE run.id = pending.id RETURNING run.*""", (lease,),
        ).fetchone()


def inputs_for(run):
    with connect() as db:
        current = current_inputs(db, run["owner_id"])
        if current is None or current[0] != run["profile_revision_id"] or current[3] != run["preferences_hash"]:
            raise ValueError("The approved profile or preferences changed before inspection.")
        scored = db.execute(
            """SELECT scored.components FROM matchable_jobs AS job
               JOIN job_matches AS scored ON scored.job_id = job.id AND scored.job_signature = job.signature
               WHERE job.id = %s AND job.signature = %s AND scored.profile_revision_id = %s
                   AND scored.preferences_hash = %s AND scored.algorithm = %s""",
            (run["job_id"], run["job_signature"], current[0], current[3], ALGORITHM),
        ).fetchone()
        if not scored:
            raise ValueError("The employer posting changed or closed before inspection.")
    return {"facts": current[1], "preferences": current[2], "matched_skills": scored["components"]["skills"]["evidence"]["matched_approved"],
            "ats_type": run["ats_type"], "destination": run["destination"]}


def finish(run, result=None, reason=None):
    state = "needs_approval" if result else "failed"
    answers = {field["id"]: field["proposal"] for field in result["fields"] if field["proposal"]} if result else None
    with connect() as db:
        updated = db.execute(
            """UPDATE application_dry_runs SET state = %s, reason = %s,
                   draft = %s, fields = %s, answers = %s, review_version = review_version + 1,
                   updated_at = now(), lease_token = NULL, lease_expires_at = NULL,
                   audit = audit || jsonb_build_array(jsonb_build_object('event', %s::text, 'at', now()))
               WHERE id = %s AND state = 'inspecting' AND lease_token = %s""",
            (state, reason, Jsonb(result["draft"]) if result else None,
             Jsonb(result["fields"]) if result else None, Jsonb(answers) if result else None,
             state, run["id"], run["lease_token"]),
        )
        if updated.rowcount and result:
            with db.cursor() as cursor:
                cursor.executemany(
                    """INSERT INTO dry_run_artifacts (run_id, kind, image) VALUES (%s, %s, %s)
                       ON CONFLICT (run_id, kind) DO UPDATE SET image = excluded.image""",
                    [(run["id"], kind, image) for kind, image in result["images"].items()],
                )


def main():
    logging.basicConfig(level=logging.INFO)
    workflow = build_workflow()
    while True:
        run = claim()
        if run is None:
            time.sleep(3)
            continue
        try:
            result = workflow.invoke(inputs_for(run))
        except (URLError, TimeoutError):
            finish(run, reason="The employer form could not be reached for read-only inspection.")
        except ValueError as exc:
            finish(run, reason=str(exc))
        except psycopg.Error:
            raise
        except Exception:
            LOG.warning("Dry run %s could not finish", run["id"])
            finish(run, reason="The offline preview could not be generated. Retry after checking the worker.")
        else:
            finish(run, result=result)
            LOG.info("Dry run %s ready for review", run["id"])


if __name__ == "__main__":
    main()
