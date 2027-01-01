"""世界里的游戏系统内核（R227）。

用户口径
--------
「这个系统里边不实现战争功能，但是可以在自己的世界里边建立游戏系统」。
所以这里**不提供任何对抗/杀伤/破坏类模板**，只提供在自己的世界里收集/计时类玩法；
游戏的归属是「世界」（`world_id`）+ 「建它的人」（`owner_id`）：
- 列表按世界隔离，别人的世界里的游戏不会串到你的世界；
- 只有建它的人能改名/删除；
- 分数是「玩出来的」，服务端只做上限校验（防止前端塞一个离谱分数上排行榜）。

模板（`KINDS`）现在只有一个，宁可少而真，也不要摆一堆点进去不能玩的空壳。
"""
from __future__ import annotations

import json
import secrets
import time

KINDS = {
    "collect": {
        "label": "星尘收集",
        "desc": "在限定时间里把自己世界里的星尘捡起来，捡得越多分越高。纯收集，无对抗。",
        "defaults": {"duration_s": 30, "orbs": 18, "world_size": 1000.0},
    },
}

# 分数上限：前端一局最多能拿到的量级之上留一档余量，越界直接拒（防止刷榜）
MAX_SCORE = 5000
MAX_DURATION_MS = 15 * 60 * 1000
# 这些词一律不接受（做了也不许叫战争名）
BANNED_WORDS = ("战争", "击杀", "击落", "开火", "射杀", "屠杀", "血洗", "轰炸", "导弹", "枪")


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def new_gid() -> str:
    return "g_" + secrets.token_hex(3)


def kind_meta(kind: str) -> dict | None:
    return KINDS.get(kind)


def norm_config(kind: str, cfg: dict | None) -> dict:
    """把前端传来的 config 收敛成模板允许的键，并且夹在合理区间里。"""
    base = dict(KINDS[kind]["defaults"])
    cfg = cfg or {}
    if not isinstance(cfg, dict):
        raise ValueError("bad_config")
    for k, v in cfg.items():
        if k not in base:
            continue
        try:
            n = float(v)
        except Exception:
            raise ValueError("bad_config_value")
        if k == "duration_s":
            n = max(10.0, min(180.0, n))
        elif k == "orbs":
            n = max(4.0, min(60.0, n))
        elif k == "world_size":
            n = max(200.0, min(20000.0, n))
        base[k] = n
    return base


def check_name(name: str) -> str:
    name = (name or "").strip()
    if not (1 <= len(name) <= 40):
        raise ValueError("bad_name")
    low = name.lower()
    for w in BANNED_WORDS:
        if w in low:
            raise ValueError("war_not_allowed")
    return name


def create_game(conn, *, world_id: str, owner_id: int, name: str, kind: str,
                config: dict | None = None) -> dict:
    world_id = (world_id or "").strip()
    if not world_id:
        raise ValueError("world_required")
    if kind not in KINDS:
        raise ValueError("unknown_kind")
    name = check_name(name)
    cfg = norm_config(kind, config)
    gid = new_gid()
    for _ in range(5):
        row = conn.execute("SELECT 1 FROM world_games WHERE gid = ?", (gid,)).fetchone()
        if not row:
            break
        gid = new_gid()
    ts = now()
    conn.execute(
        "INSERT INTO world_games(gid, world_id, owner_id, name, kind, config_json, created_at, updated_at) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (gid, world_id, int(owner_id), name, kind, json.dumps(cfg, ensure_ascii=False), ts, ts))
    conn.commit()
    return get_game(conn, gid)


def _row_to_game(row) -> dict:
    d = dict(row)
    try:
        d["config"] = json.loads(d.pop("config_json") or "{}")
    except Exception:
        d["config"] = {}
    d["kind_label"] = KINDS.get(d["kind"], {}).get("label", d["kind"])
    return d


def get_game(conn, gid: str) -> dict | None:
    row = conn.execute("SELECT * FROM world_games WHERE gid = ?", (gid,)).fetchone()
    return _row_to_game(row) if row else None


def list_games(conn, world_id: str | None = None, owner_id: int | None = None) -> list[dict]:
    sql = "SELECT * FROM world_games WHERE 1=1"
    args: list = []
    if world_id:
        sql += " AND world_id = ?"
        args.append(world_id)
    if owner_id:
        sql += " AND owner_id = ?"
        args.append(int(owner_id))
    sql += " ORDER BY id DESC LIMIT 200"
    return [_row_to_game(r) for r in conn.execute(sql, args).fetchall()]


def delete_game(conn, gid: str, uid: int) -> dict:
    g = get_game(conn, gid)
    if not g:
        raise ValueError("not_found")
    if g["owner_id"] != int(uid):
        raise ValueError("forbidden")
    conn.execute("DELETE FROM world_games WHERE gid = ?", (gid,))
    conn.execute("DELETE FROM world_game_runs WHERE gid = ?", (gid,))
    conn.commit()
    return {"ok": True, "gid": gid}


def submit_run(conn, gid: str, uid: int, score: int, duration_ms: int, detail: dict | None = None) -> dict:
    g = get_game(conn, gid)
    if not g:
        raise ValueError("not_found")
    try:
        score = int(score)
        duration_ms = int(duration_ms or 0)
    except Exception:
        raise ValueError("bad_score")
    if score < 0 or score > MAX_SCORE:
        raise ValueError("score_out_of_range")
    if duration_ms > MAX_DURATION_MS:
        raise ValueError("duration_out_of_range")
    conn.execute(
        "INSERT INTO world_game_runs(gid, user_id, score, duration_ms, detail_json, created_at) "
        "VALUES(?,?,?,?,?,?)",
        (gid, int(uid), score, duration_ms, json.dumps(detail or {}, ensure_ascii=False), now()))
    best = max(int(g["best_score"] or 0), score)
    conn.execute("UPDATE world_games SET plays = plays + 1, best_score = ?, updated_at = ? WHERE gid = ?",
                 (best, now(), gid))
    conn.commit()
    return {"ok": True, "score": score, "best_score": best, "plays": int(g["plays"]) + 1,
            "personal_best": personal_best(conn, gid, uid)}


def personal_best(conn, gid: str, uid: int) -> int:
    r = conn.execute("SELECT COALESCE(MAX(score),0) FROM world_game_runs WHERE gid = ? AND user_id = ?",
                     (gid, int(uid))).fetchone()
    return int(r[0] or 0)


def leaderboard(conn, gid: str, limit: int = 10) -> list[dict]:
    # 榜按「每人最好一局」排，否则同一个人刷十局就把榜占满了
    rows = conn.execute(
        """SELECT user_id, MAX(score) AS score, COUNT(*) AS runs, MAX(created_at) AS at
           FROM world_game_runs WHERE gid = ?
           GROUP BY user_id ORDER BY score DESC, at ASC LIMIT ?""",
        (gid, max(1, min(50, int(limit))))).fetchall()
    out, rank = [], 0
    for r in rows:
        rank += 1
        out.append({"rank": rank, "user_id": r["user_id"], "score": int(r["score"]),
                    "runs": int(r["runs"]), "at": r["at"]})
    return out


def stats(conn, world_id: str | None = None) -> dict:
    if world_id:
        g = conn.execute("SELECT COUNT(*) c, COALESCE(SUM(plays),0) p FROM world_games WHERE world_id = ?",
                         (world_id,)).fetchone()
        runs = conn.execute(
            "SELECT COUNT(*) c FROM world_game_runs r JOIN world_games w ON w.gid = r.gid WHERE w.world_id = ?",
            (world_id,)).fetchone()
    else:
        g = conn.execute("SELECT COUNT(*) c, COALESCE(SUM(plays),0) p FROM world_games").fetchone()
        runs = conn.execute("SELECT COUNT(*) c FROM world_game_runs").fetchone()
    return {"games": int(g["c"] or 0), "plays": int(g["p"] or 0), "runs": int(runs["c"] or 0),
            "kinds": {k: v["label"] for k, v in KINDS.items()}}
