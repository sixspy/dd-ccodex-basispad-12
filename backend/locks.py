"""写路径资源锁。"""
from __future__ import annotations

import sqlite3
import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth import current_user
from db import connect

router = APIRouter(prefix="/api/locks", tags=["locks"])


class LockBody(BaseModel):
    resource: str
    reason: str = ""
    ttl_sec: int = 120


def acquire_lock(conn, resource: str, holder: str, reason: str = "", ttl_sec: int = 120) -> None:
    now = time.time()
    conn.execute("DELETE FROM write_locks WHERE expires_at < ?", (now,))
    row = conn.execute("SELECT * FROM write_locks WHERE resource=?", (resource,)).fetchone()
    if row and row["holder"] != holder and row["expires_at"] > now:
        raise HTTPException(409, f"资源锁定中: {resource} by {row['holder']}")
    conn.execute("DELETE FROM write_locks WHERE resource=?", (resource,))
    conn.execute(
        "INSERT INTO write_locks(resource,holder,reason,expires_at) VALUES(?,?,?,?)",
        (resource, holder, reason, now + ttl_sec),
    )


def claim_lock(conn, resource: str, holder: str, reason: str = "", ttl_sec: int = 120) -> tuple[bool, str]:
    """跨请求互斥：独立事务抢锁并立即发布。

    返回 (是否抢到, 当前持有人)。抢不到时调用方须记争用并整笔拒写。
    用 BEGIN IMMEDIATE 串行化抢锁本身，避免读-判-写竞态造成双成。
    """
    now = time.time()
    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError:
        # 已有隐式事务时，退化为普通语句序列；唯一索引仍兜底。
        pass
    try:
        conn.execute("DELETE FROM write_locks WHERE expires_at < ?", (now,))
        row = conn.execute("SELECT * FROM write_locks WHERE resource=?", (resource,)).fetchone()
        if row and row["holder"] != holder and row["expires_at"] > now:
            conn.commit()
            return False, row["holder"]
        conn.execute("DELETE FROM write_locks WHERE resource=?", (resource,))
        conn.execute(
            "INSERT INTO write_locks(resource,holder,reason,expires_at) VALUES(?,?,?,?)",
            (resource, holder, reason, now + ttl_sec),
        )
        conn.commit()
        return True, holder
    except sqlite3.IntegrityError:
        conn.rollback()
        row = conn.execute("SELECT * FROM write_locks WHERE resource=?", (resource,)).fetchone()
        return False, (row["holder"] if row else "unknown")
    except Exception:
        conn.rollback()
        raise


def release_lock(conn, resource: str, holder: str) -> None:
    conn.execute("DELETE FROM write_locks WHERE resource=? AND holder=?", (resource, holder))


@router.get("")
def list_locks(user=Depends(current_user)):
    with connect() as conn:
        rows = conn.execute("SELECT * FROM write_locks ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]


@router.post("/acquire")
def api_acquire(body: LockBody, user=Depends(current_user)):
    with connect() as conn:
        acquire_lock(conn, body.resource, user["username"], body.reason, body.ttl_sec)
        conn.commit()
    return {"ok": True, "resource": body.resource, "holder": user["username"]}


@router.post("/release")
def api_release(body: LockBody, user=Depends(current_user)):
    with connect() as conn:
        release_lock(conn, body.resource, user["username"])
        conn.commit()
    return {"ok": True}
