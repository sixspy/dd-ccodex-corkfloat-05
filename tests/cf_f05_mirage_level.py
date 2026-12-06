"""corkfloat-05 红二 / 红三：假接通归位、目测不得刷「可记」。

红二：液位页把未通刷成可记 —— 联检页/液位页的读模型
「connected / recordable」只能由当前唯一回执推出，不得用历史通过
结论复用（假曲线可用）。

红三：双目测双成 —— 两个目测单对同一运行都落影子袋可以，但正式
液位点仍空白；重复灌入被拒。

判决口径：所有「通过 / 可记」结论必须能对回到唯一回执，否则一律按
未通处理。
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


def _h(client: TestClient) -> dict:
    r = client.post("/api/login", json={"username": "corker", "password": "float-demo"})
    assert r.status_code == 200, r.text
    return {"X-Token": r.json()["token"]}


def _blank(client: TestClient, h: dict, code: str) -> int:
    r = client.post(
        "/api/blanks",
        headers=h,
        json={"batch_code": f"{code}-{_TAG}", "forest_lot": "红二林班", "grain_count": 800, "nominal_mm": 21.0},
    )
    assert r.status_code == 200, r.text
    return int(r.json()["item"]["id"])


def _run(client: TestClient, h: dict, blank_id: int, tank_id: int) -> int:
    r = client.post(
        "/api/float/runs",
        headers=h,
        json={"run_code": f"FR2-{_TAG}-{blank_id}-{tank_id}", "blank_id": blank_id, "tank_id": tank_id},
    )
    assert r.status_code == 200, r.text
    return int(r.json()["item"]["id"])


def _gauge(client: TestClient, h: dict, tank_id: int) -> int:
    items = client.get("/api/level/gauges", headers=h, params={"tank_id": tank_id}).json()["items"]
    return int(items[0]["id"])


def _connect(client: TestClient, h: dict, gauge_id: int, receipt_code: str, ticket_code: str):
    return client.post(
        "/api/level/gauges/connect",
        headers=h,
        json={"gauge_id": gauge_id, "receipt_code": receipt_code, "ticket_code": ticket_code},
    )


def test_view_unwired_is_not_recordable(client):
    """红二：未接通的仪表，读模型必须 connected=False / recordable=False。"""
    h = _h(client)
    gauge_id = _gauge(client, h, 2)
    view = client.get(f"/api/level/gauges/{gauge_id}/view", headers=h).json()["data"]
    assert view["connected"] is False
    assert view["recordable"] is False
    assert view["receipt"] is None


def test_fake_connect_reuses_other_ticket(client):
    """红二：借他人仪表票号接通，属假接通，必须被拒。"""
    h = _h(client)
    gauge_id = _gauge(client, h, 2)  # LV-B2
    r = _connect(client, h, gauge_id, f"RC-FAKE-{_TAG}", "LV-C3")
    assert r.status_code == 400, r.text
    assert "票号" in r.json()["error"]


def test_connect_then_duplicate_receipt_rejected(client):
    """红二：同一仪表重复接通（双回执）属假接通，第二次必须被拒。"""
    h = _h(client)
    gauge_id = _gauge(client, h, 2)  # LV-B2
    r1 = _connect(client, h, gauge_id, f"RC-B2-1-{_TAG}", "LV-B2")
    assert r1.status_code == 200, r1.text
    r2 = _connect(client, h, gauge_id, f"RC-B2-2-{_TAG}", "LV-B2")
    assert r2.status_code == 400, r2.text
    view = client.get(f"/api/level/gauges/{gauge_id}/view", headers=h).json()["data"]
    assert view["connected"] is True
    assert view["receipt"]["receipt_code"] == f"RC-B2-1-{_TAG}"


def test_recordable_needs_current_pass_not_history(client):
    """红二：接通后历史「未通过」不自动放行；新通过才可记。"""
    h = _h(client)
    gauge_id = _gauge(client, h, 2)
    # 自给接通前置；「未通过」本身不需要回执也能记。
    client.post(
        "/api/level/gauges/connect",
        headers=h,
        json={"gauge_id": gauge_id, "receipt_code": f"RC-HIST-{_TAG}", "ticket_code": "LV-B2"},
    )
    r = client.post(
        "/api/level/checks",
        headers=h,
        json={"check_code": f"JC-B2-FAIL-{_TAG}", "gauge_id": gauge_id, "run_id": None, "verdict": "未通过"},
    )
    assert r.status_code == 200, r.text
    view = client.get(f"/api/level/gauges/{gauge_id}/view", headers=h).json()["data"]
    assert view["connected"] is True
    assert view["recordable"] is False

    r = client.post(
        "/api/level/checks",
        headers=h,
        json={"check_code": f"JC-B2-PASS-{_TAG}", "gauge_id": gauge_id, "run_id": None, "verdict": "通过"},
    )
    assert r.status_code == 200, r.text
    view = client.get(f"/api/level/gauges/{gauge_id}/view", headers=h).json()["data"]
    assert view["recordable"] is True


def test_double_eye_double_pour_rejected(client):
    """红三：双目测可落影子袋，但正式点只许灌一次，第二次被拒。"""
    h = _h(client)
    blank_id = _blank(client, h, "BLK-R3-DOUBLE")
    run_id = _run(client, h, blank_id, 2)
    gauge_id = _gauge(client, h, 2)

    # 本用例自给接通与联检前置，保证可独立运行。
    client.post(
        "/api/level/gauges/connect",
        headers=h,
        json={"gauge_id": gauge_id, "receipt_code": f"RC-R3-{_TAG}", "ticket_code": "LV-B2"},
    )
    client.post(
        "/api/level/checks",
        headers=h,
        json={"check_code": f"JC-R3-{_TAG}", "gauge_id": gauge_id, "run_id": None, "verdict": "通过"},
    )
    for code in (f"SH-R3-A-{_TAG}", f"SH-R3-B-{_TAG}"):
        r = client.post(
            "/api/level/eye",
            headers=h,
            json={"shadow_code": code, "run_id": run_id, "gauge_id": gauge_id, "value_mm": 1810.0},
        )
        assert r.status_code == 200, r.text
    shadows = client.get("/api/level/shadows", headers=h, params={"run_id": run_id}).json()["items"]
    assert len(shadows) == 2

    # 仪表已接通且联检通过（沿用上例的回执与通过结论）。
    r = client.post(
        "/api/level/formal/pour",
        headers=h,
        json={
            "level_code": f"LVF-R3-A-{_TAG}",
            "run_id": run_id,
            "gauge_id": gauge_id,
            "check_code": f"JC-R3-{_TAG}",
        },
    )
    assert r.status_code == 200, r.text
    r2 = client.post(
        "/api/level/formal/pour",
        headers=h,
        json={
            "level_code": f"LVF-R3-B-{_TAG}",
            "run_id": run_id,
            "gauge_id": gauge_id,
            "check_code": f"JC-R3-{_TAG}",
        },
    )
    assert r2.status_code == 400, r2.text
    formals = client.get("/api/level/formals", headers=h, params={"run_id": run_id}).json()["items"]
    assert len(formals) == 1


def test_eye_only_cannot_seal(client):
    """红三：只有目测影子值、无正式点，液位封存必须被拒。"""
    h = _h(client)
    blank_id = _blank(client, h, "BLK-R3-EYESEAL")
    run_id = _run(client, h, blank_id, 3)
    gauge_id = _gauge(client, h, 3)
    r = client.post(
        "/api/level/eye",
        headers=h,
        json={"shadow_code": f"SH-R3-SEAL-{_TAG}", "run_id": run_id, "gauge_id": gauge_id, "value_mm": 1750.0},
    )
    assert r.status_code == 200, r.text
    r = client.post(
        "/api/level/seals", headers=h, json={"seal_code": f"LS-R3-EYESEAL-{_TAG}", "run_id": run_id}
    )
    assert r.status_code == 400, r.text
    assert "正式液位" in r.json()["error"]
