"""corkfloat-05 红一：液位计未通仍写正式液位（未通禁写）。

主链路「液位计未通禁用目测顶替」。本用例只走 API：
- 仪表未接通时目测只能进影子袋，正式液位点保持空白；
- 未通时直接灌入正式液位必须被拒；
- 目测值未经接通回执校验，绝不得出现在正式液位点。
"""
from __future__ import annotations

import os
import tempfile
import uuid

import pytest
from fastapi.testclient import TestClient

import app as app_module
from backend.db import bootstrap
from pathlib import Path

_TAG = uuid.uuid4().hex[:6]


@pytest.fixture(scope="module")
def client():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    os.environ["CORKFLOAT_DB"] = tmp.name
    app_module._conn = None
    bootstrap(Path(tmp.name))
    with TestClient(app_module.app) as c:
        yield c


def _h(client: TestClient, user="corker", password="float-demo") -> dict:
    r = client.post("/api/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    return {"X-Token": r.json()["token"]}


def _blank(client: TestClient, h: dict, code: str) -> int:
    r = client.post(
        "/api/blanks",
        headers=h,
        json={"batch_code": f"{code}-{_TAG}", "forest_lot": "红一林班", "grain_count": 500, "nominal_mm": 20.0},
    )
    assert r.status_code == 200, r.text
    return int(r.json()["item"]["id"])


def _open_run(client: TestClient, h: dict, blank_id: int, tank_id: int) -> int:
    r = client.post(
        "/api/float/runs",
        headers=h,
        json={"run_code": f"FR-{_TAG}-{blank_id}-{tank_id}", "blank_id": blank_id, "tank_id": tank_id},
    )
    assert r.status_code == 200, r.text
    return int(r.json()["item"]["id"])


def _gauge_for_tank(client: TestClient, h: dict, tank_id: int) -> int:
    r = client.get("/api/level/gauges", headers=h, params={"tank_id": tank_id})
    assert r.status_code == 200
    items = r.json()["items"]
    assert items
    return int(items[0]["id"])


def _eye(client: TestClient, h: dict, shadow_code: str, run_id: int, gauge_id: int, value_mm: float):
    return client.post(
        "/api/level/eye",
        headers=h,
        json={"shadow_code": shadow_code, "run_id": run_id, "gauge_id": gauge_id, "value_mm": value_mm},
    )


def test_unwired_eye_never_reaches_formal(client):
    h = _h(client)
    blank_id = _blank(client, h, "BLK-R1")
    run_id = _open_run(client, h, blank_id, 1)
    gauge_id = _gauge_for_tank(client, h, 1)

    r = _eye(client, h, f"SH-R1-{_TAG}", run_id, gauge_id, 1820.0)
    assert r.status_code == 200, r.text
    item = r.json()["item"]
    assert item["poured"] == 0
    assert item["source"] == "目测"

    state = client.get(f"/api/level/runs/{run_id}", headers=h).json()["data"]
    assert state["formal"] is None
    assert state["formal_blank"] is True

    # 未通的仪表不得灌入正式液位：直接违反「未通却目测顶正式」。
    r = client.post(
        "/api/level/formal/pour",
        headers=h,
        json={"level_code": f"LVF-R1-{_TAG}", "run_id": run_id, "gauge_id": gauge_id, "check_code": "JC-NONE"},
    )
    assert r.status_code == 400, r.text
    assert "未接通" in r.json()["error"] or "回执" in r.json()["error"]

    state = client.get(f"/api/level/runs/{run_id}", headers=h).json()["data"]
    assert state["formal"] is None


def test_unwired_check_cannot_pass(client):
    h = _h(client)
    gauge_id = _gauge_for_tank(client, h, 2)
    r = client.post(
        "/api/level/checks",
        headers=h,
        json={"check_code": f"JC-R1-FAKE-{_TAG}", "gauge_id": gauge_id, "run_id": None, "verdict": "通过"},
    )
    assert r.status_code == 400, r.text
    assert "未接通" in r.json()["error"]


def test_eye_does_not_touch_formal_or_seal(client):
    h = _h(client)
    blank_id = _blank(client, h, "BLK-R1B")
    run_id = _open_run(client, h, blank_id, 2)
    gauge_id = _gauge_for_tank(client, h, 2)
    r = _eye(client, h, f"SH-R1B-{_TAG}", run_id, gauge_id, 1795.0)
    assert r.status_code == 200, r.text
    assert client.get("/api/level/formals", headers=h, params={"run_id": run_id}).json()["items"] == []
    assert client.get("/api/level/seals", headers=h, params={"run_id": run_id}).json()["items"] == []
    # 影子袋写入也不得把仪表刷成可记。
    view = client.get(f"/api/level/gauges/{gauge_id}/view", headers=h).json()["data"]
    assert view["recordable"] is False
