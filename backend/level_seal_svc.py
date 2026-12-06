"""正式液位与液位封存：单一写路径（策略乙）。

- 目测值只能落影子液位袋（level_shadows），永不直接抬正式点。
- 正式液位点（level_formals）在接通回执校验通过前保持空白。
- 灌入口在「液位接通锁」+ 单事务内执行，回执核验、影子消费、
  正式落点三步原子完成；并发重复灌入只能有一个成功。
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any

from backend import level_gauge_svc, mutex
from backend.policy import audit
from backend.rules import RuleError


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run_row(conn: sqlite3.Connection, run_id: int) -> dict[str, Any] | None:
    r = conn.execute("SELECT * FROM float_runs WHERE id=?", (run_id,)).fetchone()
    return dict(r) if r else None


def latest_shadow(conn: sqlite3.Connection, run_id: int) -> dict[str, Any] | None:
    r = conn.execute(
        "SELECT * FROM level_shadows WHERE run_id=? ORDER BY id DESC LIMIT 1", (run_id,)
    ).fetchone()
    return dict(r) if r else None


def list_shadows(conn: sqlite3.Connection, run_id: int | None = None) -> list[dict[str, Any]]:
    if run_id is None:
        rows = conn.execute("SELECT * FROM level_shadows ORDER BY id DESC LIMIT 100").fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM level_shadows WHERE run_id=? ORDER BY id DESC", (run_id,)
        ).fetchall()
    return [dict(r) for r in rows]


def formal_for_run(conn: sqlite3.Connection, run_id: int) -> dict[str, Any] | None:
    r = conn.execute("SELECT * FROM level_formals WHERE run_id=?", (run_id,)).fetchone()
    return dict(r) if r else None


def list_formals(conn: sqlite3.Connection, run_id: int | None = None) -> list[dict[str, Any]]:
    if run_id is None:
        rows = conn.execute("SELECT * FROM level_formals ORDER BY id DESC LIMIT 100").fetchall()
    else:
        rows = conn.execute("SELECT * FROM level_formals WHERE run_id=? ORDER BY id DESC", (run_id,)).fetchall()
    return [dict(r) for r in rows]


def record_eye_measure(
    conn: sqlite3.Connection,
    *,
    shadow_code: str,
    run_id: int,
    gauge_id: int,
    value_mm: float,
    operator: str,
    note: str = "",
) -> dict[str, Any]:
    """目测只进影子袋；不得写正式点，也不得改运行状态。"""
    run = run_row(conn, run_id)
    if not run:
        raise RuleError("浮选运行不存在")
    gauge = level_gauge_svc.gauge_row(conn, gauge_id)
    if not gauge:
        raise RuleError("液位计不存在")
    if value_mm <= 0:
        raise RuleError("目测液位须大于零")
    dup = conn.execute("SELECT id FROM level_shadows WHERE shadow_code=?", (shadow_code,)).fetchone()
    if dup:
        raise RuleError("影子液位单号重复")
    conn.execute(
        """
        INSERT INTO level_shadows(shadow_code, run_id, gauge_id, value_mm, source, poured, recorded_at, operator)
        VALUES(?,?,?,?, '目测', 0, ?, ?)
        """,
        (shadow_code, run_id, gauge_id, value_mm, _now(), operator),
    )
    conn.commit()
    audit(conn, operator, "level_eye_measure", shadow_code, f"{value_mm}mm（影子袋）")
    return dict(conn.execute("SELECT * FROM level_shadows WHERE shadow_code=?", (shadow_code,)).fetchone())


def pour_formal(
    conn: sqlite3.Connection,
    *,
    level_code: str,
    run_id: int,
    gauge_id: int,
    check_code: str,
    operator: str,
) -> dict[str, Any]:
    """接通回执就绪后，将影子值原子灌入正式液位点。

    先决：唯一接通回执（票号匹配）、最近联检为通过、影子袋有条目、
    该运行尚无正式点。全部校验与写入在同一把「液位接通锁」与同一
    事务中完成，防「假接通」与并发双灌。
    """
    run = run_row(conn, run_id)
    if not run:
        raise RuleError("浮选运行不存在")
    gauge = level_gauge_svc.gauge_row(conn, gauge_id)
    if not gauge:
        raise RuleError("液位计不存在")
    if int(gauge["tank_id"]) != int(run["tank_id"]):
        raise RuleError("液位计与浮选槽不匹配")

    key = level_gauge_svc.lock_key_for(gauge_id)
    mutex.acquire(conn, key, operator, "灌入正式液位")
    try:
        conn.execute("BEGIN IMMEDIATE")
        # 回执核验与正式落点同事务：未通则任何正式点都不落。
        receipt = level_gauge_svc.verified_receipt(conn, gauge_id)
        # 灌入只认调用方指定、且确属该仪表的「通过」联检单，不复用历史放行。
        check = conn.execute(
            "SELECT * FROM level_joint_checks WHERE check_code=? AND gauge_id=?",
            (check_code, gauge_id),
        ).fetchone()
        if not check:
            raise RuleError("联检单不存在或不属于该仪表，禁止灌入正式液位")
        if check["verdict"] != "通过":
            raise RuleError("仪表联检未通过，禁止灌入正式液位")
        shadow = latest_shadow(conn, run_id)
        if not shadow:
            raise RuleError("无影子液位，禁止灌入正式液位")
        if int(shadow["poured"]):
            raise RuleError("影子液位已灌入，禁止重复灌入")
        existing = conn.execute(
            "SELECT id FROM level_formals WHERE run_id=?", (run_id,)
        ).fetchone()
        if existing:
            raise RuleError("该运行已有正式液位，禁止重复灌入")
        conn.execute(
            """
            INSERT INTO level_formals(level_code, run_id, gauge_id, value_mm, receipt_id, shadow_id, recorded_at, operator)
            VALUES(?,?,?,?,?,?,?,?)
            """,
            (
                level_code,
                run_id,
                gauge_id,
                float(shadow["value_mm"]),
                int(receipt["id"]),
                int(shadow["id"]),
                _now(),
                operator,
            ),
        )
        conn.execute("UPDATE level_shadows SET poured=1 WHERE id=?", (int(shadow["id"]),))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        mutex.release(conn, key, operator)
    audit(conn, operator, "level_formal_pour", level_code, f"run={run_id} {shadow['value_mm']}mm")
    return dict(conn.execute("SELECT * FROM level_formals WHERE level_code=?", (level_code,)).fetchone())


def seal_level(
    conn: sqlite3.Connection,
    *,
    seal_code: str,
    run_id: int,
    operator: str,
    note: str = "",
) -> dict[str, Any]:
    """液位封存：只接受已有正式液位点，绝不从影子袋封存。"""
    formal = formal_for_run(conn, run_id)
    if not formal:
        raise RuleError("无正式液位点，禁止液位封存")
    dup = conn.execute("SELECT id FROM level_seals WHERE seal_code=?", (seal_code,)).fetchone()
    if dup:
        raise RuleError("液位封存单号重复")
    exists = conn.execute("SELECT id FROM level_seals WHERE run_id=?", (run_id,)).fetchone()
    if exists:
        raise RuleError("该运行已液位封存")
    conn.execute(
        """
        INSERT INTO level_seals(seal_code, run_id, formal_id, sealed, sealed_at, operator, note)
        VALUES(?,?,?,1,?,?,?)
        """,
        (seal_code, run_id, int(formal["id"]), _now(), operator, note),
    )
    conn.commit()
    audit(conn, operator, "level_seal", seal_code, f"run={run_id}")
    return dict(conn.execute("SELECT * FROM level_seals WHERE seal_code=?", (seal_code,)).fetchone())


def list_seals(conn: sqlite3.Connection, run_id: int | None = None) -> list[dict[str, Any]]:
    if run_id is None:
        rows = conn.execute("SELECT * FROM level_seals ORDER BY id DESC LIMIT 100").fetchall()
    else:
        rows = conn.execute("SELECT * FROM level_seals WHERE run_id=? ORDER BY id DESC", (run_id,)).fetchall()
    return [dict(r) for r in rows]


def run_level_state(conn: sqlite3.Connection, run_id: int) -> dict[str, Any]:
    """液位页读模型：正式点可为空白；目测只出现在影子袋。"""
    shadows = list_shadows(conn, run_id)
    formal = formal_for_run(conn, run_id)
    seal_row = conn.execute("SELECT * FROM level_seals WHERE run_id=?", (run_id,)).fetchone()
    return {
        "run_id": run_id,
        "formal": formal,  # None 即「空白」
        "formal_blank": formal is None,
        "shadows": shadows,
        "seal": dict(seal_row) if seal_row else None,
    }
