from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import logging
import os
from pathlib import Path
import time
from urllib.error import HTTPError, URLError

import psycopg
from psycopg.rows import dict_row
from redis import Redis
from redis.exceptions import RedisError

from .sources import Board, InvalidFeed, fetch, grouping_key

SCHEDULE = "jobmate:boards:due"
REFRESH = 6 * 3600
MIN_SPACING = 5
LOG = logging.getLogger("jobmate.ingestion")


def connect(**options):
    return psycopg.connect(row_factory=dict_row, connect_timeout=5, **options)


def board_catalog():
    path = Path(os.environ.get("JOBMATE_BOARD_CATALOG", "/app/job-boards.json"))
    boards = [Board(**row) for row in json.loads(path.read_text(encoding="utf-8"))]
    result = {board.key: board for board in boards}
    if not boards or len(result) != len(boards):
        raise ValueError("Board catalog must be nonempty and unique")
    return result


def status(board):
    with connect() as db:
        return db.execute("SELECT * FROM ingestion_status WHERE source = %s AND board = %s",
                          (board.source, board.board)).fetchone()


def save_snapshot(board, postings):
    with connect() as db:
        for item in postings:
            row = db.execute(
                """INSERT INTO jobs (apply_url, company, title, company_title_hash, locations,
                                     workplace, description, ats_type)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (apply_url) DO UPDATE SET title = excluded.title,
                    company = excluded.company, company_title_hash = excluded.company_title_hash,
                    locations = excluded.locations, workplace = excluded.workplace,
                    description = excluded.description, last_seen_at = now()
                   RETURNING id""",
                (item.apply_url, board.company, item.title, grouping_key(board.company, item.title),
                 list(item.locations), item.workplace, item.description, board.source),
            ).fetchone()
            db.execute(
                """INSERT INTO job_observations
                       (source, board, external_id, job_id, listing_url, source_timestamp, source_timestamp_kind)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (source, board, external_id) DO UPDATE SET job_id = excluded.job_id,
                    listing_url = excluded.listing_url, last_seen_at = now(), missed_snapshots = 0,
                    expired_at = NULL,
                    source_timestamp = coalesce(excluded.source_timestamp, job_observations.source_timestamp),
                    source_timestamp_kind = coalesce(excluded.source_timestamp_kind, job_observations.source_timestamp_kind)
                """,
                (board.source, board.board, item.external_id, row["id"], item.listing_url,
                 item.timestamp, item.timestamp_kind),
            )
        db.execute(
            """UPDATE job_observations
               SET missed_snapshots = missed_snapshots + 1,
                   expired_at = CASE WHEN missed_snapshots >= 1 THEN now() ELSE NULL END
               WHERE source = %s AND board = %s AND expired_at IS NULL
                 AND NOT (external_id = ANY(%s::text[]))""",
            (board.source, board.board, [item.external_id for item in postings]),
        )
        db.execute(
            """INSERT INTO ingestion_status
                   (source, board, last_attempt_at, last_success_at, observed_count)
               VALUES (%s, %s, now(), now(), %s)
               ON CONFLICT (source, board) DO UPDATE SET last_attempt_at = now(),
                   last_success_at = now(), failures = 0, observed_count = excluded.observed_count,
                   error_category = NULL""",
            (board.source, board.board, len(postings)),
        )


def save_failure(board, error):
    with connect() as db:
        return db.execute(
            """INSERT INTO ingestion_status (source, board, last_attempt_at, failures, error_category)
               VALUES (%s, %s, now(), 1, %s)
               ON CONFLICT (source, board) DO UPDATE SET last_attempt_at = now(),
                   failures = ingestion_status.failures + 1, error_category = excluded.error_category
               RETURNING failures""",
            (board.source, board.board, error),
        ).fetchone()["failures"]


def backoff_delay(error, failures):
    exponential = min(3600, 60 * 2 ** min(failures - 1, 6))
    if not isinstance(error, HTTPError):
        return exponential
    if error.code in {401, 403, 404, 410}:
        return REFRESH
    value = error.headers.get("Retry-After", "").strip()
    if not value:
        return exponential
    try:
        seconds = int(value) if value.isdecimal() else (
            parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()
        return max(exponential, seconds)
    except (TypeError, ValueError, OverflowError):
        return exponential


def poll(board, contact, proxy):
    previous = status(board)
    if previous and previous["failures"] == 0 and previous["last_success_at"]:
        elapsed = (datetime.now(timezone.utc) - previous["last_success_at"]).total_seconds()
        if elapsed < REFRESH:
            return REFRESH - elapsed
    try:
        postings = fetch(board, contact, proxy)
    except (HTTPError, URLError, TimeoutError, InvalidFeed) as error:
        category = f"http_{error.code}" if isinstance(error, HTTPError) else type(error).__name__
        failures = save_failure(board, category)
        delay = backoff_delay(error, failures)
        LOG.warning("%s failed (%s), retry in %s seconds", board.key, category, round(delay))
        return delay
    save_snapshot(board, postings)
    LOG.info("%s observed %s jobs", board.key, len(postings))
    return REFRESH


def run():
    boards = board_catalog()
    contact = os.environ.get("JOBMATE_INGESTION_CONTACT", "").strip()
    if any(not 32 <= ord(char) < 127 for char in contact):
        raise ValueError("The optional ingestion contact must contain only printable ASCII")
    proxy = os.environ.get("JOBMATE_HTTPS_PROXY")
    redis = Redis.from_url(os.environ["REDIS_URL"], decode_responses=True,
                           socket_timeout=5, socket_connect_timeout=5)
    with connect(autocommit=True) as lock:
        if not lock.execute("SELECT pg_try_advisory_lock(713981042) AS acquired").fetchone()["acquired"]:
            raise RuntimeError("An ingestion worker is already active")
        for key in redis.zrange(SCHEDULE, 0, -1):
            if key not in boards:
                redis.zrem(SCHEDULE, key)
        redis.zadd(SCHEDULE, {key: time.time() for key in boards}, nx=True)
        while True:
            lock.execute("SELECT 1")
            ready = redis.zrangebyscore(SCHEDULE, "-inf", time.time(), start=0, num=1)
            if not ready:
                time.sleep(MIN_SPACING)
                continue
            board = boards[ready[0]]
            delay = poll(board, contact, proxy)
            redis.zadd(SCHEDULE, {board.key: time.time() + delay})
            time.sleep(MIN_SPACING)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        run()
    except (psycopg.Error, RedisError) as error:
        LOG.error("Ingestion stopped because storage is unavailable (%s)", type(error).__name__)
        raise SystemExit(1) from None
