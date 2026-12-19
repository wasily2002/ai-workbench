"""值班表（on-call roster）：SLA 升级后把工单自动派给"此刻在班"的人。

口径：
- 班次是 **UTC 朴素时间**的半开区间 `[start_at, end_at)`，与库里其它时间同源；
- 级别 1/2/3 对应 L1 值班 / L2 主管 / L3 管理者代表，与 `tickets_sla.LEVEL_NAMES` 对齐；
- 同一级别同一时刻命中多班次时取 `start_at` 最新的那条（临时顶班能盖住原班次）；
- 没有命中班次 → 不自动派单（返回 None），工单仍按级别留在队列里，等人工 assign。

自动派单只改 `tickets.assignee_id` 并写 `assigned` 事件，不改状态机；人工 assign 永远优先，
下一次升级若命中了新的班次会被覆盖（这是期望行为：升级意味着换人接手）。
"""
from datetime import datetime, timezone

from app.db import get_conn

UTC_FMT = "%Y-%m-%d %H:%M:%S"
LEVELS = (1, 2, 3)


def _now_str(at=None):
    if isinstance(at, str):
        return at
    n = at or datetime.now(timezone.utc)
    return n.replace(tzinfo=None, microsecond=0).strftime(UTC_FMT)


def current_for(conn, level, at=None):
    """某一级别此刻在班的人；没有则 None。"""
    ts = _now_str(at)
    row = conn.execute(
        """SELECT id, level, user_id, start_at, end_at, note FROM oncall_roster
           WHERE level=? AND start_at<=? AND end_at>? ORDER BY start_at DESC, id DESC LIMIT 1""",
        (int(level), ts, ts)).fetchone()
    return dict(row) if row else None


def assignee_for(conn, level, at=None):
    row = current_for(conn, level, at)
    return row["user_id"] if row else None


def snapshot(at=None):
    """状态页/管理台：三级当前在班情况。"""
    ts = _now_str(at)
    out = {"checked_at": ts}
    with get_conn() as conn:
        for lv in LEVELS:
            row = current_for(conn, lv, ts)
            out[str(lv)] = {"user_id": row["user_id"], "start_at": row["start_at"],
                            "end_at": row["end_at"], "note": row["note"]} if row else None
    return out


def add(level, user_id, start_at, end_at, note=""):
    lv = int(level)
    if lv not in LEVELS:
        raise ValueError("bad_level")
    if _now_str(start_at) >= _now_str(end_at):
        raise ValueError("empty_window")
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM users WHERE id=?", (int(user_id),)).fetchone():
            raise LookupError("user_not_found")
        cur = conn.execute(
            "INSERT INTO oncall_roster(level, user_id, start_at, end_at, note) VALUES (?,?,?,?,?)",
            (lv, int(user_id), _now_str(start_at), _now_str(end_at), note or ""))
        conn.commit()
        return {"id": cur.lastrowid, "level": lv, "user_id": int(user_id),
                "start_at": _now_str(start_at), "end_at": _now_str(end_at)}


def list_shifts(level=None, limit=100):
    sql = "SELECT * FROM oncall_roster"
    args = []
    if level:
        sql += " WHERE level=?"
        args.append(int(level))
    sql += " ORDER BY start_at DESC, id DESC LIMIT ?"
    args.append(int(limit))
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]


def remove(shift_id):
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM oncall_roster WHERE id=?", (int(shift_id),))
        conn.commit()
        return cur.rowcount > 0
