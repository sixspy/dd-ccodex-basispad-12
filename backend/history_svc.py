"""变更与业务历史聚合。"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends

from auth import current_user
from db import connect

router = APIRouter(prefix="/api/history", tags=["history"])


def _refusal_events(conn) -> list[dict]:
    """超额出金拒写事件（甲路径：拒写与审计同票，时间线可见）。"""
    rows = conn.execute(
        "SELECT * FROM audit_logs WHERE action='withdraw_refused' ORDER BY id DESC LIMIT 40"
    ).fetchall()
    events = []
    for r in rows:
        try:
            detail = json.loads(r["detail"] or "{}")
        except (TypeError, ValueError):
            detail = {}
        events.append(
            {
                "id": r["id"],
                "code": detail.get("code"),
                "status": "refused",
                "created_at": r["created_at"],
                "kind": "wallet_refusal",
                "wallet_id": detail.get("wallet_id"),
                "sleeve_id": detail.get("sleeve_id"),
                "over": detail.get("over"),
            }
        )
    return events


@router.get("/timeline")
def timeline(user=Depends(current_user)):
    with connect() as conn:
        events = []
        for r in conn.execute(
            "SELECT id, code, status, created_at, 'ticket' AS kind FROM tickets ORDER BY id DESC LIMIT 30"
        ).fetchall():
            events.append(dict(r))
        for r in conn.execute(
            "SELECT id, code, source AS status, created_at, 'fill' AS kind FROM fills ORDER BY id DESC LIMIT 30"
        ).fetchall():
            events.append(dict(r))
        for r in conn.execute(
            "SELECT id, code, status, created_at, 'funding' AS kind FROM funding_snapshots ORDER BY id DESC LIMIT 20"
        ).fetchall():
            events.append(dict(r))
        for r in conn.execute(
            "SELECT id, code, status, created_at, 'settle' AS kind FROM settle_batches ORDER BY id DESC LIMIT 20"
        ).fetchall():
            events.append(dict(r))
        for r in conn.execute(
            "SELECT id, code, status, created_at, 'liq' AS kind FROM liquidation_queue ORDER BY id DESC LIMIT 20"
        ).fetchall():
            events.append(dict(r))
        events.extend(_refusal_events(conn))
        events.sort(key=lambda x: x.get("created_at") or 0, reverse=True)
        return events[:80]
