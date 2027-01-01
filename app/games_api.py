"""世界里的游戏系统 API（R227）。

路由
----
GET  /api/games/kinds                  游戏模板（现在只有「星尘收集」）
GET  /api/games?world_id=&owner_id=     按世界/按人列游戏
GET  /api/games/stats?world_id=         世界维度统计
POST /api/games                        在世界里建游戏（要登录）
GET  /api/games/{gid}                  单个游戏 + 我的最好成绩
DELETE /api/games/{gid}                删游戏（只有建它的人）
POST /api/games/{gid}/score            提交一局成绩（要登录）
GET  /api/games/{gid}/scores           排行榜（每人最好一局）

写接口一律要求登录；不提供任何对抗/杀伤类模板（见 app/games.py 的 BANNED_WORDS）。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from app import games as gm
from app.auth import resolve_user
from app.db import get_conn

router = APIRouter()


def _uid(request: Request) -> int:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        uid = resolve_user(auth.split(" ", 1)[1].strip())
        if uid:
            return int(uid)
    xid = request.headers.get("x-user-id", "")
    if xid:
        try:
            return int(xid)
        except Exception:
            pass
    return 0


def _need_uid(request: Request) -> int:
    uid = _uid(request)
    if not uid:
        raise HTTPException(401, "login_required")
    return uid


def _bad(e: ValueError):
    code = str(e) or "bad_request"
    status = {"not_found": 404, "forbidden": 403, "world_required": 400,
              "unknown_kind": 400, "bad_name": 400, "war_not_allowed": 400}.get(code, 400)
    raise HTTPException(status, code)


@router.get("/api/games/kinds")
def kinds():
    return {"items": [{"kind": k, **{kk: vv for kk, vv in v.items()}} for k, v in gm.KINDS.items()],
            "war_allowed": False,
            "note": "本系统不实现战争功能；这些模板都是收集/计时类，游戏挂在自己的世界里。"}


@router.get("/api/games")
def list_games(world_id: str | None = Query(None), owner_id: int | None = Query(None)):
    with get_conn() as c:
        items = gm.list_games(c, world_id=world_id, owner_id=owner_id)
        return {"items": items, "count": len(items), "war_allowed": False}


@router.get("/api/games/stats")
def game_stats(world_id: str | None = Query(None)):
    with get_conn() as c:
        return gm.stats(c, world_id)


@router.post("/api/games")
async def create_game(request: Request):
    uid = _need_uid(request)
    body = await request.json()
    with get_conn() as c:
        try:
            g = gm.create_game(c, world_id=body.get("world_id", ""), owner_id=uid,
                               name=body.get("name", ""), kind=body.get("kind", ""),
                               config=body.get("config") or {})
        except ValueError as e:
            _bad(e)
        return g


@router.get("/api/games/{gid}")
def get_game(gid: str, request: Request):
    uid = _uid(request)
    with get_conn() as c:
        g = gm.get_game(c, gid)
        if not g:
            raise HTTPException(404, "not_found")
        g["personal_best"] = gm.personal_best(c, gid, uid) if uid else 0
        g["leaderboard"] = gm.leaderboard(c, gid, 5)
        return g


@router.delete("/api/games/{gid}")
def delete_game(gid: str, request: Request):
    uid = _need_uid(request)
    with get_conn() as c:
        try:
            return gm.delete_game(c, gid, uid)
        except ValueError as e:
            _bad(e)


@router.post("/api/games/{gid}/score")
async def post_score(gid: str, request: Request):
    uid = _need_uid(request)
    body = await request.json()
    with get_conn() as c:
        try:
            out = gm.submit_run(c, gid, uid, body.get("score", 0),
                                body.get("duration_ms", 0), body.get("detail") or {})
        except ValueError as e:
            _bad(e)
        out["leaderboard"] = gm.leaderboard(c, gid, 10)
        return out


@router.get("/api/games/{gid}/scores")
def scores(gid: str, limit: int = Query(10, ge=1, le=50)):
    with get_conn() as c:
        if not gm.get_game(c, gid):
            raise HTTPException(404, "not_found")
        return {"gid": gid, "items": gm.leaderboard(c, gid, limit)}
