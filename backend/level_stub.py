"""液位计空桩：外接液位仪恒不可用，禁止点火写正式液位。"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from backend.rules import RuleError


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


DEVICE_CODE = "LV-OUT-03"


def stub_status(conn: sqlite3.Connection, gauge_code: str = "") -> dict:
    last = conn.execute("SELECT * FROM level_stub_log ORDER BY id DESC LIMIT 1").fetchone()
    return {
        "device": DEVICE_CODE,
        "gauge": gauge_code,
        "wired": False,
        "last": dict(last) if last else None,
        "hint": "液位仪空桩未接通，目测值只能进影子袋",
    }


def probe_live(conn: sqlite3.Connection, gauge_code: str) -> None:
    msg = "液位仪空桩未接通，禁止自动写入正式液位"
    conn.execute(
        "INSERT INTO level_stub_log(device_code, gauge_code, requested_at, ok, message) VALUES(?,?,?,0,?)",
        (DEVICE_CODE, gauge_code, _now(), msg),
    )
    conn.commit()
    raise RuleError(msg)
