import hashlib
import json

from psycopg.types.json import Jsonb

from .models import Preferences
from .routing import REVISION
from .scoring import ALGORITHM, score_job


def current_inputs(db, owner):
    row = db.execute(
        """SELECT profile.id, profile.facts, prefs.settings
           FROM profile_revisions AS profile
           LEFT JOIN preferences AS prefs ON prefs.owner_id = profile.owner_id
           WHERE profile.owner_id = %s ORDER BY profile.id DESC LIMIT 1""",
        (owner,),
    ).fetchone()
    if not row or not row["facts"]:
        return None
    prefs = Preferences.model_validate(row["settings"] or {}).model_dump(mode="json")
    fingerprint = dict(prefs)
    fingerprint.pop("outreach_tone", None)
    for key in ("tailor_resume", "reuse_answers", "discovery_answer", "career_goal_answer"):
        if fingerprint[key] == Preferences.model_fields[key].default:
            del fingerprint[key]
    if not fingerprint["location_priorities"]:
        del fingerprint["location_priorities"]
    for key in ("min_route_coverage", "blocked_employers"):
        if fingerprint[key] == Preferences.model_fields[key].get_default(call_default_factory=True):
            del fingerprint[key]
    digest = hashlib.sha256(json.dumps(fingerprint, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return row["id"], row["facts"], prefs, digest


def rebuild(db, inputs, after_id, limit):
    revision, facts, prefs, digest = inputs
    rows = db.execute(
        """SELECT id, title, description, locations, workplace, signature
           FROM matchable_jobs WHERE id > %s ORDER BY id LIMIT %s""",
        (after_id, limit + 1),
    ).fetchall()
    values = []
    for job in rows[:limit]:
        result = score_job(facts, prefs, job)
        values.append((revision, job["id"], digest, job["signature"], ALGORITHM,
                       result["score"], result["coverage"], Jsonb(result["components"]),
                       Jsonb(result["blockers"]), result["rationale"]))
    if values:
        with db.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO job_matches
                       (profile_revision_id, job_id, preferences_hash, job_signature, algorithm,
                        score, coverage, components, blockers, rationale)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (profile_revision_id, job_id, preferences_hash, algorithm)
                   DO UPDATE SET score = excluded.score, coverage = excluded.coverage,
                     components = excluded.components, blockers = excluded.blockers,
                     rationale = excluded.rationale, job_signature = excluded.job_signature,
                     scored_at = now()
                   WHERE job_matches.job_signature IS DISTINCT FROM excluded.job_signature""",
                values,
            )
    return {"algorithm": ALGORITHM, "profile_revision": revision, "evaluated": len(values),
            "next_after_id": rows[limit - 1]["id"] if len(rows) > limit else None,
            "last_evaluated_id": rows[min(len(rows), limit) - 1]["id"] if values else None}


def rankings(db, inputs, limit, offset, job_id=None, *, preferred=False, role=None, query=""):
    revision, _, _, digest = inputs
    return db.execute(
        """WITH ranked AS (
           SELECT job.id AS job_id, job.company, job.title, job.apply_url, job.locations, job.workplace,
                  scored.score, scored.coverage, scored.components, scored.blockers, scored.rationale,
                  scored.scored_at,
                  COALESCE(scored.components #> '{title,evidence,matched_roles}', '[]'::jsonb) AS matched_roles,
                  CASE WHEN route.job_id IS NOT NULL THEN jsonb_build_object(
                      'strategy', route.strategy, 'channel', route.channel, 'reason', route.reason,
                      'evidence', route.evidence, 'destination', route.destination, 'fallback', route.fallback,
                      'strategy_revision', route.strategy_revision, 'decided_at', route.decided_at)
                  END AS route
           FROM job_matches AS scored JOIN matchable_jobs AS job
             ON job.id = scored.job_id AND job.signature = scored.job_signature
           LEFT JOIN job_routes AS route
             ON route.profile_revision_id = scored.profile_revision_id AND route.job_id = scored.job_id
             AND route.preferences_hash = scored.preferences_hash AND route.algorithm = scored.algorithm
             AND route.job_signature = job.signature AND route.strategy_revision = %s
           WHERE scored.profile_revision_id = %s AND scored.preferences_hash = %s
             AND scored.algorithm = %s AND (%s::bigint IS NULL OR scored.job_id = %s)
             AND (%s = '' OR strpos(lower(concat_ws(' ', job.title, job.company, job.workplace,
                  array_to_string(job.locations, ' '))), lower(%s)) > 0)
           )
           SELECT * FROM ranked
           WHERE (NOT %s OR matched_roles <> '[]'::jsonb)
             AND (%s::text IS NULL OR matched_roles ? %s)
           ORDER BY (matched_roles <> '[]'::jsonb) DESC,
                    (components #>> '{location,evidence,priority}')::int ASC NULLS LAST,
                    score DESC NULLS LAST, coverage DESC, job_id
           LIMIT %s OFFSET %s""",
        (REVISION, revision, digest, ALGORITHM, job_id, job_id, query, query,
         preferred, role, role, limit, offset),
    ).fetchall()
