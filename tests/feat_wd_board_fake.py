"""中件（basispad-12）：失败测乙——总览把影子出金当成已过账「假绿」。

本枪甲路径封死：超额出金整笔拒写，正式流水零增，拒写与审计痕同票。
故总览必须：
  * 正式已过账笔数只统计 status='posted' 的正式流水；
  * 拒写单独计数（withdraw_refused_count），绝不计入已过账，不得假绿；
  * 影子出金（乙路径）在本枪封死，count 恒为 0（防第三路径/混用）；
  * 钱包余额合计不为负。

见红点：当前 summary 无 withdraw_refused_count / shadow_withdrawals / withdraw_guard，
拒写后无任何对照，且总览页无拒写叙事。
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_JS = ROOT / "frontend" / "js" / "views" / "dashboard_view.js"


@pytest.fixture
def cold_wallet(client, auth):
    wallets = client.get("/api/wallets", headers=auth).json()
    cold = [w for w in wallets if w["kind"] == "cold" and w["status"] == "active"]
    assert cold
    return cold[0]


def _posted_txs(client, auth):
    return [t for t in client.get("/api/wallets/txs", headers=auth).json() if t["status"] == "posted"]


def test_dashboard_does_not_fake_green_shadow_as_posted(client, auth, cold_wallet):
    wallet = cold_wallet
    code = f"WTX-BOARD-{uuid.uuid4().hex[:10]}"
    posted_before = len(_posted_txs(client, auth))

    client.post(
        "/api/wallets/txs",
        headers=auth,
        json={
            "code": code,
            "wallet_id": wallet["id"],
            "kind": "withdraw",
            "amount": float(wallet["balance"]) + 250.0,
            "sleeve_id": 1,
        },
    )

    summary = client.get("/api/dashboard/summary", headers=auth).json()

    # 正式已过账只按 posted 统计；拒写不得混入，假绿禁止
    assert "wallet_tx_posted" in summary, summary
    assert summary["wallet_tx_posted"] == len(_posted_txs(client, auth)) == posted_before

    # 拒写单独计数，且与审计同源
    assert summary["withdraw_refused_count"] >= 1, summary
    assert summary["withdraw_refused_count"] == len(
        client.get("/api/audit", params={"action": "withdraw_refused", "limit": 500}, headers=auth).json()
    )

    # 甲路径封死乙路径：无影子出金、无第三路径
    assert summary["shadow_withdrawals"] == 0, summary
    assert all(t["status"] != "shadow" for t in client.get("/api/wallets/txs", headers=auth).json())

    # 余额合计不为负（假绿/负余额均禁止）
    assert summary["wallet_balance_sum"] >= 0

    # 机械口径：本枪守门参数
    guard = summary["withdraw_guard"]
    assert guard["mode"] == "reject"
    assert guard["formal_zero_on_over"] is True
    assert guard["audit_required"] is True
    assert guard["shadow_allowed"] is False


def test_dashboard_view_has_refusal_narrative_not_fake_green():
    js = DASHBOARD_JS.read_text(encoding="utf-8")
    assert "withdraw_refused_count" in js
    assert "拒写" in js
    # 不得把影子出金包装成已过账的绿色口径
    assert "影子出金已过账" not in js
    assert "shadow_posted" not in js
