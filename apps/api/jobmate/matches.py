import hashlib
import json

from psycopg.types.json import Jsonb

from .models import Preferences
from .quality import evaluate_job_quality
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
    for key in ("tailor_resume", "reuse_answers", "discovery_answer", "career_goal_answer",
                "automation_mode", "timeline", "open_to_relocate", "nationality", "current_salary", "expected_salary"):
        if fingerprint.get(key) == Preferences.model_fields[key].default:
            fingerprint.pop(key, None)
    if not fingerprint.get("location_priorities"):
        fingerprint.pop("location_priorities", None)
    for key in ("min_route_coverage", "blocked_employers", "employment_types",
                "target_stages", "work_authorization_details", "notifications",
                "target_seniorities", "target_categories", "must_have_skills", "avoid_keywords"):
        if fingerprint.get(key) == Preferences.model_fields[key].get_default(call_default_factory=True):
            fingerprint.pop(key, None)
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
    tax_updates = []
    for job in rows[:limit]:
        result = score_job(facts, prefs, job)
        values.append((revision, job["id"], digest, job["signature"], ALGORITHM,
                       result["score"], result["coverage"], Jsonb(result["components"]),
                       Jsonb(result["blockers"]), result["rationale"]))
        tax = result.get("taxonomy") or {}
        if tax.get("category") or tax.get("seniority"):
            tax_updates.append((tax.get("category"), tax.get("seniority"), job["id"]))
    if values:
        with db.cursor() as cursor:
            if tax_updates:
                cursor.executemany(
                    "UPDATE jobs SET category = %s, seniority = %s WHERE id = %s AND (category IS DISTINCT FROM %s OR seniority IS DISTINCT FROM %s)",
                    [(cat, sen, jid, cat, sen) for cat, sen, jid in tax_updates],
                )
            cursor.executemany(
                """INSERT INTO job_matches
                       (profile_revision_id, job_id, preferences_hash, job_signature, algorithm,
                        score, coverage, components, blockers, rationale)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (profile_revision_id, job_id, preferences_hash, algorithm)
                   DO UPDATE SET score = excluded.score, coverage = excluded.coverage,
                     components = excluded.components, blockers = excluded.blockers,
                     rationale = excluded.rationale, job_signature = excluded.job_signature,
                     scored_at = now()""",
                values,
            )
    return {"algorithm": ALGORITHM, "profile_revision": revision, "evaluated": len(values),
            "next_after_id": rows[limit - 1]["id"] if len(rows) > limit else None,
            "last_evaluated_id": rows[min(len(rows), limit) - 1]["id"] if values else None}


def rebuild_unscored(db, owner, inputs, limit: int = 500):
    from .routes_store import rebuild_routes

    revision, facts, prefs, digest = inputs
    rows = db.execute(
        """SELECT job.id, job.title, job.description, job.locations, job.workplace, job.signature
           FROM matchable_jobs AS job
           LEFT JOIN job_matches AS m
             ON m.job_id = job.id AND m.profile_revision_id = %s
            AND m.preferences_hash = %s AND m.algorithm = %s
           WHERE m.job_id IS NULL OR m.job_signature IS DISTINCT FROM job.signature
           ORDER BY job.id LIMIT %s""",
        (revision, digest, ALGORITHM, limit),
    ).fetchall()
    if not rows:
        return 0
    values = []
    tax_updates = []
    for job in rows:
        result = score_job(facts, prefs, job)
        values.append((revision, job["id"], digest, job["signature"], ALGORITHM,
                       result["score"], result["coverage"], Jsonb(result["components"]),
                       Jsonb(result["blockers"]), result["rationale"]))
        tax = result.get("taxonomy") or {}
        if tax.get("category") or tax.get("seniority"):
            tax_updates.append((tax.get("category"), tax.get("seniority"), job["id"]))
    with db.cursor() as cursor:
        if tax_updates:
            cursor.executemany(
                "UPDATE jobs SET category = %s, seniority = %s WHERE id = %s AND (category IS DISTINCT FROM %s OR seniority IS DISTINCT FROM %s)",
                [(cat, sen, jid, cat, sen) for cat, sen, jid in tax_updates],
            )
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
    rebuild_routes(db, owner, inputs, rows[0]["id"] - 1, len(rows), rows[-1]["id"])
    return len(rows)


def profile_facets(db, inputs):
    revision, facts, prefs, digest = inputs
    counts = db.execute(
        """SELECT
               count(*) AS total,
               count(*) FILTER (WHERE COALESCE(scored.components #> '{title,evidence,matched_roles}', '[]'::jsonb) <> '[]'::jsonb) AS preferred,
               count(*) FILTER (WHERE jsonb_array_length(COALESCE(scored.components #> '{skills,evidence,matched_approved}', '[]'::jsonb)) > 0) AS skill_matches,
               count(*) FILTER (WHERE scored.blockers = '[]'::jsonb) AS no_blockers,
               count(*) FILTER (WHERE COALESCE((scored.components #> '{location,evidence,geography_matched}')::text, '') = 'true') AS location_matched,
               count(*) FILTER (WHERE route.strategy IS NOT NULL AND route.strategy <> 'SKIP') AS actionable
           FROM job_matches AS scored
           JOIN matchable_jobs AS job
             ON job.id = scored.job_id AND job.signature = scored.job_signature
           LEFT JOIN job_routes AS route
             ON route.profile_revision_id = scored.profile_revision_id AND route.job_id = scored.job_id
            AND route.preferences_hash = scored.preferences_hash AND route.algorithm = scored.algorithm
            AND route.job_signature = job.signature AND route.strategy_revision = %s
           WHERE scored.profile_revision_id = %s AND scored.preferences_hash = %s AND scored.algorithm = %s
             AND NOT EXISTS (
                 SELECT 1 FROM job_feedback fb
                 JOIN profile_revisions pr ON pr.id = scored.profile_revision_id
                 WHERE fb.owner_id = pr.owner_id AND fb.job_id = job.id AND fb.signal IN ('dismissed', 'not_relevant')
             )""",
        (REVISION, revision, digest, ALGORITHM),
    ).fetchone()

    cat_rows = db.execute(
        """SELECT COALESCE(job.category, 'Engineering / Other') AS category, count(*) AS count
           FROM job_matches AS scored
           JOIN matchable_jobs AS job ON job.id = scored.job_id AND job.signature = scored.job_signature
           WHERE scored.profile_revision_id = %s AND scored.preferences_hash = %s AND scored.algorithm = %s
             AND NOT EXISTS (
                 SELECT 1 FROM job_feedback fb
                 JOIN profile_revisions pr ON pr.id = scored.profile_revision_id
                 WHERE fb.owner_id = pr.owner_id AND fb.job_id = job.id AND fb.signal IN ('dismissed', 'not_relevant')
             )
           GROUP BY 1
           ORDER BY count DESC, 1 ASC""",
        (revision, digest, ALGORITHM),
    ).fetchall()

    sen_rows = db.execute(
        """SELECT COALESCE(job.seniority, 'mid') AS seniority, count(*) AS count
           FROM job_matches AS scored
           JOIN matchable_jobs AS job ON job.id = scored.job_id AND job.signature = scored.job_signature
           WHERE scored.profile_revision_id = %s AND scored.preferences_hash = %s AND scored.algorithm = %s
             AND NOT EXISTS (
                 SELECT 1 FROM job_feedback fb
                 JOIN profile_revisions pr ON pr.id = scored.profile_revision_id
                 WHERE fb.owner_id = pr.owner_id AND fb.job_id = job.id AND fb.signal IN ('dismissed', 'not_relevant')
             )
           GROUP BY 1
           ORDER BY count DESC, 1 ASC""",
        (revision, digest, ALGORITHM),
    ).fetchall()

    skill_rows = db.execute(
        """SELECT skill, count(*) AS count
           FROM job_matches AS scored
           JOIN matchable_jobs AS job
             ON job.id = scored.job_id AND job.signature = scored.job_signature,
           LATERAL jsonb_array_elements_text(COALESCE(scored.components #> '{skills,evidence,matched_approved}', '[]'::jsonb)) AS skill
           WHERE scored.profile_revision_id = %s AND scored.preferences_hash = %s AND scored.algorithm = %s
           GROUP BY skill
           ORDER BY count DESC, skill ASC
           LIMIT 18""",
        (revision, digest, ALGORITHM),
    ).fetchall()

    approved_skills = [f["value"] for f in facts if f["kind"] == "skill"]
    return {
        "counts": counts,
        "categories": cat_rows,
        "seniorities": sen_rows,
        "skills": skill_rows,
        "approved_skill_count": len(approved_skills),
        "locations": prefs.get("locations", []),
        "work_modes": prefs.get("work_modes", []),
        "min_match_score": prefs.get("min_match_score", 75),
        "intent": {
            "target_seniorities": prefs.get("target_seniorities", []),
            "target_categories": prefs.get("target_categories", []),
            "must_have_skills": prefs.get("must_have_skills", []),
            "avoid_keywords": prefs.get("avoid_keywords", []),
            "blocked_employers": prefs.get("blocked_employers", []),
        },
    }


def rankings(
    db,
    inputs,
    limit,
    offset,
    job_id=None,
    *,
    preferred=False,
    role=None,
    skill=None,
    category=None,
    seniority=None,
    show_dismissed=False,
    location_fit=None,
    strategy=None,
    min_score=None,
    sort="fit",
    query="",
):
    revision, _, _, digest = inputs
    order_clause = {
        "skills": "jsonb_array_length(matched_skills) DESC, (matched_roles <> '[]'::jsonb) DESC, score DESC NULLS LAST, job_id",
        "recent": "first_seen_at DESC, score DESC NULLS LAST, job_id",
    }.get(
        sort,
        "(feedback_signal = 'interested') DESC NULLS LAST, "
        "(blockers = '[]'::jsonb) DESC, "
        "(matched_roles <> '[]'::jsonb) DESC, (location_matched) DESC, "
        "(jsonb_array_length(matched_skills) >= 2) DESC, "
        "(components #>> '{location,evidence,priority}')::int ASC NULLS LAST, "
        "score DESC NULLS LAST, jsonb_array_length(matched_skills) DESC, coverage DESC, job_id",
    )

    rows = db.execute(
        f"""WITH ranked AS (
           SELECT job.id AS job_id, job.company, job.title, job.apply_url, job.locations, job.workplace,
                  job.ats_type, job.first_seen_at,
                  COALESCE(job.category, 'Engineering / Other') AS category,
                  COALESCE(job.seniority, 'mid') AS seniority,
                  fb.signal AS feedback_signal,
                  fb.reason AS feedback_reason,
                  (SELECT max(source_timestamp) FROM job_observations o
                   WHERE o.job_id = job.id AND o.expired_at IS NULL) AS source_timestamp,
                  job.description AS description_excerpt,
                  scored.score, scored.coverage, scored.components, scored.blockers, scored.rationale,
                  scored.scored_at,
                  COALESCE(scored.components #> '{{title,evidence,matched_roles}}', '[]'::jsonb) AS matched_roles,
                  COALESCE(scored.components #> '{{skills,evidence,matched_approved}}', '[]'::jsonb) AS matched_skills,
                  COALESCE(scored.components #> '{{skills,evidence,mentioned_without_approval}}', '[]'::jsonb) AS missing_skills,
                  (COALESCE((scored.components #> '{{location,evidence,geography_matched}}')::text, '') = 'true') AS location_matched,
                  CASE WHEN route.job_id IS NOT NULL THEN jsonb_build_object(
                      'strategy', route.strategy, 'channel', route.channel, 'reason', route.reason,
                      'evidence', route.evidence, 'destination', route.destination, 'fallback', route.fallback,
                      'strategy_revision', route.strategy_revision, 'decided_at', route.decided_at)
                  END AS route,
                  route.strategy AS route_strategy,
                  (SELECT count(*) FROM job_route_evidence e
                   WHERE e.owner_id = (SELECT owner_id FROM profile_revisions WHERE id = %s)
                     AND e.job_id = job.id
                     AND e.kind IN ('referrer', 'recruiter')
                     AND e.revoked_at IS NULL
                     AND e.verified_at >= now() - interval '21 days') AS referrer_count
           FROM job_matches AS scored JOIN matchable_jobs AS job
             ON job.id = scored.job_id AND job.signature = scored.job_signature
           LEFT JOIN profile_revisions pr ON pr.id = scored.profile_revision_id
           LEFT JOIN job_feedback fb ON fb.owner_id = pr.owner_id AND fb.job_id = job.id
           LEFT JOIN job_routes AS route
             ON route.profile_revision_id = scored.profile_revision_id AND route.job_id = scored.job_id
             AND route.preferences_hash = scored.preferences_hash AND route.algorithm = scored.algorithm
             AND route.job_signature = job.signature AND route.strategy_revision = %s
           WHERE scored.profile_revision_id = %s AND scored.preferences_hash = %s
             AND scored.algorithm = %s AND (%s::bigint IS NULL OR scored.job_id = %s)
             AND (%s = '' OR strpos(lower(concat_ws(' ', job.title, job.company, job.workplace,
                  COALESCE(job.category, ''), COALESCE(job.seniority, ''), array_to_string(job.locations, ' '))), lower(%s)) > 0)
           )
           SELECT * FROM ranked
           WHERE (NOT %s OR matched_roles <> '[]'::jsonb)
             AND (%s OR COALESCE(feedback_signal, '') NOT IN ('dismissed', 'not_relevant'))
             AND (%s::text IS NULL OR matched_roles ? %s)
             AND (%s::text IS NULL OR matched_skills ? %s)
             AND (%s::text IS NULL OR %s = 'all' OR category = %s)
             AND (%s::text IS NULL OR %s = 'all' OR seniority = %s)
             AND (%s::text IS NULL OR %s = 'all'
                  OR (%s = 'matched' AND location_matched)
                  OR (%s = 'no_blockers' AND blockers = '[]'::jsonb)
                  OR (%s = 'resume_skills' AND jsonb_array_length(matched_skills) > 0))
             AND (%s::text IS NULL OR %s = 'all'
                  OR (%s = 'actionable' AND route_strategy IS NOT NULL AND route_strategy <> 'SKIP')
                  OR route_strategy = %s)
             AND (%s::int IS NULL OR COALESCE(score, 0) >= %s)
           ORDER BY {order_clause}
           LIMIT %s OFFSET %s""",
        (
            revision,
            REVISION,
            revision,
            digest,
            ALGORITHM,
            job_id,
            job_id,
            query,
            query,
            preferred,
            show_dismissed,
            role,
            role,
            skill,
            skill,
            category,
            category,
            category,
            seniority,
            seniority,
            seniority,
            location_fit,
            location_fit,
            location_fit,
            location_fit,
            location_fit,
            strategy,
            strategy,
            strategy,
            strategy,
            min_score,
            min_score,
            limit,
            offset,
        ),
    ).fetchall()
    for row in rows:
        desc = (row.pop("description_excerpt", "") or "")[:2500]
        ref_count = int(row.pop("referrer_count", 0) or 0)
        row["quality"] = evaluate_job_quality(
            company=row["company"],
            title=row["title"],
            description=desc,
            ats_type=row.get("ats_type") or "",
            locations=row.get("locations") or (),
            workplace=row.get("workplace"),
            first_seen_at=row.get("first_seen_at"),
            source_timestamp=row.get("source_timestamp"),
            components=row.get("components"),
            referrer_count=ref_count,
        )
    return rows
