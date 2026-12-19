"""P6-5 可验证世界账本：事件链可重算、可导出、可跨节点校验。

为什么重做哈希口径
------------------
旧实现（`worlds_api._emit_event`）把 `ts` 掺进了哈希输入，但 `ts` 没落库，
导致**任何人事后都无法用库里的行复算出 hash**——链只能证明"写入时排过队"，
不能证明"没被改过"。这里改成：

    规范体 body_json = json({actor, event_type, payload, seq, ts, world_id},
                             sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    hash             = sha256(prev_hash_hex + body_json_utf8)   # prev 为 64 个 0 表示创世

`ts` 就是落库的 `created_at`，所以每一行都能独立复算；`seq` 让"漏行"可被发现；
`prev_hash` 让"插行/换行"可被发现。

三层校验
--------
1. `verify_chain`：逐行重算 hash 与 prev 指针，返回第一个断点。
2. `detect_forks`：同一世界 `seq` 重复，或同一个 `prev_hash` 被两条行引用。
3. `verify_remote`：拿对端导出的 `{body_json,hash}` 序列在本地重算，不依赖对方自报结论。
"""
from __future__ import annotations

import hashlib
import json
from typing import Iterable

GENESIS = "0" * 64
CHAIN_VERSION = 2


def _canonical(body: dict) -> str:
    return json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def canonical_body(world_id: str, seq: int, event_type: str, payload, actor, ts: str) -> str:
    return _canonical({
        "actor": actor,
        "event_type": event_type,
        "payload": payload,
        "seq": int(seq),
        "ts": ts,
        "world_id": world_id,
    })


def event_hash(prev_hash: str, body_json: str) -> str:
    return hashlib.sha256((prev_hash + body_json).encode("utf-8")).hexdigest()


def _head(conn, world_id: str) -> tuple[int, str]:
    row = conn.execute("SELECT seq, head_hash FROM world_heads WHERE world_id=?", (world_id,)).fetchone()
    if row:
        return int(row["seq"] or 0), row["head_hash"] or GENESIS
    last = conn.execute(
        "SELECT seq, hash FROM world_events WHERE world_id=? AND seq IS NOT NULL "
        "ORDER BY seq DESC LIMIT 1", (world_id,)).fetchone()
    if last and last["seq"] is not None:
        return int(last["seq"]), last["hash"] or GENESIS
    return 0, GENESIS


def append_event(conn, world_id: str, event_type: str, payload, actor,
                 ts: str | None = None, did: str | None = None,
                 signature: str | None = None) -> dict:
    """追加一条事件并推进头指针。调用方负责 commit。"""
    seq0, prev = _head(conn, world_id)
    seq = seq0 + 1
    ts = ts or _utc_now()
    body_json = canonical_body(world_id, seq, event_type, payload, actor, ts)
    h = event_hash(prev, body_json)
    conn.execute(
        "INSERT INTO world_events(world_id, event_type, payload_json, actor, hash, prev_hash, "
        "seq, body_json, signature, did, chain_version, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (world_id, event_type, json.dumps(payload, ensure_ascii=False), actor, h, prev,
         seq, body_json, signature, did, CHAIN_VERSION, ts))
    conn.execute(
        "INSERT INTO world_heads(world_id, seq, head_hash, updated_at) "
        "VALUES (?,?,?,datetime('now')) "
        "ON CONFLICT(world_id) DO UPDATE SET seq=excluded.seq, head_hash=excluded.head_hash, "
        "updated_at=excluded.updated_at",
        (world_id, seq, h))
    return {"seq": seq, "hash": h, "prev_hash": prev, "body_json": body_json}


def _utc_now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def rows(conn, world_id: str, since_seq: int = 0, limit: int = 500) -> list[dict]:
    cur = conn.execute(
        "SELECT id, seq, event_type, payload_json, actor, hash, prev_hash, body_json, "
        "chain_version, origin_node, did, signature, created_at FROM world_events "
        "WHERE world_id=? AND COALESCE(seq, 0) > ? ORDER BY seq ASC, id ASC LIMIT ?",
        (world_id, int(since_seq), int(limit)))
    return [dict(r) for r in cur.fetchall()]


def export_chain(conn, world_id: str, since_seq: int = 0, limit: int = 500) -> dict:
    items = rows(conn, world_id, since_seq, limit)
    seq, head = _head(conn, world_id)
    return {
        "world_id": world_id,
        "head": {"seq": seq, "hash": head},
        "chain_version": CHAIN_VERSION,
        "events": [{
            "seq": r["seq"], "hash": r["hash"], "prev_hash": r["prev_hash"],
            "body_json": r["body_json"], "origin_node": r["origin_node"],
            "did": r["did"], "signature": r["signature"], "created_at": r["created_at"],
        } for r in items],
        "has_more": len(items) == int(limit),
    }


def verify_chain(conn, world_id: str) -> dict:
    """逐行重算。返回 ok/count/head_hash/broken_at/error。"""
    prev = GENESIS
    count = 0
    last_hash = GENESIS
    for r in rows(conn, world_id, 0, 1_000_000):
        count += 1
        if r["seq"] is None or r["body_json"] is None:
            return _bad(world_id, count, last_hash, "legacy_row_needs_backfill")
        if int(r["seq"]) != count:
            return _bad(world_id, count, last_hash, f"seq_gap:expected_{count}_got_{r['seq']}")
        if (r["prev_hash"] or GENESIS) != prev:
            return _bad(world_id, count, last_hash, "prev_hash_mismatch")
        recomputed = event_hash(prev, r["body_json"])
        if recomputed != r["hash"]:
            return _bad(world_id, count, last_hash, "hash_mismatch")
        # body_json 与展示列必须一致，否则"显示一套、签名另一套"
        try:
            body = json.loads(r["body_json"])
            row_payload = json.loads(r["payload_json"] or "null")
        except Exception:
            return _bad(world_id, count, last_hash, "body_not_json")
        if (body.get("event_type") != r["event_type"]
                or body.get("payload") != row_payload
                or str(body.get("actor")) != str(r["actor"])
                or body.get("world_id") != world_id
                or str(body.get("ts")) != str(r["created_at"])):
            return _bad(world_id, count, last_hash, "body_column_mismatch")
        prev = r["hash"]
        last_hash = r["hash"]
    _seq, head = _head(conn, world_id)
    head_ok = head == last_hash
    return {
        "world_id": world_id, "ok": head_ok, "count": count,
        "head_hash": last_hash, "head_seq": count,
        "error": None if head_ok else "head_pointer_mismatch",
        "chain_version": CHAIN_VERSION,
    }


def _bad(world_id: str, count: int, head_hash: str, error: str) -> dict:
    return {"world_id": world_id, "ok": False, "count": count, "head_hash": head_hash,
            "head_seq": count, "error": error, "chain_version": CHAIN_VERSION}


def detect_forks(conn, world_id: str) -> list[dict]:
    """同一 seq 出现多个 hash，或同一 prev_hash 延伸出多个后继，即视为分叉。"""
    forks: list[dict] = []
    dup_seq = conn.execute(
        "SELECT seq, COUNT(*) n, COUNT(DISTINCT hash) h FROM world_events "
        "WHERE world_id=? AND seq IS NOT NULL GROUP BY seq HAVING n > 1", (world_id,)).fetchall()
    for r in dup_seq:
        forks.append({"kind": "duplicate_seq", "seq": r["seq"],
                      "variants": r["h"], "rows": r["n"]})
    dup_prev = conn.execute(
        "SELECT prev_hash, COUNT(*) n FROM world_events WHERE world_id=? AND seq IS NOT NULL "
        "GROUP BY prev_hash HAVING n > 1", (world_id,)).fetchall()
    for r in dup_prev:
        if r["prev_hash"] == GENESIS:
            continue  # 创世只允许一条，但重复创世是 duplicate_seq 的问题
        forks.append({"kind": "multiple_children", "prev_hash": r["prev_hash"], "rows": r["n"]})
    return forks


def verify_remote(events: Iterable[dict], expected_head: str | None = None) -> dict:
    """本地重算对端导出的链（不信任对方的 ok 结论）。"""
    prev = GENESIS
    count = 0
    for e in events:
        count += 1
        if int(e.get("seq", 0)) != count:
            return {"ok": False, "count": count, "error": "seq_gap"}
        if (e.get("prev_hash") or GENESIS) != prev:
            return {"ok": False, "count": count, "error": "prev_hash_mismatch"}
        if event_hash(prev, e.get("body_json") or "") != e.get("hash"):
            return {"ok": False, "count": count, "error": "hash_mismatch"}
        prev = e["hash"]
    if expected_head and prev != expected_head:
        return {"ok": False, "count": count, "error": "head_mismatch", "head_hash": prev}
    return {"ok": True, "count": count, "head_hash": prev, "error": None}


def backfill(conn, world_id: str | None = None, dry_run: bool = False) -> dict:
    """把 v1 行按 created_at 重建成 v2 链。幂等：已是 v2 的跳过。"""
    worlds = conn.execute(
        "SELECT DISTINCT world_id FROM world_events" +
        (" WHERE world_id=?" if world_id else ""),
        ((world_id,) if world_id else ())).fetchall()
    report = {"worlds": 0, "rewritten": 0, "skipped": 0, "dry_run": dry_run}
    for w in worlds:
        wid = w["world_id"]
        items = conn.execute(
            "SELECT id, seq, chain_version, event_type, payload_json, actor, created_at "
            "FROM world_events WHERE world_id=? ORDER BY id ASC", (wid,)).fetchall()
        prev = GENESIS
        for i, r in enumerate(items, start=1):
            if r["chain_version"] == CHAIN_VERSION and r["seq"] == i:
                prev = conn.execute("SELECT hash FROM world_events WHERE id=?", (r["id"],)).fetchone()["hash"]
                report["skipped"] += 1
                continue
            try:
                payload = json.loads(r["payload_json"] or "{}")
            except Exception:
                payload = r["payload_json"]
            body = canonical_body(wid, i, r["event_type"], payload, r["actor"],
                                  r["created_at"] or _utc_now())
            h = event_hash(prev, body)
            if not dry_run:
                conn.execute(
                    "UPDATE world_events SET seq=?, body_json=?, hash=?, prev_hash=?, "
                    "chain_version=? WHERE id=?",
                    (i, body, h, prev, CHAIN_VERSION, r["id"]))
            prev = h
            report["rewritten"] += 1
        if not dry_run:
            conn.execute(
                "INSERT INTO world_heads(world_id, seq, head_hash, updated_at) "
                "VALUES (?,?,?,datetime('now')) ON CONFLICT(world_id) DO UPDATE SET "
                "seq=excluded.seq, head_hash=excluded.head_hash, updated_at=excluded.updated_at",
                (wid, len(items), prev))
        report["worlds"] += 1
    return report
