"""审计只读。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from auth import current_user
from db import connect

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("")
def list_audit(
    limit: int = 100,
    action: str | None = None,
    entity: str | None = None,
    entity_id: str | None = None,
    user=Depends(current_user),
):
    """审计只读；支持按 action/entity 过滤，供拒写与争用痕对账。"""
    limit = max(1, min(limit, 500))
    sql = "SELECT * FROM audit_logs WHERE 1=1"
    args: list = []
    if action:
        sql += " AND action=?"
        args.append(action)
    if entity:
        sql += " AND entity=?"
        args.append(entity)
    if entity_id is not None:
        sql += " AND entity_id=?"
        args.append(str(entity_id))
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    with connect() as conn:
        rows = conn.execute(sql, args).fetchall()
        return [dict(r) for r in rows]
