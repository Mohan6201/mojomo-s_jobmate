import csv
import io
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import StringConstraints

from .auth import require_owner, require_same_origin
from .db import connect
from .matches import current_inputs
from .models import StrictModel
from .routes_store import rebuild_routes

router = APIRouter(prefix="/api/network", tags=["Network"])
Owner = Annotated[int, Depends(require_owner)]
MUTATION = [Depends(require_same_origin)]
MAX_CSV_BYTES = 5 * 1024 * 1024


class ContactCreate(StrictModel):
    full_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    company: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
    title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254)] = ""
    linkedin_url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    relationship: Literal["referrer", "recruiter", "connection"] = "connection"
    notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


@router.get("")
def list_network(owner: Owner, q: str = Query("", max_length=120)):
    search = q.strip()
    with connect() as db:
        contacts = db.execute(
            """SELECT c.id, c.full_name, c.company, c.title, c.email, c.linkedin_url,
                      c.relationship, c.source, c.notes, c.created_at,
                      (SELECT count(*) FROM matchable_jobs AS j
                       WHERE c.company <> '' AND lower(j.company) = lower(c.company)) AS matching_jobs
               FROM candidate_contacts AS c
               WHERE c.owner_id = %s
                 AND (%s = '' OR strpos(lower(concat_ws(' ', c.full_name, c.company, c.title, c.email)), lower(%s)) > 0)
               ORDER BY matching_jobs DESC, c.created_at DESC
               LIMIT 250""",
            (owner, search, search),
        ).fetchall()
        total = db.execute(
            "SELECT count(*) AS total FROM candidate_contacts WHERE owner_id = %s",
            (owner,),
        ).fetchone()["total"]
    return {"contacts": contacts, "total": total}


@router.post("", dependencies=MUTATION, status_code=201)
def add_contact(owner: Owner, data: ContactCreate):
    with connect() as db:
        row = db.execute(
            """INSERT INTO candidate_contacts
                   (owner_id, full_name, company, title, email, linkedin_url, relationship, source, notes)
               VALUES (%s, %s, %s, %s, %s, %s, %s, 'manual', %s)
               RETURNING id, full_name, company, title, email, linkedin_url, relationship, source, notes, created_at""",
            (owner, data.full_name, data.company, data.title, data.email, data.linkedin_url, data.relationship, data.notes),
        ).fetchone()
    return row


@router.post("/import-csv", dependencies=MUTATION)
def import_linkedin_csv(owner: Owner, file: Annotated[UploadFile, File()]):
    raw = file.file.read(MAX_CSV_BYTES + 1)
    if not raw or len(raw) > MAX_CSV_BYTES:
        raise HTTPException(422, "Upload a CSV file up to 5 MiB")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(422, "CSV must be UTF-8 encoded") from exc

    lines = text.splitlines()
    header_idx = 0
    for idx, line in enumerate(lines[:10]):
        if "First Name" in line and ("Company" in line or "Last Name" in line or "Email" in line):
            header_idx = idx
            break
    reader = csv.DictReader(io.StringIO("\n".join(lines[header_idx:])))
    if not reader.fieldnames:
        raise HTTPException(422, "Could not detect CSV columns")

    rows = []
    for item in reader:
        first = (item.get("First Name") or item.get("first_name") or "").strip()
        last = (item.get("Last Name") or item.get("last_name") or "").strip()
        full_name = (item.get("Full Name") or f"{first} {last}").strip()
        if not full_name:
            continue
        company = (item.get("Company") or item.get("company") or "").strip()[:160]
        title = (item.get("Position") or item.get("Title") or item.get("title") or "").strip()[:160]
        email = (item.get("Email Address") or item.get("Email") or item.get("email") or "").strip()[:254]
        linkedin_url = (item.get("URL") or item.get("Profile URL") or item.get("linkedin_url") or "").strip()[:500]
        rel = "recruiter" if "recruit" in title.lower() or "talent" in title.lower() else "connection"
        rows.append((owner, full_name[:160], company, title, email, linkedin_url, rel, "linkedin_csv", ""))
        if len(rows) >= 2000:
            break

    if not rows:
        raise HTTPException(422, "No contacts found in CSV")

    with connect() as db:
        existing = {
            (r["full_name"].casefold(), r["company"].casefold())
            for r in db.execute(
                "SELECT full_name, company FROM candidate_contacts WHERE owner_id = %s", (owner,)
            ).fetchall()
        }
        to_insert = [r for r in rows if (r[1].casefold(), r[2].casefold()) not in existing]
        if to_insert:
            with db.cursor() as cursor:
                cursor.executemany(
                    """INSERT INTO candidate_contacts
                           (owner_id, full_name, company, title, email, linkedin_url, relationship, source, notes)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    to_insert,
                )
    return {"imported": len(to_insert), "skipped_duplicates": len(rows) - len(to_insert)}


@router.post("/sync-routes", dependencies=MUTATION)
def sync_network_to_routes(owner: Owner):
    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR UPDATE", (owner,))
        matches = db.execute(
            """SELECT DISTINCT ON (j.id, kind, channel)
                      j.id AS job_id,
                      CASE WHEN c.relationship = 'recruiter' AND c.email <> '' THEN 'recruiter'
                           ELSE 'referrer' END AS kind,
                      CASE WHEN c.email <> '' THEN 'email' ELSE 'linkedin' END AS channel,
                      c.full_name || CASE WHEN c.title <> '' THEN ' (' || c.title || ')' ELSE '' END AS contact_label
               FROM candidate_contacts AS c
               JOIN matchable_jobs AS j ON c.company <> '' AND lower(j.company) = lower(c.company)
               WHERE c.owner_id = %s
                 AND (c.email <> '' OR c.linkedin_url <> '')
               ORDER BY j.id, kind, channel, c.created_at DESC""",
            (owner,),
        ).fetchall()
        linked = 0
        for m in matches:
            res = db.execute(
                """INSERT INTO job_route_evidence
                       (owner_id, job_id, kind, channel, destination, contact_label, verified_at, revoked_at)
                   VALUES (%s, %s, %s, %s, NULL, %s, now(), NULL)
                   ON CONFLICT (owner_id, job_id, kind, channel)
                   DO UPDATE SET contact_label = excluded.contact_label, revoked_at = NULL, verified_at = now()""",
                (owner, m["job_id"], m["kind"], m["channel"], m["contact_label"][:160]),
            )
            linked += res.rowcount
        inputs = current_inputs(db, owner)
        evaluated = 0
        if inputs:
            cursor = 0
            while True:
                page = rebuild_routes(db, owner, inputs, cursor, 500)
                evaluated += page["evaluated"]
                cursor = page["next_after_id"]
                if cursor is None:
                    break
    return {"linked_evidence": linked, "routes_evaluated": evaluated}


@router.delete("/{contact_id}", dependencies=MUTATION, status_code=204)
def delete_contact(owner: Owner, contact_id: UUID):
    with connect() as db:
        row = db.execute(
            "DELETE FROM candidate_contacts WHERE id = %s AND owner_id = %s RETURNING id",
            (contact_id, owner),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Contact not found")
