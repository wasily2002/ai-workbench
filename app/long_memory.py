# -*- coding: utf-8 -*-
"""R199：长记忆——跨会话的向量记忆库。

为什么要单独一个库，而不是往 `sem_index`（文档段索引）里塞：
  · 文档段是「工作台自己的资料」，记忆是「这个人以前说过的话/让我记住的事」，
    两者混在一个表里，检索时互相挤占 top-k，而且换文档要重建索引时会连记忆一起冲掉；
  · 文档段按 `path` 组织、可整体废弃重建；记忆是一条条可单独删、可 pin 的，
    生命周期完全不一样。

两个检索信号（都不新鲜，但这里必须两个都要）：
  · **向 量**：本机 1.5B 的 mean pooling 句向量（R29）。已知这个族的余弦整体偏高
    （0.84–0.94），**绝对阈值不可用**，所以这里只用它的「相对本库分布的对比度」；
  · **字 面**：查询与记忆条目的二元组覆盖率。短句、专名、编号这类东西靠字面比靠向量稳。
  两者加权 0.5/0.5；任一门单独过线也放行（宁可多召回一条，也不要「明明记过却说没记过」）。

写入纪律：
  · 只有**带信息量**的用户话才自动入库（疑问句、纯操作指令不入），判据见 `_worth()`；
  · 显式「记住 xxx」走 `remember(pinned=True)`，永不被自动清理；
  · 编码失败不丢原文：`vec` 存空、`model` 留空，退回字面召回，并在 `stats()["error"]` 里如实报。
"""

from __future__ import annotations

import array
import hashlib
import math
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

_LOCK = threading.Lock()
_ERR: dict = {"text": ""}


# ---------------- 存储 ----------------

def db_path() -> str:
    raw = os.getenv("WB_LONGMEM_DB") or ""
    if raw:
        p = Path(os.path.expanduser(raw))
    else:
        d = Path(r"D:\ai-workbench\mem")
        if not d.drive or not Path(d.drive + "\\").exists():
            d = Path(os.path.expanduser("~/.ai-workbench/mem"))
        p = d / "longmem.db"
    p.parent.mkdir(parents=True, exist_ok=True)
    return str(p)


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(db_path(), timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute(
        "CREATE TABLE IF NOT EXISTS mem("
        " id INTEGER PRIMARY KEY,"
        " text TEXT NOT NULL,"
        " h TEXT NOT NULL UNIQUE,"
        " kind TEXT NOT NULL DEFAULT 'fact',"
        " session_id INTEGER,"
        " role TEXT DEFAULT 'user',"
        " vec BLOB,"
        " dim INTEGER DEFAULT 0,"
        " model TEXT DEFAULT '',"
        " ts INTEGER NOT NULL,"
        " pinned INTEGER DEFAULT 0,"
        " hits INTEGER DEFAULT 0,"
        " used_ts INTEGER DEFAULT 0)"
    )
    c.execute("CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT)")
    return c


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "").strip())


def _h(t: str) -> str:
    return hashlib.sha1(_norm(t).encode("utf-8")).hexdigest()


def _pack(v: list[float]) -> bytes:
    return array.array("f", v).tobytes()


def _unpack(b: bytes) -> array.array:
    a = array.array("f")
    a.frombytes(b)
    return a


def _unit(v) -> list[float]:
    n = math.sqrt(sum(float(x) * float(x) for x in v)) or 1.0
    return [float(x) / n for x in v]


def model_tag() -> str:
    """向量与模型绑定：换权重即索引失效，不混用两个模型的向量。"""
    try:
        from app import ai_local
        st = ai_local.embed_status() or {}
        name = st.get("model")
        if not name:
            name = (ai_local.pick_model() or {}).get("name")
        return str(name or "unknown")
    except Exception:
        return "unknown"


# ---------------- 判断一句话值不值得记 ----------------

_ASK = re.compile(r"(吗|么|嘛)\s*[。？!]*$|[？?]\s*$|^(什么|怎么|为什么|为啥|多少|哪|谁|几|是否|能不能|可不可以|有没有)")
_ACT = re.compile(r"^(帮我|给我|请|麻烦|打开|关掉|找|列|定位|算|看|读|跑|查一下|搜|生成|写一)"
                  r"|^(把|将).{0,30}(改成|换成|改到|挪到|删掉|删除)")
_FACT = re.compile(r"(我|咱|我们).{0,6}(是|叫|在|用|住|做|负责|喜欢|习惯|要|需要)"
                   r"|记住|记一下|记下来|默认|以后都|我的|我们这个|公司|项目|账号|密码(不要)|电话|地址")


def _worth(text: str) -> bool:
    """自动入库判据：陈述句、有信息量、不是一次性操作指令。

    宁可少记：错记一条会长期污染检索（每次都被召回），漏记一条只是这次没想起来。
    """
    t = _norm(text)
    if len(t) < 10 or len(t) > 400:
        return False
    if _ASK.search(t) and not _FACT.search(t):
        return False
    if _ACT.search(t) and not _FACT.search(t):
        return False
    return bool(_FACT.search(t)) or len(t) >= 24


# ---------------- 编码 ----------------

def _vec_of(text: str) -> tuple[bytes, int, str]:
    """返回 (vec_blob, dim, model)。编码不可用就返回空——不抛异常，交回字面检索。"""
    try:
        from app import ai_local
        if not ai_local.embed_available():
            _ERR["text"] = "embed_unavailable"
            return b"", 0, ""
        v = _unit(ai_local.embed([_norm(text)[:256]])[0])
        return _pack(v), len(v), model_tag()
    except Exception as e:
        _ERR["text"] = "%s: %s" % (type(e).__name__, e)
        return b"", 0, ""


# ---------------- 写入 ----------------

def remember(text: str, kind: str = "fact", session_id: int | None = None,
             pinned: bool = False, role: str = "user") -> dict:
    """记一条。同文本（去空白后）只留一条：重复说同一件事不该占两条位置。"""
    t = _norm(text)
    if len(t) < 2:
        return {"ok": False, "error": "empty"}
    if len(t) > 2000:
        t = t[:2000]
    blob, dim, model = _vec_of(t)
    now = int(time.time())
    with _conn() as c:
        row = c.execute("SELECT id, pinned FROM mem WHERE h=?", (_h(t),)).fetchone()
        if row:
            if pinned and not row["pinned"]:
                c.execute("UPDATE mem SET pinned=1 WHERE id=?", (row["id"],))
            c.commit()
            return {"ok": True, "id": row["id"], "dup": True, "vec": bool(blob)}
        mid = c.execute(
            "INSERT INTO mem(text,h,kind,session_id,role,vec,dim,model,ts,pinned)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (t, _h(t), kind, session_id, role, blob, dim, model, now, 1 if pinned else 0)).lastrowid
        c.commit()
    return {"ok": True, "id": mid, "dup": False, "vec": bool(blob),
            "model": model, "pinned": bool(pinned)}


def ingest(session_id: int | None, text: str, role: str = "user", why: str = "auto") -> dict:
    """后台入库入口：不值得记的返回 skipped，别把「今天几号」也存成长记忆。"""
    if role != "user" or not _worth(text):
        return {"ok": True, "skipped": why}
    return remember(text, kind="auto", session_id=session_id, pinned=False, role=role)


def ingest_async(session_id: int | None, text: str, role: str = "user") -> None:
    """回复路径上不能等编码（单条约 0.4 s）：扔给后台线程，失败只记日志。"""
    def _run():
        try:
            with _LOCK:
                ingest(session_id, text, role)
        except Exception as e:
            _ERR["text"] = "%s: %s" % (type(e).__name__, e)
    try:
        threading.Thread(target=_run, daemon=True).start()
    except Exception:
        pass


# ---------------- 检索 ----------------

def _bigrams(t: str) -> set[str]:
    t = re.sub(r"[\s\W_]+", "", (t or "").lower())
    return {t[i:i + 2] for i in range(max(0, len(t) - 1))} or ({t} if t else set())


def recall(text: str, k: int = 3, exclude_session: int | None = None,
           min_score: float = 0.26) -> dict:
    """混检：字面覆盖率 + 向量对比度。返回 hits（带 score/来源标记），不做「绝对余弦」判断。"""
    q = _norm(text)
    if not q:
        return {"hits": [], "rows": 0, "ms": 0}
    t0 = time.time()
    with _conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT id,text,kind,session_id,pinned,vec,model,dim,ts FROM mem").fetchall()]
    if not rows:
        return {"hits": [], "rows": 0, "ms": int((time.time() - t0) * 1000)}
    qb = _bigrams(q)
    qv, qmodel = None, model_tag()
    try:
        from app import ai_local
        if ai_local.embed_available() and any(r["vec"] for r in rows):
            qv = _unit(ai_local.embed([q[:256]])[0])
    except Exception as e:
        _ERR["text"] = "%s: %s" % (type(e).__name__, e)
    lit, cos = [], []
    for r in rows:
        mb = _bigrams(r["text"])
        lit.append(len(qb & mb) / max(1, len(qb)))
        if qv is not None and r["vec"] and r["model"] == qmodel and r["dim"] == len(qv):
            mv = _unpack(r["vec"])
            n = math.sqrt(sum(float(x) * float(x) for x in mv)) or 1.0
            cos.append(sum(float(a) * float(b) for a, b in zip(mv, qv)) / n)
        else:
            cos.append(None)
    # 向量门用「相对本库分布」：这个族的余弦整体偏高，0.8 也许只是平均线
    known = [x for x in cos if x is not None]
    med = sorted(known)[len(known) // 2] if known else 0.0
    hits = []
    for r, l, cv in zip(rows, lit, cos):
        con = 0.0 if cv is None else max(0.0, (cv - med) / max(1e-6, 1 - med))
        score = 0.5 * l + 0.5 * con + (0.08 if r["pinned"] else 0.0)
        # 任一门单独过线都放行：短句靠字面，长句靠向量；pin 的稍微放宽一点
        gate = (l >= 0.5) or (con >= 0.35) or (r["pinned"] and l >= 0.2) or (score >= min_score)
        if not gate:
            continue
        hits.append({"id": r["id"], "text": r["text"], "kind": r["kind"],
                     "session_id": r["session_id"], "pinned": bool(r["pinned"]),
                     "ts": r["ts"], "lit": round(l, 3),
                     "cos": (round(cv, 4) if cv is not None else None),
                     "contrast": round(con, 3), "score": round(score, 3)})
    hits.sort(key=lambda x: -x["score"])
    hits = hits[:max(1, k)]
    for h in hits:
        with _conn() as c:
            c.execute("UPDATE mem SET hits=hits+1, used_ts=? WHERE id=?", (int(time.time()), h["id"]))
    return {"hits": hits, "rows": len(rows), "median_cos": round(med, 4),
            "ms": int((time.time() - t0) * 1000), "embed": qv is not None}


def block_of(hits: list, chars: int = 90) -> str:
    """把一条 recall 结果拼成给模型看的短块（只放短摘要，上下文要省着用）。"""
    if not hits:
        return ""
    lines = []
    for h in hits:
        tag = "（你让我记住的）" if h.get("pinned") else "（我以前说的）"
        lines.append("- " + tag + (h.get("text") or "")[:chars])
    return "长期记忆里跟这轮相关的：" + "\n" + "\n".join(lines)


def context_block(text: str, k: int = 3, chars: int = 90) -> str:
    return block_of(recall(text, k=k).get("hits") or [], chars=chars)


# ---------------- 维护 ----------------

def stats() -> dict:
    try:
        with _conn() as c:
            n, = c.execute("SELECT COUNT(*) FROM mem").fetchone()
            pin, = c.execute("SELECT COUNT(*) FROM mem WHERE pinned=1").fetchone()
            withvec, = c.execute("SELECT COUNT(*) FROM mem WHERE length(vec)>0").fetchone()
            last = c.execute("SELECT text, ts FROM mem ORDER BY id DESC LIMIT 1").fetchone()
        size = os.path.getsize(db_path()) if os.path.exists(db_path()) else 0
    except Exception as e:
        return {"ok": False, "error": "%s: %s" % (type(e).__name__, e), "rows": 0}
    return {"ok": True, "rows": n, "pinned": pin, "with_vec": withvec,
            "db": db_path(), "bytes": size, "model": model_tag(),
            "last": (dict(last) if last else None), "error": _ERR["text"]}


def listing(limit: int = 20, q: str = "") -> list[dict]:
    with _conn() as c:
        if q:
            rows = recall(q, k=limit).get("hits") or []
            return rows
        rs = c.execute("SELECT id,text,kind,pinned,ts,hits,session_id,length(vec) vlen"
                       " FROM mem ORDER BY pinned DESC, id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rs]


def forget(mid: int) -> dict:
    with _conn() as c:
        cur = c.execute("DELETE FROM mem WHERE id=?", (mid,))
        c.commit()
    return {"ok": bool(cur.rowcount), "id": mid}


def clear(keep_pinned: bool = True) -> dict:
    with _conn() as c:
        if keep_pinned:
            cur = c.execute("DELETE FROM mem WHERE pinned=0")
        else:
            cur = c.execute("DELETE FROM mem")
        c.commit()
    return {"ok": True, "deleted": cur.rowcount, "keep_pinned": bool(keep_pinned)}


def backfill(limit: int = 400) -> dict:
    """把历史会话里的用户消息回填一遍（只挑值得记的，靠 h 去重，可重复跑）。"""
    from app import ai_copilot
    with ai_copilot.get_conn() as conn:
        rows = conn.execute(
            "SELECT id, session_id, content FROM ai_messages WHERE role='user'"
            " ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    have = set()
    with _conn() as c:
        have = {r[0] for r in c.execute("SELECT h FROM mem").fetchall()}
    added = skipped = 0
    for r in rows:
        t = _norm(r["content"] or "")
        if not t or _h(t) in have:
            skipped += 1
            continue
        if not _worth(t):
            skipped += 1
            continue
        remember(t, kind="backfill", session_id=r["session_id"], pinned=False)
        have.add(_h(t))
        added += 1
    return {"ok": True, "added": added, "skipped": skipped, "scanned": len(rows)}
