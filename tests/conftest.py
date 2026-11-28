"""basispad-12 起笔共享夹具。

每个测试模块使用独立临时库，避免与 tests/test_smoke.py 的模块级库互相污染。
夹具名「超额 withdraw 仍成功」的复现语义见各 feat_* 模块。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("BASISPAD_TEST", "1")

import db as dbmod  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import app  # noqa: E402


@pytest.fixture(scope="module")
def client(request):
    """模块级隔离客户端：每个 feat_* 模块各自一份临时库。"""
    old = dbmod.DB_PATH
    name = request.module.__name__.replace(".", "_")
    db_path = ROOT / "data" / f"test_{name}.db"
    dbmod.DB_PATH = db_path
    if db_path.exists():
        db_path.unlink()
    dbmod.init_db()
    with TestClient(app) as c:
        yield c
    dbmod.DB_PATH = old


def _login(c, username: str, password: str) -> dict:
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture
def auth(client):
    return _login(client, "trader", "trader123")


@pytest.fixture
def admin_auth(client):
    return _login(client, "admin", "admin123")
