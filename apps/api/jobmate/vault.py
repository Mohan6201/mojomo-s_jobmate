from __future__ import annotations

import base64
import hashlib
import json
import os
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from psycopg.types.json import Jsonb


def _vault_key() -> bytes:
    """Derive a deterministic 32-byte Fernet key from JOBMATE_VAULT_KEY or DB secret."""
    explicit = os.getenv("JOBMATE_VAULT_KEY", "").strip()
    raw = explicit or os.getenv("JOBMATE_DB_PASSWORD", "") or os.getenv("PGPASSWORD", "jobmate-local-dev")
    digest = hashlib.sha256(f"jobmate-vault-v2:{raw}".encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def _cipher() -> Fernet:
    return Fernet(_vault_key())


def mask_secret(value: str, prefix: int = 4, suffix: int = 4) -> str:
    clean = (value or "").strip()
    if not clean:
        return ""
    if len(clean) <= prefix + suffix + 2:
        return "*" * len(clean)
    return f"{clean[:prefix]}...{clean[-suffix:]}"


def encrypt_payload(payload: dict[str, Any]) -> str:
    serialized = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return _cipher().encrypt(serialized).decode("ascii")


def decrypt_payload(blob: str) -> dict[str, Any]:
    if not blob:
        return {}
    try:
        raw = _cipher().decrypt(blob.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except (InvalidToken, ValueError, TypeError):
        return {}


def save_secret(
    db,
    owner_id: int,
    provider: str,
    payload: dict[str, Any],
    *,
    masked_hint: str = "",
    metadata: dict[str, Any] | None = None,
) -> None:
    encrypted = encrypt_payload(payload)
    db.execute(
        """INSERT INTO owner_secrets (owner_id, provider, encrypted_blob, masked_hint, metadata, updated_at)
           VALUES (%s, %s, %s, %s, %s, now())
           ON CONFLICT (owner_id, provider) DO UPDATE
             SET encrypted_blob = excluded.encrypted_blob,
                 masked_hint = excluded.masked_hint,
                 metadata = excluded.metadata,
                 updated_at = now()""",
        (owner_id, provider, encrypted, masked_hint[:120], Jsonb(metadata or {})),
    )


def load_secret(db, owner_id: int, provider: str) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    row = db.execute(
        """SELECT encrypted_blob, masked_hint, metadata, updated_at
           FROM owner_secrets
           WHERE owner_id = %s AND provider = %s""",
        (owner_id, provider),
    ).fetchone()
    if not row:
        return None, {}
    payload = decrypt_payload(row["encrypted_blob"])
    meta = {
        "masked_hint": row["masked_hint"],
        "metadata": row["metadata"] or {},
        "updated_at": row["updated_at"],
    }
    return payload, meta


def delete_secret(db, owner_id: int, provider: str) -> bool:
    row = db.execute(
        "DELETE FROM owner_secrets WHERE owner_id = %s AND provider = %s RETURNING provider",
        (owner_id, provider),
    ).fetchone()
    return row is not None


def list_secret_summaries(db, owner_id: int) -> dict[str, dict[str, Any]]:
    rows = db.execute(
        """SELECT provider, masked_hint, metadata, updated_at
           FROM owner_secrets
           WHERE owner_id = %s""",
        (owner_id,),
    ).fetchall()
    return {
        row["provider"]: {
            "configured": True,
            "masked_hint": row["masked_hint"],
            "metadata": row["metadata"] or {},
            "updated_at": row["updated_at"],
        }
        for row in rows
    }
