"""物理场景接口（R65）：米制、确定性、可复算。

路由
----
GET    /api/physics/planets                 行星预设（g / 大气 / 辐照度 / extreme）
POST   /api/physics/scenes                  建场景（刚体清单 + 行星 + 天气）
GET    /api/physics/scenes                  列场景
GET    /api/physics/scenes/{id}             看场景与环境
POST   /api/physics/scenes/{id}/step       推进 N 帧，返回终态与 state_hash
DELETE /api/physics/scenes/{id}             删场景
"""

from __future__ import annotations

import json
import secrets

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import physics
from app.db import get_conn

router = APIRouter(prefix="/api/physics", tags=["physics"])


class Body(BaseModel):
    id: str = ""
    kind: str = "object"
    pos: list[float] = Field(default_factory=lambda: [0.0, 0.5, 0.0])
    vel: list[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    size: list[float] = Field(default_factory=lambda: [1.0, 1.0, 1.0])
    mass: float = 1.0
    static: bool = False
    restitution: float = 0.2
    friction: float = 0.6
    drag_k: float | None = None


class SceneBody(BaseModel):
    name: str = ""
    planet: str = "earth"
    dt: float = 1 / 60
    # 只有 /replay 用 ticks（/scenes 建场景时统一从 0 帧起算）
    ticks: int = 60
    weather: dict | None = None
    bodies: list[Body] = Field(default_factory=list)


class StepBody(BaseModel):
    ticks: int = 60
    dt: float | None = None


@router.get("/planets")
def get_planets():
    return {"planets": [{"name": k, **v} for k, v in physics.PLANETS.items()]}


def _norm(body: SceneBody) -> tuple[list[dict], dict]:
    try:
        env = physics.env_for(body.planet, body.weather)
    except ValueError as e:
        raise HTTPException(400, str(e))
    try:
        bodies = [physics.make_body(b.model_dump(exclude_none=True), i)
                  for i, b in enumerate(body.bodies)]
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not bodies:
        raise HTTPException(400, "bodies_required")
    ids = [b["id"] for b in bodies]
    if len(set(ids)) != len(ids):
        raise HTTPException(400, "duplicate_body_id")
    return bodies, env


@router.post("/scenes")
def post_scene(body: SceneBody):
    bodies, env = _norm(body)
    sid = "scn_" + secrets.token_hex(6)
    h = physics.state_hash(bodies)
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO physics_scenes(id, name, planet, dt, ticks, state_hash, bodies_json,"
            " weather_json, env_json) VALUES (?,?,?,?,?,?,?,?,?)",
            (sid, body.name or sid, env["planet"], body.dt, 0, h,
             json.dumps(bodies, ensure_ascii=False),
             json.dumps(body.weather or {}, ensure_ascii=False),
             json.dumps(env, ensure_ascii=False)))
        conn.commit()
    return {"id": sid, "planet": env["planet"], "env": env, "bodies": bodies,
            "state_hash": h, "ticks": 0}


@router.get("/scenes")
def get_scenes(planet: str = "", limit: int = 20):
    sql = "SELECT id, name, planet, dt, ticks, state_hash, updated_at FROM physics_scenes"
    args: list = []
    if planet:
        sql += " WHERE planet=?"
        args.append(planet)
    sql += " ORDER BY updated_at DESC LIMIT ?"
    args.append(int(limit))
    with get_conn() as conn:
        return {"scenes": [dict(r) for r in conn.execute(sql, args).fetchall()]}


@router.get("/scenes/{sid}")
def get_scene(sid: str):
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM physics_scenes WHERE id=?", (sid,)).fetchone()
    if not r:
        raise HTTPException(404, "scene_not_found")
    d = dict(r)
    d["bodies"] = json.loads(d.pop("bodies_json"))
    d["env"] = json.loads(d.pop("env_json") or "{}")
    d["weather"] = json.loads(d.pop("weather_json") or "{}")
    return d


@router.post("/scenes/{sid}/step")
def post_step(sid: str, body: StepBody):
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM physics_scenes WHERE id=?", (sid,)).fetchone()
        if not r:
            raise HTTPException(404, "scene_not_found")
        row = dict(r)
        bodies = json.loads(row["bodies_json"])
        env = json.loads(row["env_json"] or "{}")
        dt = float(body.dt or row["dt"] or 1 / 60)
        try:
            res = physics.simulate(bodies, env, int(body.ticks), dt)
        except ValueError as e:
            raise HTTPException(400, str(e))
        ticks = int(row["ticks"] or 0) + res["ticks"]
        conn.execute("UPDATE physics_scenes SET bodies_json=?, ticks=?, state_hash=?,"
                     " updated_at=datetime('now') WHERE id=?",
                     (json.dumps(res["bodies"], ensure_ascii=False), ticks,
                      res["state_hash"], sid))
        conn.commit()
    return {"id": sid, "planet": env.get("planet"), "ticks": ticks, "dt": dt,
            "state_hash": res["state_hash"], "lowest_m": res["lowest_m"],
            "fastest_ms": res["fastest_ms"], "bodies": res["bodies"], "env": env}


@router.delete("/scenes/{sid}")
def delete_scene(sid: str):
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM physics_scenes WHERE id=?", (sid,))
        conn.commit()
    if not cur.rowcount:
        raise HTTPException(404, "scene_not_found")
    return {"deleted": sid}


@router.post("/replay")
def post_replay(body: SceneBody):
    """不落库，直接跑一遍并回 hash —— 给"别人复算我的结果"用。"""
    bodies, env = _norm(body)
    # 不能用 `body.ticks or 60`：0 是 falsy，会让"显式传 0"静默变成 60 帧。
    ticks = int(body.ticks)
    if not 1 <= ticks <= 3600:
        raise HTTPException(400, "ticks_out_of_range")
    res = physics.simulate(bodies, env, ticks, body.dt)
    return {"state_hash": res["state_hash"], "ticks": ticks, "lowest_m": res["lowest_m"],
            "fastest_ms": res["fastest_ms"], "bodies": res["bodies"], "env": env}
