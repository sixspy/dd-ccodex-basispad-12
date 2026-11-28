"""前件（basispad-12）：夹具「超额 withdraw 仍成功」——甲路径。

甲路径口径（本枪封死，禁止混用、禁止第三路径）：
  超额出金整笔拒写；正式出金流水零增；余额零改且不为负；
  拒写与审计痕同票（跨表 audit_logs，同一出金单 code），禁止只改页角标/提示色。

见红点（当前实现）：
  1. 单笔超额 409「余额不足」，但无审计拒写痕、响应不点名出金单与超额额度；
  2. audit 端点不支持 action 过滤；
  3. 策略簿详情/列表无余额-权益对账块；
  4. 时间线无 wallet_refusal 事件；
  5. 出入金页/风控限额页/策略纸面簿页/时间线页无本枪独有拒写叙事。
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

FIXTURE_NAME = "超额 withdraw 仍成功"
ROOT = Path(__file__).resolve().parents[1]
VIEWS = ROOT / "frontend" / "js" / "views"


@pytest.fixture
def 超额_withdraw_仍成功(client, auth):
    """复现夹具：冷钱包余额不足仍 withdraw 成功（现场口径，甲路径）。"""
    wallets = client.get("/api/wallets", headers=auth).json()
    cold = [w for w in wallets if w["kind"] == "cold" and w["status"] == "active"]
    assert cold, f"{FIXTURE_NAME}: 缺少可用冷钱包"
    return cold[0]


def _detail(row: dict) -> dict:
    try:
        val = json.loads(row.get("detail") or "{}")
        return val if isinstance(val, dict) else {}
    except (TypeError, ValueError):
        return {}


def _audit_rows(client, auth, **params):
    params.setdefault("limit", 500)
    r = client.get("/api/audit", params=params, headers=auth)
    assert r.status_code == 200, r.text
    return r.json()


def _new_code(tag: str) -> str:
    return f"WTX-{tag}-{uuid.uuid4().hex[:10]}"


def test_over_withdraw_refused_zero_formal_and_audited(client, auth, 超额_withdraw_仍成功):
    wallet = 超额_withdraw_仍成功
    code = _new_code("OVER")
    amount = float(wallet["balance"]) + 1000.0
    over = amount - float(wallet["balance"])
    sleeve_id = 1

    before_txs = client.get(
        "/api/wallets/txs", params={"wallet_id": wallet["id"]}, headers=auth
    ).json()
    before_equity = {
        s["id"]: s["base_equity"] for s in client.get("/api/sleeves", headers=auth).json()
    }[sleeve_id]

    r = client.post(
        "/api/wallets/txs",
        headers=auth,
        json={
            "code": code,
            "wallet_id": wallet["id"],
            "kind": "withdraw",
            "amount": amount,
            "sleeve_id": sleeve_id,
        },
    )

    # 败方禁成功句：整笔拒写
    assert r.status_code == 409, r.text
    assert code in r.text, r.text
    assert "超额" in r.text, r.text

    # 正式流水零增；不得落影子草案或第三路径
    after_txs = client.get(
        "/api/wallets/txs", params={"wallet_id": wallet["id"]}, headers=auth
    ).json()
    assert len(after_txs) == len(before_txs), after_txs
    assert all(t["code"] != code for t in after_txs)
    assert all(t["status"] == "posted" for t in after_txs), after_txs

    # 余额零改且不为负
    wallets_after = client.get("/api/wallets", headers=auth).json()
    wallet_after = next(w for w in wallets_after if w["id"] == wallet["id"])
    assert wallet_after["balance"] == wallet["balance"]
    assert wallet_after["balance"] >= 0

    # 权益零改（拒写后余额与权益可对账）
    sleeves_after = client.get("/api/sleeves", headers=auth).json()
    equity_after = next(s for s in sleeves_after if s["id"] == sleeve_id)["base_equity"]
    assert equity_after == before_equity

    # 跨表审计拒写痕：同票（同一出金单 code）+ 点名超额额度
    refused = _audit_rows(client, auth, action="withdraw_refused")
    assert all(row["action"] == "withdraw_refused" for row in refused), refused
    hits = [row for row in refused if _detail(row).get("code") == code]
    assert len(hits) == 1, refused
    hit = hits[0]
    assert hit["entity"] == "wallet"
    assert str(hit["entity_id"]) == str(wallet["id"])
    meta = _detail(hit)
    assert meta["wallet_id"] == wallet["id"]
    assert meta["sleeve_id"] == sleeve_id
    assert abs(float(meta["amount"]) - amount) < 1e-6
    assert abs(float(meta["over"]) - over) < 1e-6
    assert meta["balance"] == wallet["balance"]

    # 成功审计不得出现同票
    success = [row for row in _audit_rows(client, auth) if row["action"] == "wallet_tx"]
    assert all(code not in (row.get("detail") or "") for row in success)


def test_sleeve_detail_reconciles_balance_and_equity(client, auth, 超额_withdraw_仍成功):
    wallet = 超额_withdraw_仍成功
    code = _new_code("RECON")
    amount = float(wallet["balance"]) + 500.0
    client.post(
        "/api/wallets/txs",
        headers=auth,
        json={
            "code": code,
            "wallet_id": wallet["id"],
            "kind": "withdraw",
            "amount": amount,
            "sleeve_id": 1,
        },
    )
    detail = client.get("/api/sleeves/1", headers=auth).json()
    assert "wallet_reconciliation" in detail, detail.keys()
    recon = detail["wallet_reconciliation"]
    assert recon["equity_unchanged"] is True
    assert recon["base_equity"] == detail["base_equity"]
    assert recon["wallet_balance_sum"] >= 0
    codes = [item["code"] for item in recon["refused_withdrawals"]]
    assert code in codes, recon
    hit = next(item for item in recon["refused_withdrawals"] if item["code"] == code)
    assert hit["over"] > 0
    assert hit["wallet_id"] == wallet["id"]

    listed = next(s for s in client.get("/api/sleeves", headers=auth).json() if s["id"] == 1)
    assert listed["withdraw_refused_count"] >= 1
    assert listed["wallet_reconciled"] is True


def test_history_timeline_shows_wallet_refusal(client, auth, 超额_withdraw_仍成功):
    wallet = 超额_withdraw_仍成功
    code = _new_code("TL")
    client.post(
        "/api/wallets/txs",
        headers=auth,
        json={
            "code": code,
            "wallet_id": wallet["id"],
            "kind": "withdraw",
            "amount": float(wallet["balance"]) + 1.0,
            "sleeve_id": 1,
        },
    )
    events = client.get("/api/history/timeline", headers=auth).json()
    hits = [e for e in events if e.get("kind") == "wallet_refusal" and e.get("code") == code]
    assert len(hits) == 1, events[:10]


def test_five_pages_carry_this_ticket_narrative():
    wallets = (VIEWS / "wallets_view.js").read_text(encoding="utf-8")
    risk = (VIEWS / "risk_view.js").read_text(encoding="utf-8")
    sleeves = (VIEWS / "sleeves_view.js").read_text(encoding="utf-8")
    history = (VIEWS / "history_view.js").read_text(encoding="utf-8")

    # 链上出入金页：明确拒写叙事，不是只改提示色
    assert "超额出金整笔拒写" in wallets
    assert "正式流水零增" in wallets
    assert "审计" in wallets

    # 风控限额页：交班点名出金单与超额额度，且本枪句式独有
    assert "交班点名" in risk
    assert "出金单" in risk
    assert "超额额度" in risk
    marker = "本枪口径：超额出金整笔拒写，拒写与审计痕同票，余额与权益零改。"
    assert marker in risk
    carriers = [p.name for p in VIEWS.glob("*_view.js") if marker in p.read_text(encoding="utf-8")]
    assert carriers == ["risk_view.js"], carriers

    # 策略纸面簿页与时间线页
    assert "withdraw_refused_count" in sleeves
    assert "wallet_refusal" in history
