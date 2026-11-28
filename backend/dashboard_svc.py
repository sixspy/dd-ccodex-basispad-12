"""总览看板。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from auth import current_user
from db import connect
from policies import unrealized_pnl

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("/summary")
def summary(user=Depends(current_user)):
    with connect() as conn:
        instruments = conn.execute("SELECT COUNT(*) c FROM instruments WHERE status='active'").fetchone()["c"]
        sleeves = conn.execute("SELECT COUNT(*) c FROM sleeves WHERE status='active'").fetchone()["c"]
        open_tickets = conn.execute(
            "SELECT COUNT(*) c FROM tickets WHERE status IN ('open','partial')"
        ).fetchone()["c"]
        fills = conn.execute("SELECT COUNT(*) c FROM fills").fetchone()["c"]
        queued_liq = conn.execute(
            "SELECT COUNT(*) c FROM liquidation_queue WHERE status='queued'"
        ).fetchone()["c"]
        draft_funding = conn.execute(
            "SELECT COUNT(*) c FROM funding_snapshots WHERE status='draft'"
        ).fetchone()["c"]
        locked_settle = conn.execute(
            "SELECT COUNT(*) c FROM settle_batches WHERE status='locked'"
        ).fetchone()["c"]
        official_settle = conn.execute(
            "SELECT COUNT(*) c FROM settle_batches WHERE official=1"
        ).fetchone()["c"]
        wallet_bal = conn.execute("SELECT COALESCE(SUM(balance),0) s FROM wallets").fetchone()["s"]
        # 本枪甲路径口径：正式已过账只算 posted；拒写单独计数，影子恒 0（假绿禁止）。
        wallet_tx_posted = conn.execute(
            "SELECT COUNT(*) c FROM wallet_txs WHERE status='posted'"
        ).fetchone()["c"]
        shadow_withdrawals = conn.execute(
            "SELECT COUNT(*) c FROM wallet_txs WHERE status='shadow' AND kind='withdraw'"
        ).fetchone()["c"]
        withdraw_refused_count = conn.execute(
            "SELECT COUNT(*) c FROM audit_logs WHERE action='withdraw_refused'"
        ).fetchone()["c"]
        upnl = 0.0
        for p in conn.execute("SELECT * FROM positions WHERE qty != 0").fetchall():
            mark = conn.execute(
                "SELECT mark FROM mark_prices WHERE instrument_id=?", (p["instrument_id"],)
            ).fetchone()
            m = mark["mark"] if mark else p["avg_entry"]
            upnl += unrealized_pnl(p["qty"], p["avg_entry"], m)
        return {
            "instruments": instruments,
            "active_sleeves": sleeves,
            "open_tickets": open_tickets,
            "fills": fills,
            "queued_liquidations": queued_liq,
            "draft_funding": draft_funding,
            "locked_settle_batches": locked_settle,
            "official_settle_batches": official_settle,
            "wallet_balance_sum": wallet_bal,
            "wallet_tx_posted": wallet_tx_posted,
            "withdraw_refused_count": withdraw_refused_count,
            "shadow_withdrawals": shadow_withdrawals,
            "withdraw_guard": {
                "mode": "reject",
                "formal_zero_on_over": True,
                "audit_required": True,
                "shadow_allowed": False,
            },
            "aggregate_upnl": upnl,
        }
