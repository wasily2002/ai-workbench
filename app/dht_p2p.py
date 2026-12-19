"""Kademlia 风格 DHT（B 语义）。

本期只做最小闭环：节点 announce、按 XOR 距离找最近的 k 个、过期节点清理。
完整 k-bucket 路由表刷新留阶段三（见 `docs/RECEIPT_2_0.md` 遗留项）。

距离实现说明：Kademlia 用 `node_id` 的 160bit 哈希做 XOR。为便于观察与测试，
这里对 `sha256(target + node_id)` 取整比较——同一 target 下排序稳定，且不依赖 node_id 本身格式。
"""
import hashlib
import json
import os

from app.db import get_conn

NODE_ID = os.getenv("WORKBENCH_NODE_ID", "local")


def _distance(target_id: str, node_id: str) -> int:
    return int(hashlib.sha256((target_id + node_id).encode()).hexdigest(), 16)


def find_nearest(target_id: str, k: int = 8) -> list:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT node_id, endpoint, status, last_seen FROM dht_nodes WHERE status='online'").fetchall()
    scored = sorted(rows, key=lambda r: _distance(target_id, r["node_id"]))
    return [dict(r) for r in scored[:k]]


def announce_node(node_id: str, endpoint: str, capability: dict = None):
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO dht_nodes(node_id, endpoint, capability_json, status)
               VALUES (?,?,?, 'online')
               ON CONFLICT(node_id) DO UPDATE SET
                 endpoint=excluded.endpoint,
                 capability_json=excluded.capability_json,
                 last_seen=datetime('now'),
                 status='online'""",
            (node_id, endpoint, json.dumps(capability or {}, ensure_ascii=False)))
        conn.commit()
    return {"node_id": node_id, "endpoint": endpoint}


def list_nodes(limit: int = 200) -> list:
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM dht_nodes ORDER BY last_seen DESC LIMIT ?", (limit,)).fetchall()]


def stale_nodes(ttl_seconds: int = 3600) -> list:
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT node_id FROM dht_nodes WHERE last_seen < datetime('now', ?)",
            (f"-{ttl_seconds} seconds",)).fetchall()]


def gc(ttl_seconds: int = 3600) -> dict:
    with get_conn() as conn:
        n = conn.execute(
            "UPDATE dht_nodes SET status='offline' WHERE last_seen < datetime('now', ?)",
            (f"-{ttl_seconds} seconds",)).rowcount
        conn.commit()
    return {"offline": n}
