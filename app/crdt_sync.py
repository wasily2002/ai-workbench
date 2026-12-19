"""CRDT OR-Set 同步：用于标签、成员等"加/删"语义的集合字段，天然免冲突。"""
import json
from datetime import datetime, timezone

from app.db import get_conn


def _load(conn, collection, item):
    row = conn.execute("SELECT adds, removes FROM crdt_orset_state WHERE collection=? AND item=?",
                       (collection, item)).fetchone()
    if not row:
        return [], []
    return json.loads(row["adds"] or "[]"), json.loads(row["removes"] or "[]")


def _save(conn, collection, item, adds, removes):
    conn.execute(
        """INSERT INTO crdt_orset_state(collection, item, adds, removes, updated_at)
           VALUES (?,?,?,?,datetime('now'))
           ON CONFLICT(collection, item) DO UPDATE SET
             adds=excluded.adds, removes=excluded.removes, updated_at=datetime('now')""",
        (collection, item, json.dumps(sorted(set(adds))), json.dumps(sorted(set(removes)))))
    conn.commit()


def add(collection, item, tag):
    with get_conn() as conn:
        adds, removes = _load(conn, collection, item)
        if tag not in adds:
            adds.append(tag)
        _save(conn, collection, item, adds, removes)
    return values(collection)


def remove(collection, item, tag=None):
    with get_conn() as conn:
        adds, removes = _load(conn, collection, item)
        targets = [tag] if tag else list(adds)
        removes.extend(targets)
        _save(conn, collection, item, adds, removes)
    return values(collection)


def merge(collection, item, remote_adds, remote_removes):
    with get_conn() as conn:
        adds, removes = _load(conn, collection, item)
        adds = sorted(set(adds) | set(remote_adds or []))
        removes = sorted(set(removes) | set(remote_removes or []))
        _save(conn, collection, item, adds, removes)
    return values(collection)


def values(collection):
    """返回当前仍有效的元素（add 未被 remove 覆盖）。"""
    with get_conn() as conn:
        rows = conn.execute("SELECT item, adds, removes FROM crdt_orset_state WHERE collection=?",
                            (collection,)).fetchall()
    out = []
    for r in rows:
        adds, removes = json.loads(r["adds"] or "[]"), json.loads(r["removes"] or "[]")
        if [a for a in adds if a not in removes]:
            out.append(r["item"])
    return sorted(set(out))


def export_state(collection):
    with get_conn() as conn:
        rows = conn.execute("SELECT item, adds, removes FROM crdt_orset_state WHERE collection=?",
                            (collection,)).fetchall()
    return [{"item": r["item"], "adds": json.loads(r["adds"] or "[]"),
             "removes": json.loads(r["removes"] or "[]")} for r in rows]
