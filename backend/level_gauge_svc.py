"""液位计的「接通」事实与联检门禁。

台账只记录仪表接线与否；「接通」不是单看 wired 字段，而是要求
同一时刻存在一条**在并发上唯一生效**的接通回执。回执与联检记录
皆以 gauge_id + 票号维度唯一，后写者必须看到先写者的痕迹。
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any

from backend.rules import RuleError

LOCK_PREFIX = "液位接通锁/"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def gauge_row(conn: sqlite3.Connection, gauge_id: int) -> dict[str, Any] | None:
    r = conn.execute("SELECT * FROM level_gauges WHERE id=?", (gauge_id,)).fetchone()
    return dict(r) if r else None


def gauge_by_code(conn: sqlite3.Connection, gauge_code: str) -> dict[str, Any] | None:
    r = conn.execute("SELECT * FROM level_gauges WHERE gauge_code=?", (gauge_code,)).fetchone()
    return dict(r) if r else None


def list_gauges(conn: sqlite3.Connection, tank_id: int | None = None) -> list[dict[str, Any]]:
    if tank_id is not None:
        rows = conn.execute("SELECT * FROM level_gauges WHERE tank_id=? ORDER BY id", (tank_id,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM level_gauges ORDER BY id").fetchall()
    return [dict(r) for r in rows]


def lock_key_for(gauge_id: int) -> str:
    return f"{LOCK_PREFIX}{int(gauge_id)}"


def receipt_for_gauge(conn: sqlite3.Connection, gauge_id: int) -> dict[str, Any] | None:
    """仅一张有效回执；若同仪表存在多张，视为「假接通」并拒绝。"""
    rows = conn.execute(
        "SELECT * FROM gauge_receipts WHERE gauge_id=? ORDER BY id", (gauge_id,)
    ).fetchall()
    if not rows:
        return None
    if len(rows) > 1:
        raise RuleError("液位计存在多条接通回执，接通状态不唯一")
    return dict(rows[0])


def verified_receipt(conn: sqlite3.Connection, gauge_id: int) -> dict[str, Any]:
    """要求仪表既已接线又有唯一回执，否则一律视为未通。"""
    gauge = gauge_row(conn, gauge_id)
    if not gauge:
        raise RuleError("液位计不存在")
    if not int(gauge.get("wired") or 0):
        raise RuleError("液位计未接通，禁止正式液位写入")
    receipt = receipt_for_gauge(conn, gauge_id)
    if not receipt:
        raise RuleError("液位计缺少接通回执，禁止正式液位写入")
    if receipt["ticket_code"] != gauge["gauge_code"]:
        raise RuleError("接通回执票号与仪表不符，禁止正式液位写入")
    return receipt


def list_receipts(conn: sqlite3.Connection, gauge_id: int | None = None) -> list[dict[str, Any]]:
    if gauge_id is not None:
        rows = conn.execute(
            "SELECT * FROM gauge_receipts WHERE gauge_id=? ORDER BY id DESC", (gauge_id,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM gauge_receipts ORDER BY id DESC LIMIT 80").fetchall()
    return [dict(r) for r in rows]


def connect_gauge(
    conn: sqlite3.Connection,
    *,
    gauge_id: int,
    receipt_code: str,
    ticket_code: str,
    operator: str,
    note: str = "",
) -> dict[str, Any]:
    """接通仪表：写唯一回执并把 wired 置真，全过程在锁内。

    已有回执则拒绝（「假接通」复发）；票号须与仪表编码一致。
    """
    from backend import mutex

    gauge = gauge_row(conn, gauge_id)
    if not gauge:
        raise RuleError("液位计不存在")
    if ticket_code != gauge["gauge_code"]:
        raise RuleError("接通回执票号与仪表不符")
    key = lock_key_for(gauge_id)
    mutex.acquire(conn, key, operator, "接通仪表")
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT id FROM gauge_receipts WHERE gauge_id=?", (gauge_id,)
        ).fetchone()
        if existing:
            raise RuleError("液位计已有接通回执，禁止重复接通")
        conn.execute(
            """
            INSERT INTO gauge_receipts(receipt_code, gauge_id, ticket_code, issued_at, operator, note)
            VALUES(?,?,?,?,?,?)
            """,
            (receipt_code, gauge_id, ticket_code, _now(), operator, note),
        )
        conn.execute(
            "UPDATE level_gauges SET wired=1, status='已接通', last_receipt_at=? WHERE id=?",
            (_now(), gauge_id),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        mutex.release(conn, key, operator)
    return dict(
        conn.execute("SELECT * FROM gauge_receipts WHERE receipt_code=?", (receipt_code,)).fetchone()
    )


def disconnect_gauge(conn: sqlite3.Connection, gauge_id: int, operator: str, reason: str = "") -> None:
    """断开仪表：清空 wired 并撤销回执，锁内完成。"""
    from backend import mutex

    gauge = gauge_row(conn, gauge_id)
    if not gauge:
        raise RuleError("液位计不存在")
    key = lock_key_for(gauge_id)
    mutex.acquire(conn, key, operator, "断开仪表")
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM gauge_receipts WHERE gauge_id=?", (gauge_id,))
        conn.execute(
            "UPDATE level_gauges SET wired=0, status='未接通', last_receipt_at='' WHERE id=?",
            (gauge_id,),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        mutex.release(conn, key, operator)
