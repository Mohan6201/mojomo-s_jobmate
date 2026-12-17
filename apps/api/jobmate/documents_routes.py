from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import Field, StringConstraints

from .auth import require_owner, require_same_origin
from .db import connect
from .matches import current_inputs
from .models import StrictModel
from .resume_pdf import build_tailored_pdf

router = APIRouter(prefix="/api/documents", tags=["Saved documents"])
Owner = Annotated[int, Depends(require_owner)]
MUTATION = [Depends(require_same_origin)]


class DocumentCreate(StrictModel):
    kind: Literal["resume", "cover_letter"]
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    target_role: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
    company: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""
    job_id: int | None = Field(None, ge=1)
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40000)]
    is_default: bool = False


class DocumentPatch(StrictModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40000)] | None = None
    is_default: bool | None = None


@router.get("")
def list_documents(owner: Owner, kind: Literal["resume", "cover_letter"] | None = Query(None)):
    with connect() as db:
        rows = db.execute(
            """SELECT id, kind, title, target_role, company, job_id, content, is_default, created_at, updated_at
               FROM saved_documents
               WHERE owner_id = %s AND (%s::text IS NULL OR kind = %s)
               ORDER BY is_default DESC, updated_at DESC""",
            (owner, kind, kind),
        ).fetchall()
    return {"documents": rows}


@router.post("", dependencies=MUTATION, status_code=201)
def create_document(owner: Owner, data: DocumentCreate):
    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR UPDATE", (owner,))
        if data.is_default:
            db.execute(
                "UPDATE saved_documents SET is_default = false WHERE owner_id = %s AND kind = %s",
                (owner, data.kind),
            )
        row = db.execute(
            """INSERT INTO saved_documents
                   (owner_id, kind, title, target_role, company, job_id, content, is_default)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               RETURNING id, kind, title, target_role, company, job_id, content, is_default, created_at, updated_at""",
            (owner, data.kind, data.title, data.target_role, data.company, data.job_id, data.content, data.is_default),
        ).fetchone()
    return row


@router.patch("/{doc_id}", dependencies=MUTATION)
def update_document(owner: Owner, doc_id: UUID, data: DocumentPatch):
    with connect() as db:
        existing = db.execute(
            "SELECT * FROM saved_documents WHERE id = %s AND owner_id = %s FOR UPDATE",
            (doc_id, owner),
        ).fetchone()
        if not existing:
            raise HTTPException(404, "Saved document not found")
        if data.is_default is True:
            db.execute(
                "UPDATE saved_documents SET is_default = false WHERE owner_id = %s AND kind = %s AND id <> %s",
                (owner, existing["kind"], doc_id),
            )
        return db.execute(
            """UPDATE saved_documents
               SET title = COALESCE(%s, title),
                   content = COALESCE(%s, content),
                   is_default = COALESCE(%s, is_default),
                   updated_at = now()
               WHERE id = %s
               RETURNING id, kind, title, target_role, company, job_id, content, is_default, created_at, updated_at""",
            (data.title, data.content, data.is_default, doc_id),
        ).fetchone()


@router.delete("/{doc_id}", dependencies=MUTATION, status_code=204)
def delete_document(owner: Owner, doc_id: UUID):
    with connect() as db:
        row = db.execute(
            "DELETE FROM saved_documents WHERE id = %s AND owner_id = %s RETURNING id",
            (doc_id, owner),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Saved document not found")


class ExportPdfIn(StrictModel):
    job_id: int | None = Field(None, ge=1)
    template_id: Literal["classic_jake", "executive_devops", "modern_emerald", "india_tech_dense", "compact_one_page"] = "classic_jake"
    tailored_kit: dict[str, Any] = Field(default_factory=dict)


@router.post("/export-pdf", dependencies=MUTATION)
def export_tailored_pdf(owner: Owner, data: ExportPdfIn):
    with connect() as db:
        owner_row = db.execute("SELECT email FROM owner WHERE id = %s", (owner,)).fetchone()
        details_row = db.execute("SELECT * FROM profile_details WHERE owner_id = %s", (owner,)).fetchone() or {}
        inputs = current_inputs(db, owner)
        facts = inputs[1] if inputs else []
        prefs = inputs[2] if inputs else {}
        job = None
        if data.job_id is not None:
            job = db.execute(
                "SELECT id, title, company, locations, apply_url FROM jobs WHERE id = %s",
                (data.job_id,),
            ).fetchone()
            if not job:
                raise HTTPException(404, "Job not found")

    details = dict(details_row)
    if not details.get("location"):
        locs = [loc for loc in (prefs.get("locations") or []) if loc and loc.strip().lower() != "remote"]
        if locs:
            details["location"] = locs[0]

    filename, raw = build_tailored_pdf(
        owner_email=(owner_row or {}).get("email", ""),
        profile_details=details,
        facts=facts,
        job=job or {},
        tailored_kit=data.tailored_kit or {},
        template_id=data.template_id,
    )
    return Response(
        content=raw,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
