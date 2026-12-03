import os
from pathlib import Path

import psycopg
from psycopg.rows import dict_row


def connect():
    # libpq reads PGHOST, PGPORT, PGDATABASE, PGUSER and PGPASSWORD.
    return psycopg.connect(connect_timeout=5, row_factory=dict_row)


def migrate():
    directory = Path(os.environ.get("JOBMATE_MIGRATIONS", "/app/migrations"))
    migrations = sorted(directory.glob("*.sql"))
    if not migrations:
        raise RuntimeError("No database migrations found")
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(713981041)")
        db.execute("CREATE TABLE IF NOT EXISTS schema_migrations (filename text PRIMARY KEY)")
        for migration in migrations:
            present = db.execute(
                "SELECT 1 FROM schema_migrations WHERE filename = %s", (migration.name,)
            ).fetchone()
            if not present:
                db.execute(migration.read_text(encoding="utf-8"), prepare=False)
                db.execute("INSERT INTO schema_migrations VALUES (%s)", (migration.name,))
