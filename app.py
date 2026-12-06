"""corkfloat · 软木塞浮选分选台 FastAPI 入口。"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend import (
    aperture_flow,
    blank_flow,
    cork_ref,
    density_stub,
    float_seal_flow,
    identity,
    level_check_svc,
    level_gauge_svc,
    level_seal_svc,
    level_stub,
    mutex,
    optic_stub,
    reports_svc,
    ship_flow,
    stack_flow,
    steam_flow,
    store,
)
from backend.db import bootstrap
from backend.rules import RuleError

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend"

app = FastAPI(title="软木塞浮选分选台", version="1.0.0")
_conn: sqlite3.Connection | None = None


def conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = bootstrap()
    return _conn


@app.on_event("startup")
def _startup() -> None:
    conn()


def _token(authorization: str | None = None, x_token: str | None = None) -> str | None:
    if x_token:
        return x_token
    if authorization and authorization.lower().startswith("bearer "):
        return authorization.split(" ", 1)[1].strip()
    return None


def _user(authorization: str | None = None, x_token: str | None = None, write: bool = False):
    try:
        return identity.require(_token(authorization, x_token), write=write)
    except PermissionError as e:
        raise HTTPException(401, str(e)) from e


@app.exception_handler(RuleError)
async def _rule_err(_: Request, exc: RuleError):
    return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


@app.exception_handler(PermissionError)
async def _perm_err(_: Request, exc: PermissionError):
    return JSONResponse({"ok": False, "error": str(exc)}, status_code=401)


class LoginBody(BaseModel):
    username: str
    password: str


@app.post("/api/login")
def api_login(body: LoginBody):
    try:
        return {"ok": True, **identity.login(conn(), body.username, body.password)}
    except PermissionError as e:
        raise HTTPException(401, str(e)) from e


@app.post("/api/logout")
def api_logout(authorization: str | None = Header(None), x_token: str | None = Header(None)):
    identity.logout(_token(authorization, x_token))
    return {"ok": True}


@app.get("/api/me")
def api_me(authorization: str | None = Header(None), x_token: str | None = Header(None)):
    u = identity.current(_token(authorization, x_token))
    if not u:
        raise HTTPException(401, "未登录")
    return {"ok": True, "user": u}


@app.get("/api/health")
def api_health():
    n = conn().execute("SELECT COUNT(*) AS c FROM cork_blanks").fetchone()["c"]
    return {"ok": True, "blanks": n, "product": "corkfloat", "port_hint": 13540}


@app.get("/api/dashboard")
def api_dashboard(authorization: str | None = Header(None), x_token: str | None = Header(None)):
    _user(authorization, x_token)
    return {"ok": True, "data": reports_svc.dashboard(conn())}


@app.get("/api/handbook")
def api_handbook(authorization: str | None = Header(None), x_token: str | None = Header(None)):
    _user(authorization, x_token)
    return {"ok": True, "data": reports_svc.handbook(conn())}


@app.get("/api/ref/density")
def api_ref_density(authorization: str | None = Header(None), x_token: str | None = Header(None)):
    _user(authorization, x_token)
    return {"ok": True, "bands": cork_ref.DENSITY_BANDS}


@app.get("/api/ref/aperture")
def api_ref_aperture(authorization: str | None = Header(None), x_token: str | None = Header(None)):
    _user(authorization, x_token)
    return {"ok": True, "table": cork_ref.NOMINAL_APERTURE_TABLE[:60]}


@app.get("/api/blanks")
def api_list_blanks(authorization: str | None = Header(None), x_token: str | None = Header(None), status: str | None = None):
    _user(authorization, x_token)
    return {"ok": True, "items": blank_flow.list_blanks(conn(), status)}


class BlankRegister(BaseModel):
    batch_code: str
    forest_lot: str
    grain_count: int
    nominal_mm: float
    note: str = ""
    origin_year: int = 2024


@app.post("/api/blanks")
def api_register_blank(
    body: BlankRegister,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    u = _user(authorization, x_token, write=True)
    item = blank_flow.register_blank(
        conn(),
        batch_code=body.batch_code,
        forest_lot=body.forest_lot,
        grain_count=body.grain_count,
        nominal_mm=body.nominal_mm,
        operator=u["username"],
        note=body.note,
        origin_year=body.origin_year,
    )
    return {"ok": True, "item": item}


@app.post("/api/blanks/{blank_id}/ready")
def api_blank_ready(
    blank_id: int,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    u = _user(authorization, x_token, write=True)
    return {"ok": True, "item": blank_flow.promote_blank_status(conn(), blank_id, u["username"])}


@app.get("/api/blanks/{blank_id}")
def api_blank_detail(
    blank_id: int,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    _user(authorization, x_token)
    return {"ok": True, "data": reports_svc.blank_report(conn(), blank_id)}


@app.get("/api/tanks")
def api_tanks(authorization: str | None = Header(None), x_token: str | None = Header(None)):
    _user(authorization, x_token)
    return {"ok": True, "items": float_seal_flow.list_tanks(conn())}


@app.get("/api/float/runs")
def api_float_runs(
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
    blank_id: int | None = None,
):
    _user(authorization, x_token)
    return {"ok": True, "items": float_seal_flow.list_runs(conn(), blank_id)}


class FloatOpen(BaseModel):
    run_code: str
    blank_id: int
    tank_id: int


@app.post("/api/float/runs")
def api_float_open(
    body: FloatOpen,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    u = _user(authorization, x_token, write=True)
    item = float_seal_flow.open_float_run(
        conn(), run_code=body.run_code, blank_id=body.blank_id, tank_id=body.tank_id, operator=u["username"]
    )
    return {"ok": True, "item": item}


class SealDraft(BaseModel):
    seal_code: str
    run_id: int
    measured_rd: float
    density_grade: str
    note: str = ""


@app.post("/api/float/seals")
def api_seal_draft(
    body: SealDraft,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    u = _user(authorization, x_token, write=True)
    item = float_seal_flow.record_seal_draft(
        conn(),
        seal_code=body.seal_code,
        run_id=body.run_id,
        measured_rd=body.measured_rd,
        density_grade=body.density_grade,
        operator=u["username"],
        note=body.note,
    )
    return {"ok": True, "item": item}


@app.post("/api/float/seals/{seal_id}/finalize")
def api_seal_final(
    seal_id: int,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    u = _user(authorization, x_token, write=True)
    return {"ok": True, "item": float_seal_flow.finalize_seal(conn(), seal_id, u["username"])}


@app.get("/api/float/seals")
def api_list_seals(
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
    blank_id: int | None = None,
):
    _user(authorization, x_token)
    return {"ok": True, "items": float_seal_flow.list_seals(conn(), blank_id)}


class PickDraft(BaseModel):
    pick_code: str
    blank_id: int
    target_mm: float
    measured_mm: float
    ovality_pct: float


@app.post("/api/aperture/picks")
def api_pick_draft(
    body: PickDraft,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    u = _user(authorization, x_token, write=True)
    item = aperture_flow.create_pick_draft(
        conn(),
        pick_code=body.pick_code,
        blank_id=body.blank_id,
        target_mm=body.target_mm,
        measured_mm=body.measured_mm,
        ovality_pct=body.ovality_pct,
        operator=u["username"],
    )
    return {"ok": True, "item": item}


@app.post("/api/aperture/picks/{pick_id}/formal")
def api_pick_formal(
    pick_id: int,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    u = _user(authorization, x_token, write=True)
    return {"ok": True, "item": aperture_flow.promote_pick_formal(conn(), pick_id, u["username"])}


@app.get("/api/aperture/picks")
def api_list_picks(
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
    blank_id: int | None = None,
):
    _user(authorization, x_token)
    return {"ok": True, "items": aperture_flow.list_picks(conn(), blank_id)}


class SteamOpen(BaseModel):
    batch_code: str
    blank_id: int
    pick_id: int
    minutes: int = Field(ge=15)
    temp_c: float = Field(ge=95)
    note: str = ""


@app.post("/api/steam/batches")
def api_steam_open(
    body: SteamOpen,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    u = _user(authorization, x_token, write=True)
    item = steam_flow.open_steam_batch(
        conn(),
        batch_code=body.batch_code,
        blank_id=body.blank_id,
        pick_id=body.pick_id,
        minutes=body.minutes,
        temp_c=body.temp_c,
        operator=u["username"],
        note=body.note,
    )
    return {"ok": True, "item": item}


@app.post("/api/steam/batches/{batch_id}/close")
def api_steam_close(
    batch_id: int,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    u = _user(authorization, x_token, write=True)
    return {"ok": True, "item": steam_flow.close_steam_batch(conn(), batch_id, u["username"])}


@app.get("/api/steam/batches")
def api_list_steam(authorization: str | None = Header(None), x_token: str | None = Header(None)):
    _user(authorization, x_token)
    return {"ok": True, "items": steam_flow.list_steam(conn())}


class StackPlace(BaseModel):
    stack_code: str
    blank_id: int
    steam_batch_id: int
    bay_code: str
    grain_total: int


@app.post("/api/stacks")
def api_stack_place(
    body: StackPlace,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    u = _user(authorization, x_token, write=True)
    item = stack_flow.place_stack(
        conn(),
        stack_code=body.stack_code,
        blank_id=body.blank_id,
        steam_batch_id=body.steam_batch_id,
        bay_code=body.bay_code,
        grain_total=body.grain_total,
        operator=u["username"],
    )
    return {"ok": True, "item": item}


@app.get("/api/stacks")
def api_list_stacks(authorization: str | None = Header(None), x_token: str | None = Header(None)):
    _user(authorization, x_token)
    return {"ok": True, "items": stack_flow.list_stacks(conn())}


class ShipBody(BaseModel):
    order_code: str
    stack_id: int
    grains_out: int
    customer: str


@app.post("/api/ship/orders")
def api_ship(
    body: ShipBody,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    u = _user(authorization, x_token, write=True)
    item = ship_flow.ship_deduct(
        conn(),
        order_code=body.order_code,
        stack_id=body.stack_id,
        grains_out=body.grains_out,
        customer=body.customer,
        operator=u["username"],
    )
    return {"ok": True, "item": item}


@app.get("/api/ship/orders")
def api_ship_list(authorization: str | None = Header(None), x_token: str | None = Header(None)):
    _user(authorization, x_token)
    return {"ok": True, "items": ship_flow.list_orders(conn())}


@app.get("/api/stubs/density")
def api_stub_density(authorization: str | None = Header(None), x_token: str | None = Header(None)):
    _user(authorization, x_token)
    return {"ok": True, "data": density_stub.stub_status(conn())}


@app.post("/api/stubs/density/probe")
def api_stub_density_probe(authorization: str | None = Header(None), x_token: str | None = Header(None)):
    _user(authorization, x_token, write=True)
    density_stub.probe_live(conn())
    return {"ok": True}


@app.get("/api/stubs/optic")
def api_stub_optic(authorization: str | None = Header(None), x_token: str | None = Header(None)):
    _user(authorization, x_token)
    return {"ok": True, "data": optic_stub.stub_status(conn())}


@app.post("/api/stubs/optic/capture")
def api_stub_optic_cap(authorization: str | None = Header(None), x_token: str | None = Header(None)):
    _user(authorization, x_token, write=True)
    optic_stub.capture_aperture(conn())
    return {"ok": True}


@app.get("/api/locks")
def api_locks(authorization: str | None = Header(None), x_token: str | None = Header(None)):
    _user(authorization, x_token)
    return {"ok": True, "items": mutex.list_locks(conn())}


class LockBody(BaseModel):
    lock_key: str
    note: str = ""


@app.post("/api/locks/acquire")
def api_lock_acquire(
    body: LockBody,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    u = _user(authorization, x_token, write=True)
    return {"ok": True, "item": mutex.acquire(conn(), body.lock_key, u["username"], body.note)}


@app.post("/api/locks/release")
def api_lock_release(
    body: LockBody,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    u = _user(authorization, x_token, write=True)
    mutex.release(conn(), body.lock_key, u["username"])
    return {"ok": True}


@app.get("/api/level/gauges")
def api_level_gauges(
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
    tank_id: int | None = None,
):
    _user(authorization, x_token)
    return {"ok": True, "items": level_gauge_svc.list_gauges(conn(), tank_id)}


class GaugeConnect(BaseModel):
    gauge_id: int
    receipt_code: str
    ticket_code: str
    note: str = ""


@app.post("/api/level/gauges/connect")
def api_level_connect(
    body: GaugeConnect,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    u = _user(authorization, x_token, write=True)
    item = level_gauge_svc.connect_gauge(
        conn(),
        gauge_id=body.gauge_id,
        receipt_code=body.receipt_code,
        ticket_code=body.ticket_code,
        operator=u["username"],
        note=body.note,
    )
    return {"ok": True, "item": item}


class GaugeDisconnect(BaseModel):
    gauge_id: int
    reason: str = ""


@app.post("/api/level/gauges/disconnect")
def api_level_disconnect(
    body: GaugeDisconnect,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    u = _user(authorization, x_token, write=True)
    level_gauge_svc.disconnect_gauge(conn(), body.gauge_id, u["username"], body.reason)
    return {"ok": True}


@app.get("/api/level/gauges/{gauge_id}/receipts")
def api_level_receipts(
    gauge_id: int,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    _user(authorization, x_token)
    return {"ok": True, "items": level_gauge_svc.list_receipts(conn(), gauge_id)}


@app.get("/api/level/gauges/{gauge_id}/view")
def api_level_view(
    gauge_id: int,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    _user(authorization, x_token)
    return {"ok": True, "data": level_check_svc.gauge_view(conn(), gauge_id)}


class LevelCheckBody(BaseModel):
    check_code: str
    gauge_id: int
    run_id: int | None = None
    verdict: str
    note: str = ""


@app.post("/api/level/checks")
def api_level_check(
    body: LevelCheckBody,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    u = _user(authorization, x_token, write=True)
    item = level_check_svc.run_check(
        conn(),
        check_code=body.check_code,
        gauge_id=body.gauge_id,
        run_id=body.run_id,
        verdict=body.verdict,
        operator=u["username"],
        note=body.note,
    )
    return {"ok": True, "item": item}


@app.get("/api/level/checks")
def api_level_checks(
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
    gauge_id: int | None = None,
):
    _user(authorization, x_token)
    return {"ok": True, "items": level_check_svc.list_checks(conn(), gauge_id)}


class EyeMeasureBody(BaseModel):
    shadow_code: str
    run_id: int
    gauge_id: int
    value_mm: float
    note: str = ""


@app.post("/api/level/eye")
def api_level_eye(
    body: EyeMeasureBody,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    u = _user(authorization, x_token, write=True)
    item = level_seal_svc.record_eye_measure(
        conn(),
        shadow_code=body.shadow_code,
        run_id=body.run_id,
        gauge_id=body.gauge_id,
        value_mm=body.value_mm,
        operator=u["username"],
        note=body.note,
    )
    return {"ok": True, "item": item}


class PourBody(BaseModel):
    level_code: str
    run_id: int
    gauge_id: int
    check_code: str


@app.post("/api/level/formal/pour")
def api_level_pour(
    body: PourBody,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    u = _user(authorization, x_token, write=True)
    item = level_seal_svc.pour_formal(
        conn(),
        level_code=body.level_code,
        run_id=body.run_id,
        gauge_id=body.gauge_id,
        check_code=body.check_code,
        operator=u["username"],
    )
    return {"ok": True, "item": item}


@app.get("/api/level/formals")
def api_level_formals(
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
    run_id: int | None = None,
):
    _user(authorization, x_token)
    return {"ok": True, "items": level_seal_svc.list_formals(conn(), run_id)}


@app.get("/api/level/shadows")
def api_level_shadows(
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
    run_id: int | None = None,
):
    _user(authorization, x_token)
    return {"ok": True, "items": level_seal_svc.list_shadows(conn(), run_id)}


class LevelSealBody(BaseModel):
    seal_code: str
    run_id: int
    note: str = ""


@app.post("/api/level/seals")
def api_level_seal(
    body: LevelSealBody,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    u = _user(authorization, x_token, write=True)
    item = level_seal_svc.seal_level(
        conn(), seal_code=body.seal_code, run_id=body.run_id, operator=u["username"], note=body.note
    )
    return {"ok": True, "item": item}


@app.get("/api/level/seals")
def api_level_seals(
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
    run_id: int | None = None,
):
    _user(authorization, x_token)
    return {"ok": True, "items": level_seal_svc.list_seals(conn(), run_id)}


@app.get("/api/level/runs/{run_id}")
def api_level_run_state(
    run_id: int,
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
):
    _user(authorization, x_token)
    return {"ok": True, "data": level_seal_svc.run_level_state(conn(), run_id)}


@app.get("/api/stubs/level")
def api_stub_level(
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
    gauge_code: str = "",
):
    _user(authorization, x_token)
    return {"ok": True, "data": level_stub.stub_status(conn(), gauge_code)}


@app.post("/api/stubs/level/probe")
def api_stub_level_probe(
    authorization: str | None = Header(None),
    x_token: str | None = Header(None),
    gauge_code: str = "",
):
    _user(authorization, x_token, write=True)
    level_stub.probe_live(conn(), gauge_code)
    return {"ok": True}


@app.get("/api/search")
def api_search(q: str, authorization: str | None = Header(None), x_token: str | None = Header(None)):
    _user(authorization, x_token)
    return {"ok": True, "items": store.search_blanks(conn(), q)}


@app.get("/api/yard/summary")
def api_yard(authorization: str | None = Header(None), x_token: str | None = Header(None)):
    _user(authorization, x_token)
    return {"ok": True, "items": reports_svc.yard_summary(conn())}


@app.get("/")
def index_page():
    return FileResponse(FRONTEND / "index.html")


app.mount("/static", StaticFiles(directory=FRONTEND), name="static")