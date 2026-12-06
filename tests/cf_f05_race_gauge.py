"""corkfloat-05 争用面：液位接通锁。

并发下「液位接通锁」必须做到：
- 同一仪表的接通回执只允许一张（双接通只成一个）；
- 同一运行的正式液位点只允许一个（双灌只成一个）；
- 锁被他人持有时，灌入与接通都会被拒。
"""
from __future__ import annotations

import os
import tempfile
import threading
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app as app_module
from backend import level_gauge_svc, level_seal_svc, mutex
from backend.db import bootstrap
from backend.rules import RuleError

_TAG = uuid.uuid4().hex[:6]


def _fresh_db() -> str:
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    os.environ["CORKFLOAT_DB"] = tmp.name
    app_module._conn = None
    bootstrap(Path(tmp.name))
    return tmp.name


@pytest.fixture(scope="module")
def client():
    _fresh_db()
    with TestClient(app_module.app) as c:
        yield c


def _h(client: TestClient) -> dict:
    r = client.post("/api/login", json={"username": "corker", "password": "float-demo"})
    assert r.status_code == 200, r.text
    return {"X-Token": r.json()["token"]}


def _blank(client: TestClient, h: dict, code: str) -> int:
    r = client.post(
        "/api/blanks",
        headers=h,
        json={"batch_code": f"{code}-{_TAG}", "forest_lot": "争用林班", "grain_count": 600, "nominal_mm": 19.0},
    )
    assert r.status_code == 200, r.text
    return int(r.json()["item"]["id"])


def _gauge(client: TestClient, h: dict, tank_id: int) -> int:
    return int(client.get("/api/level/gauges", headers=h, params={"tank_id": tank_id}).json()["items"][0]["id"])


def test_lock_holder_blocks_connect(client):
    """锁被他人持有时，接通流程不得越锁写入。"""
    h = _h(client)
    gauge_id = _gauge(client, h, 3)
    key = level_gauge_svc.lock_key_for(gauge_id)
    c = app_module.conn()
    mutex.acquire(c, key, "夜班仪表工", "抢占")
    try:
        r = client.post(
            "/api/level/gauges/connect",
            headers=h,
            json={"gauge_id": gauge_id, "receipt_code": f"RC-RACE-{_TAG}", "ticket_code": "LV-C3"},
        )
        assert r.status_code == 400, r.text
        assert "占用" in r.json()["error"]
    finally:
        mutex.release(c, key, "夜班仪表工")


def test_single_connect_under_concurrency():
    """双接通并发：唯一回执约束保证只成一个。"""
    # 使用全新库，避免与其他用例共享仪表 1 的回执前置。
    c = bootstrap(Path(_fresh_db()))
    gauge_id = 1
    key = level_gauge_svc.lock_key_for(gauge_id)
    results: list[str] = []
    barrier = threading.Barrier(2)

    def worker(code: str) -> None:
        barrier.wait(timeout=5)
        try:
            level_gauge_svc.connect_gauge(
                c,
                gauge_id=gauge_id,
                receipt_code=code,
                ticket_code="LV-A1",
                operator=code,
            )
            results.append("ok")
        except RuleError:
            results.append("deny")

    threads = [threading.Thread(target=worker, args=(f"RC-RACE-{_TAG}-{i}",)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    receipts = c.execute("SELECT * FROM gauge_receipts WHERE gauge_id=?", (gauge_id,)).fetchall()
    assert len(receipts) <= 1, [dict(r) for r in receipts]
    assert sorted(results) == ["deny", "ok"]


def test_single_pour_under_concurrency(client):
    """双灌并发：同一运行只能落一个正式液位点。"""
    h = _h(client)
    gauge_id = 2
    # 前置：仪表 2 已由其它用例接通；这里显式补接通与通过（若已存在则忽略）。
    client.post(
        "/api/level/gauges/connect",
        headers=h,
        json={"gauge_id": gauge_id, "receipt_code": f"RC-POUR-{_TAG}", "ticket_code": "LV-B2"},
    )
    client.post(
        "/api/level/checks",
        headers=h,
        json={"check_code": f"JC-POUR-{_TAG}", "gauge_id": gauge_id, "run_id": None, "verdict": "通过"},
    )
    blank_id = _blank(client, h, "BLK-RACE-POUR")
    r = client.post(
        "/api/float/runs",
        headers=h,
        json={"run_code": f"FR-RACE-{_TAG}", "blank_id": blank_id, "tank_id": 2},
    )
    assert r.status_code == 200, r.text
    run_id = int(r.json()["item"]["id"])
    client.post(
        "/api/level/eye",
        headers=h,
        json={
            "shadow_code": f"SH-RACE-{_TAG}",
            "run_id": run_id,
            "gauge_id": gauge_id,
            "value_mm": 1805.0,
        },
    )

    c = app_module.conn()
    results: list[str] = []
    barrier = threading.Barrier(2)

    def worker(i: int) -> None:
        barrier.wait(timeout=5)
        try:
            level_seal_svc.pour_formal(
                c,
                level_code=f"LVF-RACE-{_TAG}-{i}",
                run_id=run_id,
                gauge_id=gauge_id,
                check_code=f"JC-POUR-{_TAG}",
                operator=f"racer{i}",
            )
            results.append("ok")
        except (RuleError, Exception):
            results.append("deny")

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    formals = client.get("/api/level/formals", headers=h, params={"run_id": run_id}).json()["items"]
    assert len(formals) <= 1, formals
    assert sorted(results) == ["deny", "ok"]


def test_release_required_for_next_holder(client):
    """锁按持有人区分：非持有人释放被拒，释放后下一持有人可继续。"""
    h = _h(client)
    gauge_id = 3
    key = level_gauge_svc.lock_key_for(gauge_id)
    c = app_module.conn()
    mutex.acquire(c, key, "corker", "接管")
    other = "另一个班组"
    with pytest.raises(RuleError):
        mutex.release(c, key, other)
    mutex.release(c, key, "corker")
    row = mutex.acquire(c, key, other, "复检接管")
    assert row["holder"] == other
    mutex.release(c, key, other)
