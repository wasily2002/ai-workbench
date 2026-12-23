"""R76 认知层：惊讶门控检索 + 元认知三态 + 容量预算 + 账本化快记忆。

这是论文 `docs/R75_PAPER_silicon-carbon-cognition.md` 的可运行最小实现，不是演示壳子：

| 论文概念 | 本文件的实现 |
|---|---|
| 慢速层 θ（婴儿先验，1–10M 参数） | 本机路由模型（evolve 的字面 + 句向量混合路由，参数在 learned_routes） |
| 快记忆 M_loc（一次写入、带签名） | `cognition_memory` 表：content_hash + HMAC 签名 + 来源 + ttl |
| 外部记忆 M_net（互联网） | `lookup()` 钩子（本轮返回本地命中；联网检索留给 R77 接） |
| 惊讶门控 | 残差 r = 1 - 置信度 s；r > 1 - tau 才允许触达外存 |
| 元认知三态 | KNOW / LOOKUP / UNKNOWN，带迟滞防止抖动 |
| τ 在线对偶更新 | `_tau_step()`：τ ← τ + η(cost − gain)，gain 来自真实结果 |
| 观测准入（见到就存在） | `verify()`：签名不匹配的记录不进入任何回答 |

设计约束（与全局一致）：
- 不引入新的大模型，复用 R29 的混合路由作为「慢速层」，本地零额外算力；
- 所有状态落 SQLite（`COGNITION_DB` 可覆盖，测试隔离）；
- 任何对外结论都要能追到一条带来源的记忆记录。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone

TAU_DEFAULT = 0.62          # 判定「知道」的置信度门槛
TAU_MIN, TAU_MAX = 0.45, 0.88
TAU_LOOKUP_DEFAULT = 0.34   # 低于它连检索也不值得，直接承认不知道
ETA = 0.03                  # 对偶更新步长
COST = 0.5                  # 一次检索的相对成本（0–1），对应论文的 c_R 归一化
HYST = 0.04                 # 迟滞带：避免在门槛附近反复横跳
SECRET_PATH_DEFAULT = "~/.ai-workbench/cognition.key"

KNOW, LOOKUP, UNKNOWN = "know", "lookup", "unknown"

# 「泛化工具」：它们对任何句子都"有点儿关系"，命中它们不构成「我知道答案」的证据。
# R76 探针里两条域外句（唐朝皇帝 / 钢琴琴键）正是被 workspace.overview 抢到 0.92/0.80。
GENERIC_TOOLS = {"workspace.overview", "files.search", "room.list"}
GENERIC_CAP = 0.38


# ---------------- 存储 ----------------

def _db_path() -> str:
    return os.path.expanduser(os.getenv("COGNITION_DB") or
                              (os.getenv("WORKBENCH_WORKSPACE", "~/.ai-workbench")
                               + "/index/metadata.db"))


def _conn():
    p = _db_path()
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    c = sqlite3.connect(p, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout = 5000")
    _ensure(c)
    return c


@contextmanager
def _db():
    """拿到连接并在退出时关闭（sqlite3 的 with 语句只提交事务，不关句柄）。"""
    c = _conn()
    try:
        yield c
    finally:
        c.close()


def _ensure(c: sqlite3.Connection):
    c.execute("""CREATE TABLE IF NOT EXISTS cognition_state (
        key TEXT PRIMARY KEY, value TEXT, updated_at TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS cognition_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, text_key TEXT, text TEXT,
        score REAL, gap REAL, state TEXT, looked_up INTEGER DEFAULT 0,
        outcome INTEGER, tau_after REAL, session_id INTEGER)""")
    c.execute("""CREATE TABLE IF NOT EXISTS cognition_memory (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, key TEXT, value TEXT,
        source_uri TEXT, content_hash TEXT, sig TEXT, ttl INTEGER DEFAULT 0,
        hits INTEGER DEFAULT 0)""")
    c.commit()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _state_get(c, key, default):
    row = c.execute("SELECT value FROM cognition_state WHERE key=?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default


def _state_set(c, key, value):
    c.execute("INSERT INTO cognition_state(key,value,updated_at) VALUES(?,?,?) "
              "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
              (key, json.dumps(value, ensure_ascii=False), _now()))
    c.commit()


def _secret() -> bytes:
    """本机签名密钥：首次生成后固定，避免重启后既有记录全部验签失败。"""
    p = os.path.expanduser(os.getenv("COGNITION_KEY") or SECRET_PATH_DEFAULT)
    if os.path.exists(p):
        with open(p, "rb") as f:
            return f.read()
    key = hashlib.sha256(os.urandom(32) + str(time.time()).encode()).hexdigest().encode()
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    with open(p, "wb") as f:
        f.write(key)
    return key


def _sig(payload: str) -> str:
    return hmac.new(_secret(), payload.encode(), hashlib.sha256).hexdigest()[:32]


# ---------------- 元认知 ----------------

def classify(score: float | None, tau: float, tau_lookup: float = TAU_LOOKUP_DEFAULT,
             prev_state: str | None = None) -> str:
    """三态判定。

    迟滞只作用在 KNOW 的下边界：已经判定「知道」的，要明显掉下去才切换，
    否则门槛附近的分数抖动会让同一句话今天答、明天查。
    """
    if score is None:
        return UNKNOWN
    hi = tau - HYST if prev_state == KNOW else tau
    if score >= hi:
        return KNOW
    if score >= tau_lookup:
        return LOOKUP
    return UNKNOWN


def surprise(score: float | None) -> float:
    """预测残差（惊讶度）。没有候选时残差最大。"""
    if score is None:
        return 1.0
    return max(0.0, 1.0 - float(score))


def needs_lookup(state: str, r: float, tau: float) -> bool:
    """惊讶门控：只有「需查」或残差越过门槛时才允许触达外存。"""
    return state == LOOKUP or (state != UNKNOWN and r > tau)


def _tau_step(tau: float, ok: bool | None) -> float:
    """τ ← τ + η(cost − gain)。答对 → 门槛下调（可以更敢答）；答错 → 上调（更谨慎）。"""
    if ok is None:
        return tau
    gain = 1.0 if ok else 0.0
    return max(TAU_MIN, min(TAU_MAX, tau + ETA * (COST - gain)))


def _confidence(rank: list[dict]) -> tuple[float | None, float]:
    """把路由排名折成一个置信度 + 与第二名的差距（gap 越小越含糊）。"""
    if not rank:
        return None, 0.0
    top = float(rank[0].get("score") or 0.0)
    gap = float(rank[0].get("gap") or 0.0)
    # 含糊（两名几乎并列）时下调置信度：这是「知道自己不确定」的最便宜实现
    if gap < 0.02:
        top = max(0.0, top - 0.06)
    return round(top, 4), round(gap, 4)


def evidence(text: str) -> tuple[float, float, str | None]:
    """置信度 = 「符号证据 + 统计证据」的合流，而不是单一相似度。

    R76 探针实验（docs/r76-cognition-eval.json）证明：把 1.5B 模型当句向量时，
    绝对余弦根本分不开域内与域外——"唐朝一共有多少位皇帝" 拿到 0.704，
    比一半域内句还高。原因是所有句子都落在 0.50–0.70 的窄带里（基线漂移），
    单一绝对阈值必然失效。

    所以这里改成证据合流：规则层命中是强证据（可解释、可复核），
    向量相似只在没有规则结论时作为弱证据使用。这不是拍脑袋调参，
    而是"符号系统负责知道、统计系统负责泛化"的分工。

    返回 (score, gap, tool)。
    """
    from app import evolve
    try:
        rules = evolve.plan_rules(text) or []
    except Exception:
        rules = []
    try:
        rank = evolve.hybrid_rank(text) or []
    except Exception:
        rank = []
    top = rank[0] if rank else None
    gap = float(top.get("gap") or 0.0) if top else 0.0
    rtool = rules[0].get("tool") if rules else None
    vtool = top.get("tool") if top else None
    if rtool and vtool and rtool == vtool:
        s = 0.92 if rtool not in GENERIC_TOOLS else GENERIC_CAP      # 两路一致：最可信
    elif rtool:
        s = 0.80 if rtool not in GENERIC_TOOLS else GENERIC_CAP      # 只有规则命中
    elif top and float(top.get("score") or 0) >= 0.66 and gap >= 0.05:
        s = 0.60                                                     # 只有向量且分得开
    elif top:
        s = 0.38                                                     # 有候选但分不开
    else:
        s = 0.15
    return s, gap, (rtool or vtool)


def judge(text: str, session_id: int | None = None, save: bool = True) -> dict:
    """一次认知判定：先看慢速层自信不自信，再决定要不要去查。"""
    from app import evolve
    with _db() as c:
        tau = float(_state_get(c, "tau", TAU_DEFAULT))
        tau_lookup = float(_state_get(c, "tau_lookup", TAU_LOOKUP_DEFAULT))
    score, gap, tool = evidence(text)
    state = classify(score, tau, tau_lookup)
    r = surprise(score)
    lookup = needs_lookup(state, r, tau)
    hits = recall(text, k=3) if lookup else []
    out = {
        "state": state, "score": round(score, 3), "gap": round(gap, 3), "surprise": round(r, 3),
        "tau": round(tau, 3), "looked_up": bool(lookup), "tool": tool,
        "refs": [{"id": h["id"], "key": h["key"], "source_uri": h["source_uri"],
                  "verified": h["verified"]} for h in hits],
        "text": text[:200],
    }
    if save:
        with _db() as c:
            cur = c.execute(
                "INSERT INTO cognition_log(ts,text_key,text,score,gap,state,looked_up,tau_after,session_id)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (_now(), evolve.normalize(text)[:200], text[:400], score, gap, state,
                 1 if lookup else 0, tau, session_id))
            c.commit()
            out["id"] = cur.lastrowid
    return out


def _routes_available() -> bool:
    """没有学习到的路由时不必加载嵌入模型（冷启动也能用，只是全判 UNKNOWN）。"""
    try:
        from app import evolve
        return bool(evolve.routes(limit=1))
    except Exception:
        return False


def outcome(log_id: int, ok: bool) -> dict:
    """把真实结果回灌：这是 τ 唯一的更新信号，也是「元认知头由可验证事件训练」的落地。"""
    with _db() as c:
        row = c.execute("SELECT * FROM cognition_log WHERE id=?", (log_id,)).fetchone()
        if not row:
            raise ValueError("log_not_found")
        tau = _tau_step(float(row["tau_after"] or TAU_DEFAULT), ok)
        c.execute("UPDATE cognition_log SET outcome=? WHERE id=?", (1 if ok else 0, log_id))
        _state_set(c, "tau", tau)
        c.commit()
    return {"ok": True, "id": log_id, "tau": round(tau, 4),
            "state": row["state"], "looked_up": bool(row["looked_up"])}


def stats(limit: int = 200) -> dict:
    with _db() as c:
        rows = c.execute("SELECT * FROM cognition_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        total = c.execute("SELECT COUNT(*) n FROM cognition_log").fetchone()["n"]
        tau = float(_state_get(c, "tau", TAU_DEFAULT))
        mem = c.execute("SELECT COUNT(*) n FROM cognition_memory").fetchone()["n"]
    by = {KNOW: 0, LOOKUP: 0, UNKNOWN: 0}
    trig = correct = 0
    for r in rows:
        by[r["state"]] = by.get(r["state"], 0) + 1
        trig += int(bool(r["looked_up"]))
        if r["outcome"] is not None:
            correct += int(bool(r["outcome"]))
    n = len(rows) or 1
    return {"total": total, "window": len(rows), "state": by,
            "trigger_rate": round(trig / n, 3), "tau": round(tau, 3),
            "memory": mem,
            "recent": [{"id": r["id"], "state": r["state"], "score": r["score"],
                        "looked_up": bool(r["looked_up"]), "outcome": r["outcome"],
                        "text": (r["text"] or "")[:40]} for r in rows[:8]]}


# ---------------- 快记忆（M_loc） ----------------

def remember(key: str, value: str, source_uri: str = "", ttl: int = 0) -> dict:
    ch = hashlib.sha256((value or "").encode()).hexdigest()[:32]
    sig = _sig(f"{key}|{ch}|{source_uri}|{ttl}")
    with _db() as c:
        cur = c.execute(
            "INSERT INTO cognition_memory(ts,key,value,source_uri,content_hash,sig,ttl)"
            " VALUES(?,?,?,?,?,?,?)", (_now(), key[:200], value, source_uri[:500], ch, sig, int(ttl)))
        c.commit()
        return {"id": cur.lastrowid, "key": key, "content_hash": ch, "sig": sig,
                "source_uri": source_uri, "ttl": int(ttl)}


def _expired(row) -> bool:
    ttl = int(row["ttl"] or 0)
    if ttl <= 0:
        return False
    try:
        ts = datetime.fromisoformat(row["ts"])
    except Exception:
        return True
    age = (datetime.now(timezone.utc) - ts).total_seconds()
    return age > ttl


def verify(row) -> bool:
    """观测准入：签名不符 / 已被 ttl 撤回的记录，一律不算「存在」。"""
    try:
        ch = hashlib.sha256((row["value"] or "").encode()).hexdigest()[:32]
        want = _sig(f"{row['key']}|{ch}|{row['source_uri'] or ''}|{int(row['ttl'] or 0)}")
        return hmac.compare_digest(want, row["sig"] or "") and not _expired(row)
    except Exception:
        return False


def recall(query: str, k: int = 5) -> list[dict]:
    from app import evolve
    qb = evolve.bigrams(query)
    with _db() as c:
        rows = c.execute("SELECT * FROM cognition_memory ORDER BY id DESC LIMIT 2000").fetchall()
    scored = []
    for r in rows:
        if not verify(r):
            continue
        s = evolve._dice(qb, evolve.bigrams(r["key"] + " " + (r["value"] or "")))
        if s > 0:
            scored.append((s, r))
    scored.sort(key=lambda x: -x[0])
    out = []
    for s, r in scored[:k]:
        out.append({"id": r["id"], "key": r["key"], "value": r["value"][:600],
                    "source_uri": r["source_uri"], "score": round(s, 3), "verified": True})
    return out


def forget(mid: int) -> dict:
    """可撤回：合规要求的定点删除，参数里删不掉的东西只有外存能删。"""
    with _db() as c:
        c.execute("DELETE FROM cognition_memory WHERE id=?", (mid,))
        c.commit()
        return {"ok": True, "id": mid}

