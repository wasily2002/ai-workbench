"""R201：文件分块的离线段向量索引，给 `/api/search` 做混合召回。

为什么另建一个索引，而不是复用 `app/sem_index.py`：

- `sem_index` 编的是**仓库文档段**（`cognition._corpus()`，给「知识问答/认知」用），
  主键是文件路径 + 文本；`/api/search` 要的是**用户文件库的分块**（`chunks` 表，958 段/265 文件），
  主键得能回指 `(file_id, version_id, chunk_index)` 才能点开原文。
- 两者生命周期不同：文件库在重建、重导入时 chunk_id 会变，重建 `sem_index` 不该把文件检索冲掉。

设计（与 sem_index 同一套教训）：
1. 编码在**线下**：分块向量只算一次，按 `模型名 + 文本 sha1` 去重，可增量续建、可整体废弃；
   在线只编码查询一句 + 一次矩阵乘（958 × 1536 的 float32 约 5.9 MB，够小）。
2. 这一族模型的余弦整体偏高，**绝对阈值不可用**，对外给「相对本语料分布的对比度」
   `contrast = (cos - median) / (1 - median)`。
3. 索引与模型强绑定：`meta.model` 与当前模型不一致即视为不可用（换权重后旧向量不参与打分）。

环境变量：
- `WB_CHUNKVEC_DB`：索引位置，默认 `~/.ai-workbench/index/chunkvec.db`（跟着 WORKBENCH_WORKSPACE 走）
- `WB_CHUNKVEC`：`0` 关、`1` 强制开、`auto`（默认，索引完整且模型一致才开）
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

_LOCK = threading.Lock()
_CACHE: dict = {"key": None, "mat": None, "rows": None}
_QCACHE: dict = {"m": {}, "order": []}
_QMAX = 128


def db_path() -> str:
    """索引落盘位置。

    优先级：`WB_CHUNKVEC_DB` > 显式 `WORKBENCH_WORKSPACE` > **D 盘私有目录** > `~/.ai-workbench`。

    为什么默认往 D 盘走：R201 建索引时把库落在 C 盘，C 盘本来只剩零点几 GB，写到第 128 段就见底，
    之后整台机器的命令行工具全部瘫痪（工具要往 C 盘写临时脚本，磁盘满就起不来）。
    「会写盘的新组件默认给 D 盘」是这个项目的硬纪律，见 `docs/R201_REPORT.md` 踩坑 1。
    """
    raw = os.getenv("WB_CHUNKVEC_DB") or ""
    if raw:
        p = Path(os.path.expanduser(raw))
    elif os.getenv("WORKBENCH_WORKSPACE"):
        p = Path(os.path.expanduser(os.environ["WORKBENCH_WORKSPACE"])) / "index" / "chunkvec.db"
    elif Path("D:/ai-workbench").exists():
        p = Path("D:/ai-workbench/index/chunkvec.db")
    else:
        p = Path(os.path.expanduser("~/.ai-workbench")) / "index" / "chunkvec.db"
    p.parent.mkdir(parents=True, exist_ok=True)
    return str(p)


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(db_path(), timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=5000")
    c.execute(
        "CREATE TABLE IF NOT EXISTS cvec("
        " id INTEGER PRIMARY KEY,"
        " file_id INTEGER NOT NULL,"
        " version_id INTEGER NOT NULL,"
        " chunk_index INTEGER NOT NULL,"
        " h TEXT NOT NULL UNIQUE,"
        " model TEXT NOT NULL,"
        " dim INTEGER NOT NULL,"
        " vec BLOB NOT NULL)"
    )
    c.execute("CREATE INDEX IF NOT EXISTS ix_cvec_file ON cvec(file_id)")
    c.execute("CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT)")
    return c


def _h(model: str, text: str) -> str:
    return hashlib.sha1((model + "\x00" + text).encode("utf-8")).hexdigest()


def _pack(vec: list[float]) -> bytes:
    return array.array("f", vec).tobytes()


def _unpack(blob: bytes) -> array.array:
    a = array.array("f")
    a.frombytes(blob)
    return a


def _unit(v):
    n = math.sqrt(sum(float(x) * float(x) for x in v)) or 1.0
    return [float(x) / n for x in v]


def model_tag() -> str:
    try:
        from app import ai_local
        st = ai_local.embed_status() or {}
        name = st.get("model")
        if not name:
            m = ai_local.pick_model() or {}
            name = m.get("name")
        return str(name or "unknown")
    except Exception:
        return "unknown"


def stats() -> dict:
    try:
        with _conn() as c:
            n = c.execute("SELECT COUNT(*) FROM cvec").fetchone()[0]
            m = dict((r["k"], r["v"]) for r in c.execute("SELECT k, v FROM meta").fetchall())
    except Exception as e:
        return {"ready": False, "rows": 0, "error": f"{type(e).__name__}: {e}"}
    ready = bool(n) and m.get("model") == model_tag() and m.get("complete") == "1"
    return {"ready": ready, "rows": n, "model": m.get("model") or "", "dim": int(m.get("dim") or 0),
            "built_at": m.get("built_at") or "", "complete": m.get("complete") == "1",
            "path": db_path()}


def enabled() -> bool:
    raw = (os.getenv("WB_CHUNKVEC") or "auto").strip().lower()
    if raw in ("0", "off", "false", "no"):
        return False
    if raw in ("1", "on", "true", "yes"):
        return True
    return bool(stats().get("ready"))


def build(limit: int | None = None, batch: int = 8, log=print, rebuild: bool = False) -> dict:
    """把 `chunks` 里还没有向量的分块编码进来。可中断、可续跑。

    只编「当前版本、文件未删」的分块——否则会为历史版本白烧算力，还会把已经删掉的文件
    重新召回出来（检索结果点开就 404）。
    """
    from app import ai_local
    from app.db import get_conn

    if not ai_local.embed_available():
        return {"ok": False, "error": "embed_unavailable"}

    with get_conn() as meta_conn:
        rows = [dict(r) for r in meta_conn.execute(
            "SELECT c.id AS chunk_id, c.file_id, c.version_id, c.chunk_index, c.chunk_text "
            "FROM chunks c JOIN files f ON f.id = c.file_id "
            "WHERE f.deleted_at IS NULL AND c.version_id = f.current_version_id "
            "ORDER BY c.file_id, c.chunk_index").fetchall()]
    if limit:
        rows = rows[:limit]

    model = model_tag()
    t0 = time.time()
    done = skipped = failed = 0
    with _conn() as c:
        have = set() if rebuild else {r[0] for r in c.execute("SELECT h FROM cvec").fetchall()}
        if rebuild:
            c.execute("DELETE FROM cvec")
        c.execute("INSERT INTO meta(k,v) VALUES('complete','0')"
                  " ON CONFLICT(k) DO UPDATE SET v='0'")
        c.commit()
        buf = []
        for r in rows:
            text = (r["chunk_text"] or "").strip()
            if not text:
                skipped += 1
                continue
            h = _h(model, text)
            if h in have:
                skipped += 1
                continue
            buf.append((r, text, h))
            if len(buf) >= batch:
                n = _flush(c, buf, model, log)
                done += n
                failed += len(buf) - n
                buf = []
        if buf:
            n = _flush(c, buf, model, log)
            done += n
            failed += len(buf) - n
            buf = []
        c.execute("INSERT INTO meta(k,v) VALUES('complete','1')"
                  " ON CONFLICT(k) DO UPDATE SET v='1'")
        c.execute("INSERT INTO meta(k,v) VALUES('built_at',?)"
                  " ON CONFLICT(k) DO UPDATE SET v=excluded.v", (str(int(time.time())),))
        c.commit()
    _CACHE.update(key=None)
    return {"ok": True, "model": model, "seen": len(rows), "encoded": done,
            "skipped": skipped, "failed": failed,
            "ms": int((time.time() - t0) * 1000), **stats()}


def _flush(c, buf, model: str, log) -> int:
    """编码一批并落库。单条失败不拖垮整批（返回实际写入条数，不谎报全成）。"""
    from app import ai_local
    texts = [t for _r, t, _h in buf]
    try:
        vecs = ai_local.embed(texts)
    except Exception as e:
        log(f"build: batch embed failed {type(e).__name__}: {e}")
        return 0
    n = 0
    for (r, _t, h), v in zip(buf, vecs):
        v = _unit(v)
        c.execute("INSERT OR IGNORE INTO cvec(file_id,version_id,chunk_index,h,model,dim,vec)"
                  " VALUES(?,?,?,?,?,?,?)",
                  (r["file_id"], r["version_id"], r["chunk_index"], h, model, len(v), _pack(v)))
        n += 1
    c.commit()
    # 索引与模型强绑定：model/dim 必须落 meta，否则 stats().ready 永远 False（第一次就踩了）
    c.execute("INSERT INTO meta(k,v) VALUES('model',?)"
              " ON CONFLICT(k) DO UPDATE SET v=excluded.v", (model,))
    c.execute("INSERT INTO meta(k,v) VALUES('dim',?)"
              " ON CONFLICT(k) DO UPDATE SET v=excluded.v", (str(len(vecs[0])),))
    c.commit()
    log(f"build: +{n} (model={model})")
    return n


def _matrix():
    """整表载入成 (N × dim) 的 float32 矩阵 + 元信息，按 (model, rows) 记忆。"""
    import numpy as np

    model = model_tag()
    with _conn() as c:
        n = c.execute("SELECT COUNT(*) FROM cvec").fetchone()[0]
        key = (model, n)
        if _CACHE.get("key") == key and _CACHE.get("mat") is not None:
            return _CACHE["mat"], _CACHE["rows"]
        rows = c.execute("SELECT file_id, version_id, chunk_index, vec FROM cvec").fetchall()
    if not rows:
        mat = np.zeros((0, 1), dtype="float32")
        _CACHE.update(key=key, mat=mat, rows=[])
        return mat, []
    dim = len(_unpack(rows[0]["vec"]))
    mat = np.empty((len(rows), dim), dtype="float32")
    meta = []
    for i, r in enumerate(rows):
        mat[i] = np.asarray(_unpack(r["vec"]), dtype="float32")
        meta.append((r["file_id"], r["version_id"], r["chunk_index"]))
    _CACHE.update(key=key, mat=mat, rows=meta)
    return mat, meta


def search(text: str, k: int = 8) -> dict:
    """查询一句 → 编码一次 → 一次矩阵乘。返回按余弦降序的 hits 与对比度。"""
    import numpy as np

    from app import ai_local

    empty = {"hits": [], "median": 0.0, "p95": 0.0, "query_ms": 0, "total_ms": 0, "rows": 0}
    if not text.strip() or not enabled():
        return empty
    mat, meta = _matrix()
    if mat.shape[0] == 0:
        return empty
    t0 = time.time()
    key = (text.strip()[:200], model_tag())
    qv = _QCACHE["m"].get(key)
    if qv is None:
        with _LOCK:
            qv = np.asarray(_unit(ai_local.embed([text[:200]])[0]), dtype="float32")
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
        fid, vid, ci = meta[int(i)]
        cos = float(sims[int(i)])
        hits.append({"file_id": int(fid), "version_id": int(vid), "chunk_index": int(ci),
                     "cos": round(cos, 4),
                     "contrast": round((cos - med) / max(1e-6, 1 - med), 4)})
    return {"hits": hits, "median": round(med, 4), "p95": round(p95, 4),
            "query_ms": qms, "total_ms": int((time.time() - t0) * 1000),
            "rows": int(mat.shape[0])}


def purge_missing() -> int:
    """清掉指向「已删文件 / 历史版本」的向量，避免检索点到打不开的原文。"""
    from app.db import get_conn
    deleted = 0
    with get_conn() as meta_conn:
        valid = {(r["id"], r["vid"]) for r in meta_conn.execute(
            "SELECT f.id AS id, f.current_version_id AS vid FROM files f "
            "WHERE f.deleted_at IS NULL").fetchall()}
    with _conn() as c:
        rows = c.execute("SELECT id, file_id, version_id FROM cvec").fetchall()
        for r in rows:
            if (r["file_id"], r["version_id"]) not in valid:
                c.execute("DELETE FROM cvec WHERE id=?", (r["id"],))
                deleted += 1
        c.commit()
    _CACHE.update(key=None)
    return deleted
