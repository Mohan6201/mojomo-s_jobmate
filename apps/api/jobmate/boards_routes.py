from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import Field, StringConstraints

from .auth import require_owner, require_same_origin
from .db import connect
from .models import StrictModel
from .role_intelligence import CURATED_BOARD_PACKS, recommended_packs_for_user

router = APIRouter(prefix="/api/boards", tags=["Job boards"])
Owner = Annotated[int, Depends(require_owner)]
MUTATION = [Depends(require_same_origin)]
BoardId = Annotated[int, Path(ge=1)]


class BoardCreate(StrictModel):
    source: Literal[
        "greenhouse",
        "lever",
        "ashby",
        "workday",
        "smartrecruiters",
        "recruitee",
        "remotive",
        "workable",
        "pinpoint",
        "rippling",
        "himalayas",
        "jobicy",
        "weworkremotely",
    ]
    board: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[a-zA-Z0-9_.:|/-]{1,200}$")]
    company: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    poll_interval_seconds: int = Field(600, ge=120, le=86400)


class BoardPatch(StrictModel):
    enabled: bool | None = Field(default=None, strict=True)
    poll_interval_seconds: int | None = Field(default=None, ge=120, le=86400)


class PackApplyIn(StrictModel):
    pack_id: Literal[
        "chennai_india_devops",
        "india_mncs_gcc",
        "remote_feeds_pack",
        "cloud_devops",
        "fullstack_product",
        "ai_data",
        "security_qa",
    ]


@router.get("/recommended")
def recommended_boards(owner: Owner):
    with connect() as db:
        pref_row = db.execute("SELECT settings FROM preferences WHERE owner_id = %s", (owner,)).fetchone()
        prefs = (pref_row or {}).get("settings") or {}
        rev_row = db.execute(
            "SELECT facts FROM profile_revisions WHERE owner_id = %s ORDER BY id DESC LIMIT 1",
            (owner,),
        ).fetchone()
        facts = (rev_row or {}).get("facts") or []
        details = db.execute("SELECT headline FROM profile_details WHERE owner_id = %s", (owner,)).fetchone() or {}
        existing = {
            (r["source"], r["board"])
            for r in db.execute("SELECT source, board FROM job_boards").fetchall()
        }
    skills = [f["value"] for f in facts if f.get("kind") == "skill"]
    rec = recommended_packs_for_user(prefs.get("target_roles"), details.get("headline", ""), skills)
    for pack in rec["packs"]:
        pack["added_count"] = sum(1 for b in pack["boards"] if (b["source"], b["board"]) in existing)
        pack["total_count"] = len(pack["boards"])
    return rec


@router.post("/apply-pack", dependencies=MUTATION)
def apply_board_pack(_owner: Owner, data: PackApplyIn):
    pack = CURATED_BOARD_PACKS.get(data.pack_id)
    if not pack:
        raise HTTPException(404, "Board pack not found")
    added = 0
    with connect() as db:
        for b in pack["boards"]:
            row = db.execute(
                """INSERT INTO job_boards (source, board, company, poll_interval_seconds)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT (source, board) DO NOTHING
                   RETURNING id""",
                (b["source"], b["board"], b["company"], b["poll_interval_seconds"]),
            ).fetchone()
            if row:
                added += 1
        db.execute("SELECT pg_notify('jobmate_boards_sync', 'all')")
    return {"pack_id": data.pack_id, "added": added, "total": len(pack["boards"])}


@router.get("")
def list_boards(_owner: Owner):
    with connect() as db:
        rows = db.execute(
            """SELECT b.id, b.source, b.board, b.company, b.enabled, b.poll_interval_seconds, b.created_at,
                      s.last_attempt_at, s.last_success_at, COALESCE(s.failures, 0) AS failures,
                      COALESCE(s.observed_count, 0) AS observed_count, s.error_category,
                      (SELECT count(*) FROM job_observations AS o
                       WHERE o.source = b.source AND o.board = b.board AND o.expired_at IS NULL) AS active_jobs
               FROM job_boards AS b
               LEFT JOIN ingestion_status AS s ON s.source = b.source AND s.board = b.board
               ORDER BY b.source, b.company, b.board"""
        ).fetchall()
    return {"boards": rows}


@router.post("", dependencies=MUTATION, status_code=201)
def add_board(_owner: Owner, data: BoardCreate):
    with connect() as db:
        row = db.execute(
            """INSERT INTO job_boards (source, board, company, poll_interval_seconds)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (source, board) DO NOTHING
               RETURNING id, source, board, company, enabled, poll_interval_seconds, created_at""",
            (data.source, data.board, data.company, data.poll_interval_seconds),
        ).fetchone()
        if not row:
            raise HTTPException(409, "This job board is already configured")
        db.execute("SELECT pg_notify('jobmate_boards_sync', %s)", (f"{data.source}:{data.board}",))
    return row


@router.patch("/{board_id}", dependencies=MUTATION)
def update_board(_owner: Owner, board_id: BoardId, patch: BoardPatch):
    with connect() as db:
        existing = db.execute("SELECT enabled, poll_interval_seconds FROM job_boards WHERE id = %s", (board_id,)).fetchone()
        if not existing:
            raise HTTPException(404, "Job board not found")
        next_enabled = existing["enabled"] if patch.enabled is None else patch.enabled
        next_interval = existing["poll_interval_seconds"] if patch.poll_interval_seconds is None else patch.poll_interval_seconds
        row = db.execute(
            """UPDATE job_boards SET enabled = %s, poll_interval_seconds = %s WHERE id = %s
               RETURNING id, source, board, company, enabled, poll_interval_seconds, created_at""",
            (next_enabled, next_interval, board_id),
        ).fetchone()
        if next_enabled:
            db.execute("SELECT pg_notify('jobmate_boards_sync', %s)", (f"{row['source']}:{row['board']}",))
    return row


@router.delete("/{board_id}", dependencies=MUTATION, status_code=204)
def remove_board(_owner: Owner, board_id: BoardId):
    with connect() as db:
        row = db.execute("DELETE FROM job_boards WHERE id = %s RETURNING id", (board_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Job board not found")


@router.post("/sync", dependencies=MUTATION)
def sync_all_boards(_owner: Owner):
    with connect() as db:
        db.execute("SELECT pg_notify('jobmate_boards_sync', 'all')")
    return {"queued": "all"}


@router.post("/{board_id}/sync", dependencies=MUTATION)
def sync_board(_owner: Owner, board_id: BoardId):
    with connect() as db:
        row = db.execute("SELECT source, board, enabled FROM job_boards WHERE id = %s", (board_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Job board not found")
        if not row["enabled"]:
            raise HTTPException(409, "Enable this board before syncing")
        db.execute("SELECT pg_notify('jobmate_boards_sync', %s)", (f"{row['source']}:{row['board']}",))
    return {"queued": f"{row['source']}:{row['board']}"}
