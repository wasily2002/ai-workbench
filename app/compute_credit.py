"""算力外包的积分账本（R22）：**不发币**，只发可撤销、不可转移的贡献分。

规则（写死在代码里，避免口径漂移）：
- 任务通过：`+units`（units 由 spec 难度给定，129² 高程瓦片 = 1 分）
- 抽中重算且一致：`+1` 额外奖励（被抽查通过比不被抽查更值得鼓励，否则大家怕抽查）
- 重算不一致：本次不加分，并把该节点 `failed += 1`、抽样率回到 100%
- 被驳回（未领单 / 冒名 / 超时）：`-units`，最低到 0（不做负余额，避免「欠分」这种金融语义）

余额同时写进 `compute_nodes.credit`，排行直接读它，不扫账本。
"""

from __future__ import annotations

from app.db import get_conn


def ensure_node(node_id: str, label: str = "", public_key: str = "") -> dict:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM compute_nodes WHERE node_id=?", (node_id,)).fetchone()
        if not row:
            conn.execute(
                "INSERT INTO compute_nodes(node_id, label, public_key, last_seen) VALUES (?,?,?,datetime('now'))",
                (node_id, label, public_key))
            conn.commit()
            row = conn.execute("SELECT * FROM compute_nodes WHERE node_id=?", (node_id,)).fetchone()
        elif public_key and not row["public_key"]:
            conn.execute("UPDATE compute_nodes SET public_key=?, last_seen=datetime('now') WHERE node_id=?",
                         (public_key, node_id))
            conn.commit()
            row = conn.execute("SELECT * FROM compute_nodes WHERE node_id=?", (node_id,)).fetchone()
    return dict(row)


def balance(node_id: str) -> int:
    with get_conn() as conn:
        row = conn.execute("SELECT credit FROM compute_nodes WHERE node_id=?", (node_id,)).fetchone()
    return int(row["credit"]) if row else 0


def award(node_id: str, delta: int, reason: str, task_id: int | None = None, detail: str = "") -> int:
    """记一笔积分，返回记完后的余额。delta 为负时不允许把余额压到 0 以下。"""
    with get_conn() as conn:
        row = conn.execute("SELECT credit FROM compute_nodes WHERE node_id=?", (node_id,)).fetchone()
        cur = int(row["credit"]) if row else 0
        new = max(0, cur + int(delta))
        conn.execute("INSERT INTO compute_credits(node_id, delta, balance, reason, task_id, detail) "
                     "VALUES (?,?,?,?,?,?)", (node_id, new - cur, new, reason, task_id, detail))
        conn.execute("UPDATE compute_nodes SET credit=?, last_seen=datetime('now') WHERE node_id=?",
                     (new, node_id))
        conn.commit()
    return new


def record_submission(node_id: str, passed: bool, units: int, reason: str, task_id: int,
                      sample_rate: float, detail: str = "") -> dict:
    """一次提交同时更新信誉与积分：信誉决定以后被抽查的概率，积分决定能不能换额度。"""
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM compute_nodes WHERE node_id=?", (node_id,)).fetchone()
        if not row:
            conn.execute("INSERT INTO compute_nodes(node_id, last_seen) VALUES (?,datetime('now'))", (node_id,))
            row = conn.execute("SELECT * FROM compute_nodes WHERE node_id=?", (node_id,)).fetchone()
        submitted = int(row["submitted"]) + 1
        passed_n = int(row["passed"]) + (1 if passed else 0)
        failed_n = int(row["failed"]) + (0 if passed else 1)
        conn.execute("UPDATE compute_nodes SET submitted=?, passed=?, failed=?, sample_rate=?, "
                     "last_seen=datetime('now') WHERE node_id=?",
                     (submitted, passed_n, failed_n, float(sample_rate), node_id))
        conn.commit()
    delta = units if passed else -units
    bal = award(node_id, delta, reason, task_id, detail)
    return {"node_id": node_id, "passed": passed, "delta": delta, "balance": bal,
            "submitted": submitted, "passed_total": passed_n, "failed_total": failed_n,
            "sample_rate": round(float(sample_rate), 3)}


def leaderboard(limit: int = 20) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT node_id, label, submitted, passed, failed, credit, sample_rate "
            "FROM compute_nodes ORDER BY credit DESC, passed DESC LIMIT ?", (int(limit),)).fetchall()
    return [dict(r) for r in rows]


def history(node_id: str, limit: int = 50) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM compute_credits WHERE node_id=? ORDER BY id DESC LIMIT ?",
                            (node_id, int(limit))).fetchall()
    return [dict(r) for r in rows]


def stats() -> dict:
    with get_conn() as conn:
        t = conn.execute("SELECT COUNT(*) n FROM compute_tasks").fetchone()["n"]
        done = conn.execute("SELECT COUNT(*) n FROM compute_tasks WHERE verify_state IN ('verified','sampled_ok')").fetchone()["n"]
        bad = conn.execute("SELECT COUNT(*) n FROM compute_tasks WHERE verify_state IN ('mismatched','sampled_bad','rejected')").fetchone()["n"]
        nodes = conn.execute("SELECT COUNT(*) n FROM compute_nodes").fetchone()["n"]
        pool = conn.execute("SELECT COALESCE(SUM(credit),0) s FROM compute_nodes").fetchone()["s"]
        units = conn.execute("SELECT COALESCE(SUM(units),0) s FROM compute_tasks WHERE verify_state IN ('verified','sampled_ok')").fetchone()["s"]
    return {"tasks": t, "verified": done, "bad": bad, "nodes": nodes,
            "credit_pool": int(pool), "units_passed": int(units)}
