"""双请求争用脚本：抢「出金余额互斥」（basispad-12）。

用法：
    PYTHONPATH=backend .venv/bin/python scripts/race_withdraw_over.py

两段：
  1. 确定性争用：管理员在途持 wallet:withdraw:<id> 锁，交易员 withdraw 必 409「争用」+ 审计争用痕。
  2. 并发压测：双线程同抢，至多一人落正式；败方整笔拒写（争用或超额），余额恒不为负。

期望：正式流水至多一笔、余额不为负、败方有对应审计痕。
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("BASISPAD_TEST", "1")

import db as dbmod  # noqa: E402

dbmod.DB_PATH = ROOT / "data" / "race_withdraw_over.db"
if dbmod.DB_PATH.exists():
    dbmod.DB_PATH.unlink()
dbmod.init_db()

from fastapi.testclient import TestClient  # noqa: E402

from app import app  # noqa: E402


def _login(c, username: str, password: str) -> dict:
    tok = c.post("/api/auth/login", json={"username": username, "password": password}).json()["token"]
    return {"Authorization": f"Bearer {tok}"}


def main() -> int:
    ok = True
    with TestClient(app) as c:
        trader = _login(c, "trader", "trader123")
        admin = _login(c, "admin", "admin123")
        wallet = next(w for w in c.get("/api/wallets", headers=trader).json() if w["kind"] == "hot")
        wid = wallet["id"]
        resource = f"wallet:withdraw:{wid}"

        # ---- 第一段：确定性争用 ----
        r = c.post("/api/locks/acquire", headers=admin, json={"resource": resource, "reason": "inflight", "ttl_sec": 30})
        assert r.status_code == 200, r.text
        code_c = f"RACE-CONTEND-{uuid.uuid4().hex[:8]}"
        before_posted = len(
            [t for t in c.get("/api/wallets/txs", params={"wallet_id": wid}, headers=trader).json() if t["status"] == "posted"]
        )
        rc = c.post(
            "/api/wallets/txs",
            headers=trader,
            json={"code": code_c, "wallet_id": wid, "kind": "withdraw", "amount": 1.0, "sleeve_id": 1},
        )
        contends = c.get("/api/audit", params={"action": "withdraw_contended", "limit": 500}, headers=trader).json()
        contends_hit = [x for x in contends if json.loads(x["detail"] or "{}").get("wallet_id") == wid]
        after_posted = len(
            [t for t in c.get("/api/wallets/txs", params={"wallet_id": wid}, headers=trader).json() if t["status"] == "posted"]
        )
        phase1 = (
            rc.status_code == 409
            and "争用" in rc.text
            and after_posted == before_posted
            and len(contends_hit) == 1
        )
        print(f"[确定性争用] 状态={rc.status_code} 争用审计={len(contends_hit)} 正式零增={after_posted == before_posted} -> {'PASS' if phase1 else 'FAIL'}")
        ok = ok and phase1
        c.post("/api/locks/release", headers=admin, json={"resource": resource})

        # ---- 第二段：并发压测 ----
        wallet = next(w for w in c.get("/api/wallets", headers=trader).json() if w["id"] == wid)
        balance = float(wallet["balance"])
        amount = balance * 0.6
        base = f"RACE-{int(time.time() * 1000)}"
        codes = [f"{base}-A", f"{base}-B"]
        posted_before = len(
            [t for t in c.get("/api/wallets/txs", params={"wallet_id": wid}, headers=trader).json() if t["status"] == "posted"]
        )

        barrier = threading.Barrier(2)
        results: list[tuple[int, str]] = []
        lock = threading.Lock()

        def worker(code: str) -> None:
            barrier.wait()
            r = c.post(
                "/api/wallets/txs",
                headers=trader,
                json={"code": code, "wallet_id": wid, "kind": "withdraw", "amount": amount, "sleeve_id": 1},
            )
            with lock:
                results.append((r.status_code, r.text))

        threads = [threading.Thread(target=worker, args=(code,)) for code in codes]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        oks = [x for x in results if x[0] == 200]
        fails = [x for x in results if x[0] != 200]
        wallet_after = next(w for w in c.get("/api/wallets", headers=trader).json() if w["id"] == wid)
        posted_after = len(
            [t for t in c.get("/api/wallets/txs", params={"wallet_id": wid}, headers=trader).json() if t["status"] == "posted"]
        )
        phase2 = (
            len(oks) == 1
            and len(fails) == 1
            and fails[0][0] == 409
            and ("争用" in fails[0][1] or "超额出金整笔拒写" in fails[0][1])
            and posted_after - posted_before == 1
            and wallet_after["balance"] >= 0
        )
        print(f"[并发压测] 成功={len(oks)} 拒绝={len(fails)} 余额后={wallet_after['balance']} 正式增={posted_after - posted_before}")
        for status, text in results:
            print(f"  -> {status}: {text[:110]}")
        print(f"[并发压测] -> {'PASS' if phase2 else 'FAIL'}")
        ok = ok and phase2

    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
