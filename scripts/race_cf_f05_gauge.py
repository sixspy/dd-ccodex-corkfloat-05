"""复现 race_cf_f05_gauge：液位接通锁 / 未通却目测顶正式。

用临时库跑三类场景，逐条打印判定：

  红一  未通仍写正式液位 —— 应被拒，正式点保持空白。
  红二  液位页把未通刷成可记 —— 读模型应 connected=False / recordable=False。
  红三  双目测双成 —— 影子袋可有多条，但正式点灌入只能成一个。

不进入交付库；所有写入落在 NamedTemporaryFile。
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_TAG = uuid.uuid4().hex[:6]
CASES: list[tuple[str, str]] = []


def _check(name: str, ok: bool, detail: str = "") -> None:
    CASES.append((name, "PASS" if ok else "FAIL"))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}{(' — ' + detail) if detail else ''}")


def main() -> int:
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    os.environ["CORKFLOAT_DB"] = tmp.name

    from fastapi.testclient import TestClient

    import app as app_module
    from backend import level_gauge_svc, level_seal_svc
    from backend.db import bootstrap
    from backend.rules import RuleError

    app_module._conn = None
    bootstrap(Path(tmp.name))
    with TestClient(app_module.app) as client:
        login = client.post("/api/login", json={"username": "corker", "password": "float-demo"})
        assert login.status_code == 200, login.text
        h = {"X-Token": login.json()["token"]}

        # --- 红一：未通却目测顶正式 -------------------------------------------------
        blank = client.post(
            "/api/blanks",
            headers=h,
            json={"batch_code": f"RACE-{_TAG}", "forest_lot": "复现", "grain_count": 400, "nominal_mm": 20.0},
        ).json()["item"]
        run = client.post(
            "/api/float/runs",
            headers=h,
            json={"run_code": f"FR-RACE-{_TAG}", "blank_id": blank["id"], "tank_id": 1},
        ).json()["item"]
        gauge_id = client.get("/api/level/gauges", headers=h, params={"tank_id": 1}).json()["items"][0]["id"]
        eye = client.post(
            "/api/level/eye",
            headers=h,
            json={"shadow_code": f"SH-{_TAG}", "run_id": run["id"], "gauge_id": gauge_id, "value_mm": 1800.0},
        )
        _check("红一/目测进影子袋", eye.status_code == 200 and eye.json()["item"]["poured"] == 0)
        run_state = client.get(f"/api/level/runs/{run['id']}", headers=h).json()["data"]
        _check("红一/正式点保持空白", run_state["formal"] is None)
        pour = client.post(
            "/api/level/formal/pour",
            headers=h,
            json={
                "level_code": f"LVF-RACE-{_TAG}",
                "run_id": run["id"],
                "gauge_id": gauge_id,
                "check_code": "NONE",
            },
        )
        _check("红一/未通拒绝灌正式", pour.status_code == 400, pour.json().get("error", ""))

        # --- 红二：未通刷成可记 -----------------------------------------------------
        view = client.get(f"/api/level/gauges/{gauge_id}/view", headers=h).json()["data"]
        _check("红二/未通不可记", view["connected"] is False and view["recordable"] is False)
        fake = client.post(
            "/api/level/gauges/connect",
            headers=h,
            json={"gauge_id": gauge_id, "receipt_code": f"RC-FAKE-{_TAG}", "ticket_code": "LV-C3"},
        )
        _check("红二/借票假接通被拒", fake.status_code == 400, fake.json().get("error", ""))
        ok = client.post(
            "/api/level/gauges/connect",
            headers=h,
            json={"gauge_id": gauge_id, "receipt_code": f"RC-OK-{_TAG}", "ticket_code": "LV-A1"},
        )
        _check("红二/唯一回执接通成功", ok.status_code == 200)
        dup = client.post(
            "/api/level/gauges/connect",
            headers=h,
            json={"gauge_id": gauge_id, "receipt_code": f"RC-DUP-{_TAG}", "ticket_code": "LV-A1"},
        )
        _check("红二/双接通被拒", dup.status_code == 400, dup.json().get("error", ""))
        check = client.post(
            "/api/level/checks",
            headers=h,
            json={"check_code": f"JC-{_TAG}", "gauge_id": gauge_id, "run_id": None, "verdict": "通过"},
        )
        _check("红二/接通后联检判通过", check.status_code == 200)
        view = client.get(f"/api/level/gauges/{gauge_id}/view", headers=h).json()["data"]
        _check("红二/接通且通过才可记", view["connected"] is True and view["recordable"] is True)

        # --- 红三：双目测双成 -------------------------------------------------------
        eye2 = client.post(
            "/api/level/eye",
            headers=h,
            json={"shadow_code": f"SH2-{_TAG}", "run_id": run["id"], "gauge_id": gauge_id, "value_mm": 1802.0},
        )
        _check("红三/第二条目测也入影子袋", eye2.status_code == 200)
        results: list[str] = []
        barrier = threading.Barrier(2)
        c = app_module.conn()

        def worker(i: int) -> None:
            barrier.wait(timeout=5)
            try:
                level_seal_svc.pour_formal(
                    c,
                    level_code=f"LVF-RACE-{_TAG}-{i}",
                    run_id=run["id"],
                    gauge_id=gauge_id,
                    check_code=f"JC-{_TAG}",
                    operator=f"racer{i}",
                )
                results.append("ok")
            except RuleError:
                results.append("deny")
            except Exception as exc:  # noqa: BLE001
                results.append(f"err:{exc}")

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        formals = client.get("/api/level/formals", headers=h, params={"run_id": run["id"]}).json()["items"]
        _check(
            "红三/双灌只成一个",
            len(formals) == 1 and sorted(results) == ["deny", "ok"],
            f"results={results} formals={len(formals)}",
        )
        seal = client.post(
            "/api/level/seals", headers=h, json={"seal_code": f"LS-{_TAG}", "run_id": run["id"]}
        )
        _check("红三/正式点存在后方可液位封存", seal.status_code == 200)

    print("---")
    fails = [name for name, r in CASES if r != "PASS"]
    print(f"{len(CASES) - len(fails)}/{len(CASES)} pass")
    if fails:
        print("FAIL:", ", ".join(fails))
        return 1
    print("PASS race_cf_f05_gauge")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
