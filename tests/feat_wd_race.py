"""后件（basispad-12）：双会话抢「出金余额互斥」——争用失败测。

互斥口径（本枪封死）：
  对打「出金余额互斥」时只能一人落正式，另一人记争用（拒绝句 + 审计争用痕）。
  两段叙述勿混：落正式者 = 甲路径整笔过账；争用者 = 整笔拒写并留审计。

测试分两段：
  * 确定性争用：会话甲在途持 wallet:withdraw:<id> 锁，会话乙 withdraw 必 409「争用」+ 审计。
  * 并发压测：双线程同抢，不得双成（无锁时会双写致余额为负），余额恒不为负。
"""
from __future__ import annotations

import json
import threading
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "race_withdraw_over.py"


@pytest.fixture
def hot_wallet(client, auth):
    wallets = client.get("/api/wallets", headers=auth).json()
    hot = [w for w in wallets if w["kind"] == "hot" and w["status"] == "active"]
    assert hot
    return hot[0]


def _posted_count(client, auth, wallet_id):
    txs = client.get("/api/wallets/txs", params={"wallet_id": wallet_id}, headers=auth).json()
    return len([t for t in txs if t["status"] == "posted"])


def test_contention_records_contended_not_success(client, auth, admin_auth, hot_wallet):
    """确定性争用：甲在途持锁，乙必争用（败方禁成功句），正式零增，审计争用痕唯一。"""
    wallet = hot_wallet
    resource = f"wallet:withdraw:{wallet['id']}"

    # 会话甲：在途持锁（模拟第一笔出金处理中）
    r = client.post(
        "/api/locks/acquire",
        headers=admin_auth,
        json={"resource": resource, "reason": "inflight-withdraw", "ttl_sec": 30},
    )
    assert r.status_code == 200, r.text

    code = f"WTX-CONTEND-{uuid.uuid4().hex[:8]}"
    before_posted = _posted_count(client, auth, wallet["id"])
    before_balance = float(wallet["balance"])

    r = client.post(
        "/api/wallets/txs",
        headers=auth,
        json={"code": code, "wallet_id": wallet["id"], "kind": "withdraw", "amount": 1.0, "sleeve_id": 1},
    )
    # 败方禁成功句：整笔拒写并点名争用
    assert r.status_code == 409, r.text
    assert "争用" in r.text, r.text

    # 正式流水零增、余额零改
    assert _posted_count(client, auth, wallet["id"]) == before_posted
    txs = client.get("/api/wallets/txs", params={"wallet_id": wallet["id"]}, headers=auth).json()
    assert all(t["code"] != code for t in txs)
    wallet_now = next(w for w in client.get("/api/wallets", headers=auth).json() if w["id"] == wallet["id"])
    assert wallet_now["balance"] == before_balance

    # 审计争用痕唯一，且资源键正确
    contends = client.get(
        "/api/audit", params={"action": "withdraw_contended", "limit": 500}, headers=auth
    ).json()
    hits = [row for row in contends if json.loads(row["detail"] or "{}").get("wallet_id") == wallet["id"]]
    assert len(hits) == 1, contends
    meta = json.loads(hits[0]["detail"])
    assert meta["resource"] == resource
    assert meta["code"] == code
    assert meta["holder"] == "admin"
    # 争用者不得同时留成功审计
    success = client.get("/api/audit", params={"action": "wallet_tx", "limit": 500}, headers=auth).json()
    assert all(code not in (row.get("detail") or "") for row in success)

    # 释放后同一钱包可正常小额出金（两段叙述勿混）
    client.post("/api/locks/release", headers=admin_auth, json={"resource": resource})
    ok_code = f"WTX-AFTER-{uuid.uuid4().hex[:8]}"
    r2 = client.post(
        "/api/wallets/txs",
        headers=auth,
        json={"code": ok_code, "wallet_id": wallet["id"], "kind": "withdraw", "amount": 1.0, "sleeve_id": 1},
    )
    assert r2.status_code == 200, r2.text


def test_concurrent_withdraw_never_double_succeeds(client, auth, hot_wallet):
    """并发压测：两笔合计超额，至多一笔落正式，余额不为负（无锁时会双成）。"""
    wallet = hot_wallet
    balance = float(wallet["balance"])
    amount = balance * 0.6  # 2 * amount > balance：串行第二笔必超额，并发争用
    base = f"WTX-RACE-{uuid.uuid4().hex[:8]}"
    codes = [f"{base}-A", f"{base}-B"]

    before_posted = _posted_count(client, auth, wallet["id"])

    barrier = threading.Barrier(2)
    results: list[tuple[int, str]] = []
    lock = threading.Lock()

    def worker(code: str):
        barrier.wait()
        r = client.post(
            "/api/wallets/txs",
            headers=auth,
            json={"code": code, "wallet_id": wallet["id"], "kind": "withdraw", "amount": amount, "sleeve_id": 1},
        )
        with lock:
            results.append((r.status_code, r.text))

    threads = [threading.Thread(target=worker, args=(c,)) for c in codes]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    oks = [x for x in results if x[0] == 200]
    fails = [x for x in results if x[0] != 200]
    # 无锁双成 → 2 个 200；有锁 → 恰 1 个 200
    assert len(oks) == 1, results
    assert len(fails) == 1, results
    # 败方禁成功句：或争用、或超额拒写，均整笔拒写
    assert fails[0][0] == 409, fails[0]
    assert ("争用" in fails[0][1]) or ("超额出金整笔拒写" in fails[0][1]), fails[0][1]

    # 正式流水只增一笔
    assert _posted_count(client, auth, wallet["id"]) - before_posted == 1

    # 余额不为负且等于扣一笔
    wallet_after = next(w for w in client.get("/api/wallets", headers=auth).json() if w["id"] == wallet["id"])
    assert wallet_after["balance"] >= 0
    assert wallet_after["balance"] == pytest.approx(balance - amount)

    # 败方必有对应拒写/争用审计痕
    all_audit = client.get("/api/audit", params={"limit": 500}, headers=auth).json()
    loser_codes = [c for c in codes if c not in [json.loads(o[1]).get("code") for o in oks]]
    related = [
        row
        for row in all_audit
        if row["action"] in ("withdraw_contended", "withdraw_refused")
        and json.loads(row["detail"] or "{}").get("code") in loser_codes
    ]
    assert len(related) == 1, related


def test_race_script_exists():
    assert SCRIPT.exists(), SCRIPT
    text = SCRIPT.read_text(encoding="utf-8")
    assert "race_withdraw_over" in text
    assert "Barrier" in text or "thread" in text
