"""R80：离线段向量索引——把「每问现场编码 10 段」换成「一次编码 + 一次矩阵乘」。

R78 把句向量精排做出来了，也否决了：单次检索延迟 6 ms → 14 700 ms。根因不是模型不聪明，
而是结构错了——每个查询都要现场编码 10 个候选段（1.5B 在 CPU 上约 0.5–1.4 s/段）。

本模块把编码搬到**线下**：语料段的向量只算一次，落 SQLite（按 `模型名 + 文本 sha1` 去重，
可增量续建、可整体废弃）；在线只编码查询一句，然后做一次 (1 × N) 的余弦。

同时保留 R76 的教训：这一族模型的余弦整体偏高（0.84–0.94），**绝对阈值不可用**。所以对外
给的是「相对本语料分布的对比度」（`contrast`），调用方按对比度而不是余弦原值下判断。

环境变量：
- `COGNITION_SEM`：`0` 关、`1` 强制开、`auto`（默认，索引存在且与当前模型一致就开）
- `COGNITION_SEM_DB`：索引文件位置，默认 `~/.ai-workbench/sem/index.db`
"""

from __future__ import annotations

import array
import hashlib
import math
import os
import sqlite3
import threading
import time
from pathlib import Path

_DIM = 1536
_LOCK = threading.Lock()
_CACHE: dict = {"key": None, "mat": None, "rows": None}
_QCACHE: dict = {"m": {}, "order": []}      # 查询向量缓存：同一句话再问不必再编码（约 1 s → 10 ms）
_QMAX = 256


def db_path() -> str:
    raw = os.getenv("COGNITION_SEM_DB") or "~/.ai-workbench/sem/index.db"
    p = Path(os.path.expanduser(raw))
    p.parent.mkdir(parents=True, exist_ok=True)
    return str(p)


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(db_path(), timeout=30)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute(
        "CREATE TABLE IF NOT EXISTS seg("
        " id INTEGER PRIMARY KEY,"
        " path TEXT NOT NULL,"
        " text TEXT NOT NULL,"
        " h TEXT NOT NULL UNIQUE,"
        " model TEXT NOT NULL,"
        " dim INTEGER NOT NULL,"
        " vec BLOB NOT NULL)"
    )
    c.execute("CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT)")
    return c


def _h(model: str, text: str) -> str:
    return hashlib.sha1((model + "\x00" + text).encode("utf-8")).hexdigest()


def _pack(vec: list[float]) -> bytes:
    a = array.array("f", vec)
    return a.tobytes()


def _unpack(blob: bytes) -> array.array:
    a = array.array("f")
    a.frombytes(blob)
    return a


def model_tag() -> str:
    """索引与模型绑定：换模型即失效，绝不混用两个模型的向量。"""
    try:
        from app import ai_local
        st = ai_local.embed_status() or {}
        name = st.get("model")
        if not name:                      # 还没加载过：取「会被选中的那个」，别写成 unknown
            m = ai_local.pick_model() or {}
            name = m.get("name")
        return str(name or "unknown")
    except Exception:
        return "unknown"


def stats() -> dict:
    try:
        with _conn() as c:
            n, = c.execute("SELECT COUNT(*) FROM seg").fetchone()
            m = dict(c.execute("SELECT k, v FROM meta").fetchall())
    except Exception as e:
        return {"ready": False, "error": f"{type(e).__name__}: {e}", "rows": 0}
    ready = bool(n) and m.get("model") == model_tag() and m.get("complete") == "1"
    return {"ready": ready, "rows": n, "dim": int(m.get("dim") or 0),
            "model": m.get("model") or "", "built_at": m.get("built_at") or "",
            "complete": m.get("complete") == "1", "path": db_path()}


def enabled() -> bool:
    raw = (os.getenv("COGNITION_SEM") or "auto").strip().lower()
    if raw in ("0", "off", "false", "no"):
        return False
    if raw in ("1", "on", "true", "yes"):
        return True
    return stats().get("ready", False)


def _unit(v) -> list[float]:
    n = math.sqrt(sum(float(x) * float(x) for x in v)) or 1.0
    return [float(x) / n for x in v]


def build(limit: int | None = None, batch: int = 8, log=print, rebuild: bool = False,
          exts: tuple[str, ...] = (".md",)) -> dict:
    """把当前语料段编码进索引。可中断、可续跑：已存在同 h 的段直接跳过。

    `exts` 默认只编 `.md`：语料里 60% 的段来自 `hud/*.html`（monolith 里的 JS 片段），
    既不是知识、又占掉六成编码时间。文档类问答要的是散文段，不是脚本片段。
    """
    from app import ai_local, cognition as cg

    if not ai_local.embed_available():
        return {"ok": False, "error": "embed_unavailable"}
    segs = [(p, t) for p, t, _sb in cg._corpus()
            if not exts or os.path.splitext(p)[1].lower() in exts]
    if limit:
        segs = segs[:limit]
    model = model_tag()
    done = skipped = 0
    t0 = time.time()
    with _conn() as c:
        have = {r[0] for r in c.execute("SELECT h FROM seg").fetchall()} if not rebuild else set()
        if rebuild:
            c.execute("DELETE FROM seg")
        # 建到一半的索引不可用：只有 `complete=1` 才允许在线启用，否则检索会「随机少一半语料」
        c.execute("INSERT INTO meta(k,v) VALUES('complete','0')"
                  " ON CONFLICT(k) DO UPDATE SET v='0'")
        c.commit()
        buf, meta = [], []

        def flush():
            nonlocal done
            if not buf:
                return
            vecs = ai_local.embed([t for _p, t in buf])
            now = int(time.time())
            for (p, t), v in zip(buf, vecs):
                v = _unit(v)
                c.execute(
                    "INSERT OR IGNORE INTO seg(path,text,h,model,dim,vec) VALUES(?,?,?,?,?,?)",
                    (p, t, _h(model, t), model, len(v), _pack(v)))
            done += len(buf)
            c.execute("INSERT INTO meta(k,v) VALUES('built_at',?)"
                      " ON CONFLICT(k) DO UPDATE SET v=excluded.v", (str(now),))
            c.execute("INSERT INTO meta(k,v) VALUES('model',?)"
                      " ON CONFLICT(k) DO UPDATE SET v=excluded.v", (model,))
            c.execute("INSERT INTO meta(k,v) VALUES('dim',?)"
                      " ON CONFLICT(k) DO UPDATE SET v=excluded.v", (str(len(vecs[0])),))
            c.commit()
            buf.clear()
            rate = done / max(time.time() - t0, 0.001)
            log(f"  {done}/{len(segs)-skipped}  {rate:.1f} seg/s")

        for p, t in segs:
            if _h(model, t) in have:
                skipped += 1
                continue
            buf.append((p, t))
            if len(buf) >= batch:
                flush()
        flush()
        with _conn() as c2:
            c2.execute("INSERT INTO meta(k,v) VALUES('complete','1')"
                       " ON CONFLICT(k) DO UPDATE SET v='1'")
            c2.commit()
    _CACHE.update(key=None)
    return {"ok": True, "encoded": done, "skipped": skipped, "seconds": round(time.time() - t0, 1),
            "rows": stats().get("rows"), "model": model}


def _matrix():
    """把全部段向量读成一个 (N, D) 的 numpy 矩阵并缓存；索引变了才重载。"""
    import numpy as np

    st = stats()
    key = (st.get("rows"), st.get("built_at"), st.get("model"))
    if _CACHE["key"] == key and _CACHE["mat"] is not None:
        return _CACHE["mat"], _CACHE["rows"]
    with _conn() as c:
        rows = c.execute("SELECT id, path, text, vec FROM seg").fetchall()
    if not rows:
        return np.zeros((0, _DIM), dtype="float32"), []
    mat = np.zeros((len(rows), len(_unpack(rows[0][3]))), dtype="float32")
    meta = []
    for i, (_id, p, t, blob) in enumerate(rows):
        mat[i] = np.frombuffer(blob, dtype="float32")
        meta.append((p, t))
    _CACHE.update(key=key, mat=mat, rows=meta)
    return mat, meta


def search(text: str, k: int = 5) -> dict:
    """一次查询：编码 1 句，然后 1 次矩阵乘。返回 hits + 本语料的余弦分布（用于对比度）。"""
    import numpy as np

    from app import ai_local

    if not text.strip() or not enabled():
        return {"hits": [], "median": 0.0, "p95": 0.0, "query_ms": 0, "total_ms": 0}
    mat, meta = _matrix()
    if mat.shape[0] == 0:
        return {"hits": [], "median": 0.0, "p95": 0.0, "query_ms": 0, "total_ms": 0}
    t0 = time.time()
    key = (text.strip()[:256], model_tag())
    qv = _QCACHE["m"].get(key)
    if qv is None:
        with _LOCK:
            qv = np.asarray(_unit(ai_local.embed([text[:256]])[0]), dtype="float32")
        if len(_QCACHE["order"]) >= _QMAX:
            _QCACHE["m"].pop(_QCACHE["order"].pop(0), None)
        _QCACHE["m"][key] = qv
        _QCACHE["order"].append(key)
    qms = int((time.time() - t0) * 1000)
    sims = mat @ qv
    order = np.argsort(-sims)[:max(k, 1)]
    med = float(np.median(sims))
    p95 = float(np.percentile(sims, 95))
    hits = []
    for i in order:
        p, t = meta[int(i)]
        cos = float(sims[int(i)])
        hits.append({"path": p, "text": t, "cos": round(cos, 4),
                     "contrast": round((cos - med) / max(1e-6, 1 - med), 4)})
    return {"hits": hits, "median": round(med, 4), "p95": round(p95, 4),
            "query_ms": qms, "total_ms": int((time.time() - t0) * 1000), "rows": int(mat.shape[0])}
