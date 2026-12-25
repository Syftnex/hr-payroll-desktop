"""Audit-log writer. Callers commit with their own transaction so the
audit entry and the change it describes land (or roll back) together,
except where noted (backup download, restore into a replaced DB)."""

from sqlalchemy.orm import Session

from app.db.models import AuditLog, User


def record_audit(
    session: Session,
    actor: User | None,
    *,
    action: str,
    entity_type: str,
    summary: str,
    entity_id: object | None = None,
    actor_username: str | None = None,
    actor_role: str | None = None,
) -> AuditLog:
    """Append one audit entry (flush only; caller commits).

    ``actor`` may be None for a failed login or a restore whose actor
    does not exist in the restored database; pass ``actor_username``
    then. Summaries are truncated to the column width and must never
    contain secrets (passwords, passphrases, CNIC/bank details).
    """
    entry = AuditLog(
        actor_id=actor.id if actor is not None else None,
        actor_username=(
            actor.username if actor is not None else actor_username or "unknown"
        )[:100],
        actor_role=actor.role if actor is not None else actor_role,
        action=action[:100],
        entity_type=entity_type[:50],
        entity_id=None if entity_id is None else str(entity_id)[:100],
        summary=summary[:1000],
    )
    session.add(entry)
    session.flush()
    return entry


def audit_dict(entry: AuditLog) -> dict[str, object]:
    return {
        "id": entry.id,
        "actor_id": entry.actor_id,
        "actor": entry.actor_username,
        "actor_role": entry.actor_role,
        "action": entry.action,
        "entity_type": entry.entity_type,
        "entity_id": entry.entity_id,
        "summary": entry.summary,
        # Stored as naive UTC (models.utcnow); the Z suffix says so.
        "created_at": entry.created_at.isoformat() + "Z",
    }
