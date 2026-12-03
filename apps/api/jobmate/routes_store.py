from collections import defaultdict

from psycopg.types.json import Jsonb

from .routing import REVISION, decide
from .scoring import ALGORITHM

BUDGET_TIMEZONE = "Asia/Kolkata"


def rebuild_routes(db, owner, inputs, after_id, limit, through_id=None):
    revision, _, preferences, digest = inputs
    rows = db.execute(
        """SELECT job.id, job.company, job.apply_url, job.ats_type, scored.score, scored.coverage,
                  scored.blockers, scored.job_signature, live.id IS NOT NULL AS active,
                  stamp.source_timestamp, stamp.source_timestamp_kind,
                  EXISTS (
                      SELECT 1 FROM job_action_receipts AS receipt
                      JOIN jobs AS applied ON applied.id = receipt.job_id
                      WHERE receipt.owner_id = %s AND receipt.action = 'application'
                        AND applied.company_title_hash = job.company_title_hash
                  ) OR EXISTS (
                      SELECT 1 FROM tracked_applications AS tracked
                      WHERE tracked.owner_id = %s AND tracked.receipt_ref IS NOT NULL
                        AND tracked.company_title_hash = job.company_title_hash
                  ) AS already_applied
           FROM job_matches AS scored
           JOIN jobs AS job ON job.id = scored.job_id
           LEFT JOIN matchable_jobs AS live ON live.id = job.id
           LEFT JOIN LATERAL (
               SELECT source_timestamp, source_timestamp_kind FROM job_observations
               WHERE job_id = job.id AND expired_at IS NULL AND source_timestamp IS NOT NULL
               ORDER BY CASE source_timestamp_kind
                   WHEN 'first_published' THEN 0 WHEN 'last_published' THEN 1 ELSE 2 END,
                   source_timestamp DESC LIMIT 1
           ) AS stamp ON true
           WHERE scored.profile_revision_id = %s AND scored.preferences_hash = %s AND scored.algorithm = %s
               AND (live.id IS NULL OR live.signature = scored.job_signature)
               AND job.id > %s AND job.id <= COALESCE(%s::bigint, job.id)
           ORDER BY job.id LIMIT %s""",
        (owner, owner, revision, digest, ALGORITHM, after_id, through_id, limit + 1),
    ).fetchall()
    if not rows:
        return {"evaluated": 0, "next_after_id": None, "strategy_revision": REVISION}

    page = rows[:limit]
    contacts = defaultdict(list)
    records = db.execute(
        """SELECT job_id, kind, channel, destination FROM job_route_evidence
           WHERE owner_id = %s AND job_id = ANY(%s::bigint[])
               AND revoked_at IS NULL AND verified_at <= now()""",
        (owner, [job["id"] for job in page]),
    ).fetchall()
    for evidence in records:
        contacts[evidence["job_id"]].append(evidence)
    counts = db.execute(
        """WITH local_day AS (
               SELECT date_trunc('day', now() AT TIME ZONE %s) AS day
           )
           SELECT channel, action, count(*) AS count
           FROM job_action_receipts CROSS JOIN local_day
           WHERE owner_id = %s AND occurred_at >= (day AT TIME ZONE %s)
               AND occurred_at < ((day + interval '1 day') AT TIME ZONE %s)
           GROUP BY channel, action""",
        (BUDGET_TIMEZONE, owner, BUDGET_TIMEZONE, BUDGET_TIMEZONE),
    ).fetchall()
    usage = {(row["channel"], row["action"]): row["count"] for row in counts}
    clock = db.execute("SELECT now() AS timestamp, (now() AT TIME ZONE %s)::date AS local_day",
                       (BUDGET_TIMEZONE,)).fetchone()
    values = []
    for job in page:
        result = decide(job, preferences, contacts[job["id"]], usage, job["already_applied"], clock["timestamp"])
        result["evidence"]["budget_timezone"] = BUDGET_TIMEZONE
        result["evidence"]["budget_day"] = clock["local_day"].isoformat()
        values.append((revision, job["id"], digest, ALGORITHM, REVISION,
                       job["job_signature"], result["strategy"], result["channel"], result["reason"],
                       Jsonb(result["evidence"]), result["destination"],
                       Jsonb(result["fallback"]) if result["fallback"] else None))
    with db.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO job_routes
                   (profile_revision_id, job_id, preferences_hash, algorithm, strategy_revision,
                    job_signature, strategy, channel, reason, evidence, destination, fallback)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (profile_revision_id, job_id, preferences_hash, algorithm, strategy_revision)
               DO UPDATE SET job_signature = excluded.job_signature, strategy = excluded.strategy,
                   channel = excluded.channel, reason = excluded.reason, evidence = excluded.evidence,
                   destination = excluded.destination, fallback = excluded.fallback, decided_at = now()""",
            values,
        )
    return {"evaluated": len(page), "next_after_id": page[-1]["id"] if len(rows) > limit else None,
            "strategy_revision": REVISION}
