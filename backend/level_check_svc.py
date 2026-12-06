"""液位联检：假接通 / 假可记 / 假曲线可用的对账口。

联检的「通过」是对**当前唯一接通回执**的偿付，不缓存历史结论。
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any

from backend import level_gauge_svc
from backend.rules import RuleError


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def latest_check(conn: sqlite3.Connection, gauge_id: int) -> dict[str, Any] | None:
    r = conn.execute(
        "SELECT * FROM level_joint_checks WHERE gauge_id=? ORDER BY id DESC LIMIT 1", (gauge_id,)
    ).fetchone()
    return dict(r) if r else None


def run_check(
    conn: sqlite3.Connection,
    *,
    check_code: str,
    gauge_id: int,
    run_id: int | None,
    verdict: str,
    operator: str,
    note: str = "",
) -> dict[str, Any]:
    """写联检结论。

    - 假接通：仪表尚无唯一回执时判「通过」被拒。
    - 假可记：回执票号与仪表不符（借他人回执）时判「通过」被拒。
    - 假曲线可用：会话历史里的通过结论不参与放行，只看当前回执。
    """
    if verdict not in ("通过", "未通过", "复检中"):
        raise RuleError("联检结论非法")
    gauge = level_gauge_svc.gauge_row(conn, gauge_id)
    if not gauge:
        raise RuleError("液位计不存在")
    dup = conn.execute(
        "SELECT id FROM level_joint_checks WHERE check_code=?", (check_code,)
    ).fetchone()
    if dup:
        raise RuleError("联检单号重复")
    receipt = level_gauge_svc.receipt_for_gauge(conn, gauge_id)
    if verdict == "通过":
        if not receipt:
            raise RuleError("仪表未接通，联检不得判通过")
        if receipt["ticket_code"] != gauge["gauge_code"]:
            raise RuleError("接通回执票号与仪表不符，联检不得判通过")
    conn.execute(
        """
        INSERT INTO level_joint_checks(check_code, gauge_id, run_id, verdict, note, checked_at, operator)
        VALUES(?,?,?,?,?,?,?)
        """,
        (check_code, gauge_id, run_id, verdict, note, _now(), operator),
    )
    conn.commit()
    return dict(
        conn.execute("SELECT * FROM level_joint_checks WHERE check_code=?", (check_code,)).fetchone()
    )


def list_checks(conn: sqlite3.Connection, gauge_id: int | None = None) -> list[dict[str, Any]]:
    if gauge_id is not None:
        rows = conn.execute(
            "SELECT * FROM level_joint_checks WHERE gauge_id=? ORDER BY id DESC", (gauge_id,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM level_joint_checks ORDER BY id DESC LIMIT 80").fetchall()
    return [dict(r) for r in rows]


def gauge_view(conn: sqlite3.Connection, gauge_id: int) -> dict[str, Any]:
    """联检页读模型：接通态只看当前回执，不复用历史结论。"""
    gauge = level_gauge_svc.gauge_row(conn, gauge_id)
    if not gauge:
        raise RuleError("液位计不存在")
    receipt: dict[str, Any] | None = None
    receipt_error = ""
    try:
        receipt = level_gauge_svc.receipt_for_gauge(conn, gauge_id)
    except RuleError as e:
        receipt_error = str(e)
    check = latest_check(conn, gauge_id)
    wired = int(gauge.get("wired") or 0)
    connected = bool(wired and receipt)
    if receipt_error:
        connected = False
    recordable = connected and check is not None and check["verdict"] == "通过"
    return {
        "gauge": gauge,
        "receipt": receipt,
        "receipt_error": receipt_error,
        "last_check": check,
        "connected": connected,
        "recordable": recordable,
    }
