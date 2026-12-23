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
import logging
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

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


def _cut(text: str) -> list[str]:
    """jieba 切词（失败则退回按标点切）。全流程共用，保证"内容词"只有一种切法。"""
    text = (text or "").strip().lower()
    if not text:
        return []
    try:
        import jieba
    except Exception:
        import re
        return [w for w in re.split(r"[\s，。、；：？！（）()\[\]{}<>\"'`~!@#$%^&*+=|\\/,.?:;\-—…·]+", text) if w]
    return [w.strip() for w in jieba.cut(text) if w.strip()]


def _content_tokens(text: str) -> list[str]:
    """把一句话切成"内容词"：去停用词、去单字、去纯数字，长度 ≥2 才算。

    刻意不用 IDF/词表：证据支持度要能被用户当场复核——"这几个词在证据里出现了没有"。
    R89：原来按标点切，一句中文只会切出**一个整句 token**，于是"问题内容词有没有被
    证据覆盖"退化成"整句是否原样出现"，恒为 0。改成 jieba 分词。
    """
    toks = []
    for w in _cut(text):
        if len(w) >= 2 and not w.isdigit() and w not in _STOP and w not in toks:
            toks.append(w)
    return toks


def support_score(query: str, refs: list[dict]) -> float:
    """证据支持度 = 查询内容词在证据文本里被覆盖的**长度占比**（0–1）。

    这是 R89 的核心改动：置信度不该是"路由有多像这句话"，而该是"我拿到的证据里
    到底有没有问的东西"。前者是模型内部量，后者是用户能当场核对的事实。
    """
    toks = _content_tokens(query)
    if not toks or not refs:
        return 0.0
    blob = " ".join(((r.get("title") or "") + " " + (r.get("snippet") or ""))
                    for r in refs).lower()
    total = sum(len(t) for t in toks)
    hit = sum(len(t) for t in toks if t in blob)
    return round(hit / total, 4) if total else 0.0


def judge(text: str, session_id: int | None = None, save: bool = True,
          allow_web: bool = True, score_mode: str | None = None) -> dict:
    """一次认知判定：先看快记忆有没有据可查，再看慢速层自不自信，最后才决定去查。

    `score_mode`：`router`（默认，R76–R88 的口径：路由一致度）或 `support`
    （R89 新增：证据支持度）。两种口径同时存在，是为了让"换口径到底有没有用"可测，
    而不是凭感觉换掉旧口径。
    """
    from app import evolve
    mode = (score_mode or os.getenv("COGNITION_SCORE") or "router").lower()
    with _db() as c:
        tau = float(_state_get(c, "tau", TAU_DEFAULT))
        tau_lookup = float(_state_get(c, "tau_lookup", TAU_LOOKUP_DEFAULT))
    mem_score = memory_confidence(text)
    refs, tiers, web_error = [], [], ""
    if mem_score:
        score, gap, tool = mem_score, 0.0, None
    elif mode == "support":
        # 先取本地证据，再按"证据里有没有被问的东西"给分
        got = lookup(text, budget=2, allow_web=False)
        tiers = ["local"] if got["hits"] else []
        refs = [{"tier": h["tier"], "title": h["title"], "url": h["url"],
                 "snippet": (h.get("snippet") or "")[:160]} for h in got["hits"]]
        _s, gap, tool = evidence(text)
        score = support_score(text, refs)
    else:
        score, gap, tool = evidence(text)
    # R89：校准只改"这个分数该有多可信"，不改"谁比谁更可信"（表是单调的）。
    # 默认关闭时是恒等映射——行为与 R88 逐字节一致。
    score_raw = score
    try:
        from app import calib
        score = calib.calibrate(score)
    except Exception:
        pass
    state = classify(score, tau, tau_lookup)
    r = surprise(score)
    lookup_wanted = needs_lookup(state, r, tau) and not mem_score
    # support 模式已经拿过本地证据（refs/tiers 就位），不要再查一遍
    if mode == "support" and not mem_score:
        refs, tiers = refs, tiers
    else:
        refs, tiers = [], []
        if mem_score:
            # 记忆直达也要把来源亮出来：没有来源的"知道"和幻觉无法区分
            m = recall(text, k=1)
            if m:
                refs = [{"tier": "memory", "title": m[0]["key"], "url": m[0]["source_uri"],
                         "snippet": (m[0]["value"] or "")[:160]}]
            tiers = ["memory"]
        if lookup_wanted:
            got = lookup(text, budget=3, allow_web=allow_web)
            tiers, web_error = got["tiers"], got["web_error"]
            refs = [{"tier": h["tier"], "title": h["title"], "url": h["url"],
                     "snippet": (h.get("snippet") or "")[:160]} for h in got["hits"]]
        elif state == KNOW and not mem_score:
            # R89：「知道」也必须亮来源，否则它和幻觉在界面上无法区分（§4.4 的同一条要求）。
            # 这一步只查**本地**索引（不联网、不算一次外存检索），`looked_up` 仍为 False。
            got = lookup(text, budget=2, allow_web=False)
            if got["hits"]:
                tiers = ["local"]
                refs = [{"tier": h["tier"], "title": h["title"], "url": h["url"],
                         "snippet": (h.get("snippet") or "")[:160]} for h in got["hits"]]
    out = {
        "state": state, "score": round(score, 3), "score_raw": round(score_raw, 3),
        "calibrated": round(score_raw, 3) != round(score, 3), "score_mode": mode,
        "gap": round(gap, 3), "surprise": round(r, 3),
        "tau": round(tau, 3), "looked_up": bool(lookup_wanted), "tool": tool,
        "from_memory": bool(mem_score), "tiers": tiers, "web_error": web_error,
        # 声称知道却拿不出任何来源 —— 这是商用上最该被计数的一件事
        "unsupported": bool(state == KNOW and not refs),
        "refs": refs,
        "text": text[:200],
    }
    if save:
        with _db() as c:
            cur = c.execute(
                "INSERT INTO cognition_log(ts,text_key,text,score,gap,state,looked_up,tau_after,session_id)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (_now(), evolve.normalize(text)[:200], text[:400], score, gap, state,
                 1 if lookup_wanted else 0, tau, session_id))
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
    try:                                # 语义索引状态给运维看：没就绪就该知道为什么
        from app import sem_index
        sst = sem_index.stats()
        # enabled 报的是「检索链路上真的在用它」，与 index_ready 分开：
        # 索引建好了但默认关（R80 实测无净增益）时，两个字段必须给出不同答案。
        sem = {"enabled": _sem_ready(), "index_ready": sst.get("ready"), **sst}
    except Exception as e:
        sem = {"enabled": False, "ready": False, "error": f"{type(e).__name__}: {e}"}
    return {"total": total, "window": len(rows), "state": by,
            "trigger_rate": round(trig / n, 3), "tau": round(tau, 3),
            "memory": mem, "sem": sem,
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
        # 分别算 key 与 value 的相似度再取大：拼在一起算会被长正文稀释，
        # 同一句话再问也拿不到满分（R77 实测踩过：R2 仍判 lookup）。
        # R89：两个分数都留下来。`score` 仍是"相关度"（给界面看），`key_score` 才是
        # "问的是不是同一件事"（给准入口径用）——value 那一半永远不能当准入依据。
        ks = evolve._dice(qb, evolve.bigrams(r["key"]))
        vs = evolve._dice(qb, evolve.bigrams(r["value"] or ""))
        s = max(ks, vs)
        if s > 0:
            scored.append((s, ks, r))
    scored.sort(key=lambda x: -x[0])
    out = []
    for s, ks, r in scored[:k]:
        out.append({"id": r["id"], "key": r["key"], "value": r["value"][:600],
                    "source_uri": r["source_uri"], "score": round(s, 3),
                    "key_score": round(ks, 3), "verified": True})
    return out


def forget(mid: int) -> dict:
    """可撤回：合规要求的定点删除，参数里删不掉的东西只有外存能删。"""
    with _db() as c:
        c.execute("DELETE FROM cognition_memory WHERE id=?", (mid,))
        c.commit()
        return {"ok": True, "id": mid}


# ---------------- 外部记忆（M_net）：三级检索 ----------------
#
# 论文 §4.5 的落地：本地签名记忆 → 本地资料（剧本/文档）→ 互联网。
# 关键设计不是"能搜",而是**搜不到时敢说搜不到**：
# 三级全空就返回空，宁可不答，也不让参数层编一个没有来源的答案。

WEB_TIMEOUT = 6.0
WEB_MAX = 3
DOC_ROOTS_DEFAULT = ("docs", "hud")


class WebProvider:
    """搜索引擎适配器。默认实现走 DuckDuckGo HTML 端点；离线时优雅失败。"""

    name = "duckduckgo"

    def search(self, query: str, k: int = WEB_MAX) -> list[dict]:
        import httpx
        r = httpx.get("https://html.duckduckgo.com/html/", params={"q": query},
                      timeout=WEB_TIMEOUT, headers={"User-Agent": "Mozilla/5.0 (compatible; ai-workbench)"})
        r.raise_for_status()
        import html as _html
        import re as _re
        out = []
        for m in _re.finditer(
                r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', r.text, _re.S):
            url, title = m.group(1), _re.sub(r"<[^>]+>", "", m.group(2))
            out.append({"title": _html.unescape(title.strip()), "url": _html.unescape(url),
                        "snippet": "", "tier": "web", "source": self.name})
            if len(out) >= k:
                break
        return out


class NullProvider:
    name = "offline"

    def search(self, query: str, k: int = WEB_MAX) -> list[dict]:
        return []


def _provider() -> WebProvider | NullProvider:
    if os.getenv("COGNITION_WEB", "1") in ("0", "false", "False", ""):
        return NullProvider()
    if _web_down_left() > 0:
        # 熔断期内直接不发请求：一次断网不该让后面每一问都白等 6 s
        return NullProvider()
    return WebProvider()


_WEB_DOWN: dict = {"until": 0.0, "secs": 300}   # 断网熔断：命中一次失败，5 分钟内不再试


def _web_down_left() -> int:
    import time
    left = _WEB_DOWN["until"] - time.time()
    return max(0, int(left))


def _web_mark_down(secs: int | None = None) -> None:
    import time
    _WEB_DOWN["until"] = time.time() + (secs if secs is not None else _WEB_DOWN["secs"])


def _doc_roots() -> list[str]:
    raw = os.getenv("COGNITION_DOC_ROOTS") or ",".join(DOC_ROOTS_DEFAULT)
    roots = []
    for r in raw.split(","):
        p = os.path.expanduser(r.strip())
        if not os.path.isabs(p):
            p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), p)
        if os.path.isdir(p):
            roots.append(p)
    return roots


def _sections(txt: str, max_len: int = 240) -> list[str]:
    """把文档切成「一到两句话」的小块。

    这版是 R77 实测后的第二稿：早先按空行切，md 里还能凑合，但 html（几乎没空行）
    会被切成上千字的巨块，分母一大 dice 就掉到 0.05 以下，命中全丢。
    按句切 + 相邻合并，块长 ≈ 100–240 字，dice 才有分辨率，摘出来的片段也真好读。
    """
    import re
    # 先按标题分节，保留「标题 + 正文」的上下文；再按句切成小块
    secs, cur = [], []
    for line in txt.splitlines():
        if line.startswith("#") and "".join(cur).strip():
            secs.append("\n".join(cur).strip())
            cur = [line]
        else:
            cur.append(line)
    if "".join(cur).strip():
        secs.append("\n".join(cur).strip())
    if len(secs) <= 1:
        secs = [txt]

    out = []
    for sec in secs:
        head = ""
        for line in sec.splitlines():
            if line.startswith("#"):
                head = line.lstrip("#").strip()
                break
        pieces = [p.strip() for p in re.split(r"(?<=[。！？；!?;\n])", sec) if p.strip()]
        buf = ""
        for p in pieces:
            if buf and len(buf) + len(p) > max_len:
                out.append(_with_head(buf.strip(), head))
                buf = p
            else:
                buf = (buf + p) if buf else p
        if buf.strip():
            out.append(_with_head(buf.strip(), head))
    return [s for s in out if len(s) >= 8]


def _with_head(chunk: str, head: str) -> str:
    """给句块补上它所属的标题（R90）。

    实测动因：答案常写在标题里、问句用标题的词、正文只写细节。
    「## 全局令牌桶」底下的句子不含"令牌桶"三个字，于是「限速用的什么算法」永远召不回它；
    段内补标题等于把「这段属于哪个话题」这条结构信息还给检索，是标准做法（field weighting），
    比堆同义词表干净。
    """
    if not head or head[:12] in chunk:
        return chunk
    return f"{head}｜{chunk}"


DOC_MIN = 0.30           # 查询词覆盖率门槛（IDF 加权，未登录词按 idf_hi 计）：高于它直接收，不进模型
RARE_RATIO = 0.70        # 稀有词守卫：命中二元组的最大 idf 至少要到问句最大 idf 的 70%
# R90：词级口径的门槛。二元组覆盖率把「一句话的正常问法」当成不合格——
# 「工作台主色是什么蓝色」切成 8 个二元组，而答案只需要命中「主色」，
# 覆盖率 1/8=0.125 永远过不了 0.30。词级口径下这句话只有 3 个内容词（工作台/主色/蓝色），
# 命中 1–2 个就有 0.33–0.67，稀有词守卫仍然负责挡域外问题。
DOC_MIN_TOK = 0.34
RARE_RATIO_TOK = 0.70
RECALL_MODE = "tok"      # tok（R90 默认）| bigram（R89 口径，保留以便对照与回退）
RANK_MODE = "cover"      # cover（R90 默认）| bm25（实测更差，见 doc_lookup 注释）
RERANK_MIN = 0.22        # 边界带下沿：低于它连语义精排也不值得
SEM_MIN = 0.55           # 语义余弦门槛（向量已归一化，取值 0–1）
RERANK_TOPK = 10         # 每次最多重排多少段（1.5B 编码器在 CPU 上 ~1.5 s/次，必须限量）
SEM2_TOPK = 8            # 离线段向量索引每次取前几段
SEM2_GATE = 0.45         # 词形最高分没到这个数才算「没把握」，才值得花 1 s 编码查询
SEM2_MIN_CONTRAST = 0.55  # 语义路门槛：用「相对本语料分布的对比度」，不用余弦绝对值（见 sem_index）
_RERANK_CACHE: dict = {"texts": {}}   # 段落/查询 → 单位向量，跨请求复用
_DOC_INDEX: dict = {"key": None, "sections": []}   # [(path, text, bigrams)]


def _sem_ready() -> bool:
    """离线段向量索引是否**在线启用**。默认关闭，需显式 `COGNITION_SEM=1`。

    R80 全量索引（2018 段）实测：语义层 r@8 = 11/16（词形 6/16），但 r@1 只有 5/16；
    用对比度直接下判时域外问题 3/3 全部漏过（对比度 0.774–0.813 与正样本 0.595–0.904
    完全重叠）；改成「语义出候选 + 词形验候选」后域外回到 0/3，但也没有净增益
    （合流 hit@1 仍 6/16，与纯词形持平，多付 ~250 ms）。所以：**代码与索引保留、
    默认关**，换成 bge/gte 级编码器后设 COGNITION_SEM=1 即可启用，无需改代码。
    """
    if (os.getenv("COGNITION_SEM") or "").strip().lower() not in ("1", "on", "true", "yes"):
        return False
    try:
        from app import sem_index
        return sem_index.enabled()
    except Exception:
        return False


def _rerank_enabled() -> bool:
    """语义精排默认**关闭**。原因是被实测否决，不是没写完：

    R78 实验（`scripts/r78_retrieval_eval.py`，结果 `docs/r78-retrieval-eval.json`）
    在本机 4 线程 CPU 上用 1.5B 模型给 10 段边界候选打分，单次 doc_lookup 中位
    **14.7 s**（对照纯词形 6 ms），hit@1 只从 0.125 抬到 0.25——延迟涨 2400 倍换 +
    0.125 命中率，在任何交互式场景里都不成立。这条路径保留给离线批处理与后续换成
    小编码器（见论文 §6.4），在线默认走词形快路。
    """
    return os.getenv("COGNITION_RERANK", "0") in ("1", "true", "True")


def _unit(v: list[float]) -> list[float]:
    import math
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def _cos(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def _semantic(query: str, texts: list[str]) -> list[float] | None:
    """查询与候选段的余弦。嵌不可用就返回 None（上层退回纯字面，不降级成瞎猜）。"""
    from app import ai_local
    if not ai_local.embed_available():
        return None
    cache = _RERANK_CACHE["texts"]
    need_q = query not in cache
    need = [t for t in texts if t not in cache]
    payload = ([query] if need_q else []) + need
    if payload:
        try:
            vecs = ai_local.embed(payload)
        except Exception:
            return None
        if len(vecs) != len(payload):
            return None
        for t, v in zip(payload, vecs):
            if v:
                cache[t] = _unit(v)
        if len(cache) > 4000:
            cache.clear()
    qv = cache.get(query)
    if not qv:
        return None
    return [_cos(qv, cache[t]) if t in cache else 0.0 for t in texts]


META_MARKS = ("评测题", "负样本", "域外", "域内", "题面", "hit@", "负例",
              "claim_rate", "cognition_calib", "cognition_negatives")


def _is_meta(sec: str) -> bool:
    """这段是不是在谈**评测本身**（而不是在工作台本身）。

    R90 踩到的坑：报告和论文会把评测题原样抄进正文，于是「红楼梦后四十回是谁写的」
    这种域外题在语料里有了覆盖率 0.47–0.63 的"命中段"——那一段讲的是"这条题答错了"，
    不是答案。引述守卫只能挡住整句原样出现的那一段，挡不住同一个文件里的邻居段。
    所以按词汇做段级隔离：命中两个以上评测语汇的段落不进检索语料。
    """
    if os.getenv("COGNITION_DROP_META", "1") == "0":
        return False
    return sum(1 for m in META_MARKS if m in sec) >= 2


def _eval_questions() -> set[str]:
    """评测集里的问句（去空白、小写）。

    R79 已立的规矩是"评测集与知识库互斥"：评测产物不进语料。R90 又踩到它的反面——
    报告和论文里会**引用**题面（"包括《红楼梦》与咖啡因半衰期"），于是问题本身成了
    语料里覆盖率很高的"命中段"。位置无关，只要一段里原样出现任何一条评测问句，
    这段就是在谈评测，不是知识。
    """
    import glob
    out: set[str] = set()
    base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "eval", "datasets")
    for p in glob.glob(os.path.join(base, "*.jsonl")):
        try:
            for line in open(p, encoding="utf-8"):
                line = line.strip()
                if not line:
                    continue
                try:
                    q = json.loads(line).get("query") or ""
                except ValueError:
                    continue
                q = re.sub(r"\s+", "", q.lower())
                if len(q) >= 6:
                    out.add(q)
        except OSError:
            continue
    return out


def _eval_pairs() -> list[tuple[str, list[str]]]:
    """评测集里的 (问句, 期望答案) 对。

    R91 发现的一个**自己造出来的泄漏**：R90 的报告与论文里写了「限速用的什么算法 → 令牌桶」
    这种"题面 + 答案"并列的段，于是那段既命中问句、又包含答案串——它不是在讲实现，
    它是在讲这道题。只挡"题面原样出现"不够（R90 的隔离只挡了整句），必须连**答案键**
    一起挡：一段里同时出现某条评测问句和它的期望答案，就不是知识。
    """
    import glob
    out: list[tuple[str, list[str]]] = []
    base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "eval", "datasets")
    for p in glob.glob(os.path.join(base, "*.jsonl")):
        try:
            for line in open(p, encoding="utf-8"):
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                q = re.sub(r"\s+", "", (row.get("query") or "").lower())
                ex = [e.lower() for e in (row.get("expect") or []) if e]
                if len(q) >= 6 and ex:
                    out.append((q, ex))
        except OSError:
            continue
    return out


def _corpus() -> list[tuple[str, str, set]]:
    """建一次「句块 → 二元组」倒排用的语料，进程内缓存。

    评测产物（*eval*.json）不进语料：那是答案的落盘记录，拿它当知识库会自问自答。
    """
    import math
    from app import evolve
    roots = tuple(_doc_roots())
    if _DOC_INDEX["key"] == roots and _DOC_INDEX["sections"]:
        return _DOC_INDEX["sections"]
    secs: list[tuple[str, str, set]] = []
    eqs = _eval_questions() if os.getenv("COGNITION_EVAL_ISOLATION", "1") != "0" else set()
    pairs = _eval_pairs() if os.getenv("COGNITION_EVAL_ISOLATION", "1") != "0" else []
    skip_dirs = {"eval", "tests", "node_modules", ".git"}
    stamps: list[tuple[str, int, int]] = []
    for root in roots:
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d.lower() not in skip_dirs]
            for fn in files:
                if not fn.endswith((".md", ".html", ".txt", ".json")):
                    continue
                if "eval" in fn.lower():
                    continue
                p = os.path.join(dirpath, fn)
                try:
                    st = os.stat(p)
                    if st.st_size > 2_000_000:
                        continue
                    stamps.append((p, st.st_size, st.st_mtime_ns))
                    txt = open(p, encoding="utf-8", errors="ignore").read()
                except OSError:
                    continue
                for sec in _sections(txt):
                    if _is_meta(sec):
                        continue
                    if eqs:
                        flat = re.sub(r"\s+", "", sec.lower())
                        if any(q in flat for q in eqs):
                            continue
                        # 答案键：问句与它的期望答案并列出现在同一段 → 这段在讲这道题
                        if any(q in flat and any(e in flat for e in ex) for q, ex in pairs):
                            continue
                    secs.append((p, sec, set(evolve.bigrams(sec))))
    # 文档频率 → idf：「裙边」这种稀有词的证据力要远大于「怎么」「什么」
    df: dict[str, int] = {}
    for _p, _s, sb in secs:
        for b in sb:
            df[b] = df.get(b, 0) + 1
    n = max(len(secs), 1)
    idf = {b: math.log(1 + n / (1 + c)) for b, c in df.items()}
    _DOC_INDEX["idf"] = idf
    # 语料里从没出现过的二元组 = 信息量顶格（「唐朝」「皇帝」这类）。老口径给 log2 当默认，
    # 等于把「完全没见过」当成「到处都有」，于是靠「多少」这种词就能把覆盖率刷到 0.82。
    # 顶格取「语料内最大 idf」而不是 log(1+n)：小语料（单测夹具）里 log(1+n) 会远超真词 idf，
    # 让逐字正确的句子也过不了门槛；取最大 idf 则在大语料上与 log(1+n) 同量级，在小语料上自适应。
    _DOC_INDEX["idf_hi"] = max(idf.values()) if idf else math.log(2)
    _DOC_INDEX["key"] = roots
    _DOC_INDEX["sections"] = secs
    _DOC_INDEX["fp"] = _fingerprint(roots, stamps)
    return secs


# ---------------------------------------------------------------- R93：索引落盘
# 词级索引每次进程重建约 9 s（5500 段 × jieba 分词）。这 9 s 落在两个地方：
# 用户第一次提问（界面看起来像卡住）、以及 14 个测试夹具（全量测试从 6.5 min 涨到 9.4 min）。
# 落盘缓存把「每次重建」变「每次按 mtime 校验后载入」。
LEX_CACHE_VERSION = "v1"


def _cache_dir() -> str:
    base = os.getenv("WORKBENCH_WORKSPACE") or os.path.expanduser("~/.ai-workbench")
    d = os.path.join(base, "index", "lex")
    os.makedirs(d, exist_ok=True)
    return d


def _fingerprint(roots: tuple[str, ...], stamps: list[tuple[str, int, int]]) -> str:
    """语料指纹：路径 + 大小 + mtime，外加所有影响切分的开关。

    必须把 `COGNITION_EVAL_ISOLATION` 这类开关算进去——否则关掉隔离跑一次实验，
    缓存里就留着"带答案键"的语料，之后开着隔离也读不回来。
    """
    import hashlib
    h = hashlib.sha1()
    h.update(LEX_CACHE_VERSION.encode())
    for r in roots:
        h.update(os.path.abspath(r).lower().encode())
    for flag in ("COGNITION_EVAL_ISOLATION", "COGNITION_QUOTE_GUARD", "COGNITION_DROP_META"):
        h.update((flag + "=" + os.getenv(flag, "1")).encode())
    for p, size, mt in sorted(stamps):
        h.update(f"{os.path.abspath(p).lower()}|{size}|{mt}".encode())
    return h.hexdigest()[:16]


def lex_cache_info() -> dict:
    """只读：最近一份缓存的段数与时间（自检面板用，绝不触发构建、也不load 大文件）。"""
    try:
        names = [f for f in os.listdir(_cache_dir()) if f.endswith(".meta.json")]
    except Exception:
        return {}
    if not names:
        return {}
    try:
        newest = max((os.stat(os.path.join(_cache_dir(), f)).st_mtime, f) for f in names)[1]
        with open(os.path.join(_cache_dir(), newest), encoding="utf-8") as f:
            meta = json.load(f)
    except Exception:
        return {}
    return {"file": newest.replace(".meta.json", ""), "sections": int(meta.get("sections", 0)),
            "at": meta.get("at"), "fp": meta.get("fp")}


def _lex_load(fp: str):
    """载入缓存。任何异常都当成「没缓存」——缓存坏了不许让检索挂掉。"""
    if os.getenv("COGNITION_LEX_CACHE", "1") == "0" or not fp:
        return None
    path = os.path.join(_cache_dir(), f"lex-{fp}.json.gz")
    if not os.path.exists(path):
        return None
    try:
        import gzip
        import json as _json
        t0 = time.perf_counter()
        with gzip.open(path, "rt", encoding="utf-8") as f:
            data = _json.load(f)
        if data.get("version") != LEX_CACHE_VERSION:
            return None
        _DOC_INDEX.update({
            "tok_sets": [set(s) for s in data["tok_sets"]], "tok_counts": data["tok_counts"],
            "tok_dl": data["tok_dl"], "tok_avgdl": data["tok_avgdl"],
            "lower": data["lower"], "nospace": data["nospace"],
            "tok_idf": data["tok_idf"], "tok_hi": data["tok_hi"],
            "tok_df": data["tok_df"], "tok_n": data["tok_n"],
            "cooc": None,                      # 懒建：只在使用扩展时才需要
            "cache": {"hit": True, "ms": round((time.perf_counter() - t0) * 1000, 1)},
        })
        return _DOC_INDEX["tok_sets"]
    except Exception as e:
        logger.warning("lex cache load failed: %s", e)
        return None


def _lex_save(fp: str, payload: dict) -> None:
    if os.getenv("COGNITION_LEX_CACHE", "1") == "0" or not fp:
        return
    import gzip
    import json as _json
    path = os.path.join(_cache_dir(), f"lex-{fp}.json.gz")
    tmp = path + ".tmp"
    try:
        t0 = time.perf_counter()
        with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=3) as f:
            _json.dump(payload, f)
        os.replace(tmp, path)
        meta_path = os.path.join(_cache_dir(), f"lex-{fp}.meta.json")
        try:
            with open(meta_path, "w", encoding="utf-8") as mf:
                _json.dump({"fp": fp, "sections": payload.get("tok_n", 0),
                            "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}, mf)
        except OSError:
            pass
        _DOC_INDEX["cache"] = {"hit": False, "ms": round((time.perf_counter() - t0) * 1000, 1)}
        # 只保留最近 3 份：语料每改一次就是一个新指纹，不清理会越积越多
        olds = sorted((os.stat(os.path.join(_cache_dir(), f)).st_mtime, f)
                      for f in os.listdir(_cache_dir()) if f.endswith(".json.gz"))
        for _mt, name in olds[:-3]:
            try:
                os.remove(os.path.join(_cache_dir(), name))
            except OSError:
                pass
    except Exception as e:
        logger.warning("lex cache save failed: %s", e)


def _cooc() -> dict:
    """同段共现表（R91）。懒建：`EXPAND_MODE=off` 时一次都不该算。"""
    cooc = _DOC_INDEX.get("cooc")
    if cooc is not None:
        return cooc
    sets = _DOC_INDEX.get("tok_sets") or []
    df = _DOC_INDEX.get("tok_df") or {}
    mid = {w for w, c in df.items() if 3 <= c <= 400}
    pairs: dict[str, dict[str, int]] = {}
    for s in sets:
        ws = [w for w in s if w in mid]
        for a_i in range(len(ws)):
            a = ws[a_i]
            pa = pairs.setdefault(a, {})
            for b_i in range(a_i + 1, len(ws)):
                b = ws[b_i]
                pa[b] = pa.get(b, 0) + 1
                pairs.setdefault(b, {})[a] = pairs.setdefault(b, {}).get(a, 0) + 1
    _DOC_INDEX["cooc"] = pairs
    return pairs


def _query_terms(query: str) -> tuple[list[str], list[str]]:
    """把问句拆成**(已知词, 未知词)**，两类的处理方式完全不同。

    - 已知词（语料里出现过）：按 IDF 加权算覆盖率，负责"这段是不是在讲这件事"。
    - 未知词（语料里一次都没出现）：**必须在候选段里原样出现**，负责"这段凭什么算懂"。
      这一条是 R90 标定里逼出来的：只要放过未知词，「唐朝第三个皇帝是谁」就会靠
      「第三」这种常见词命中 12/13 条域外题（实测）。而反过来，把未知词一律当否决，
      jieba 的切分噪声（「可见性是怎么判定的」被切成 可见/性/是/判定，其中「性是」
      语料里没有）会把整条检索毒死。原样出现这条规则两个方向都对：唐朝真没有、
      「性是」在"可见性是"里本来就有。

    问句模式（是什么/怎么/多少…）先剥掉再切：它们是问法，不是内容。
    """
    import re
    q = (query or "").lower()
    for pat in ("是怎么", "是什么", "是多少", "是什", "什么", "怎么样", "怎么", "怎样",
                "如何", "为什么", "多少", "哪些", "哪个", "哪里", "哪儿", "请问", "帮我",
                "告诉我", "一下", "是谁", "了吗", "吗", "呢"):
        q = q.replace(pat, " ")
    toks = []
    for w in _cut(q):
        if len(w) >= 2 and not w.isdigit() and w not in _STOP and w not in toks:
            toks.append(w)
    known = [t for t in toks if t in _DOC_INDEX.get("tok_idf", {})]
    unseen = [t for t in toks if t not in _DOC_INDEX.get("tok_idf", {})]
    return known, unseen


def _rank_mode() -> str:
    """排序口径：`cover`（默认，覆盖率）| `bm25`（R90 实测更差，留作可复现）。"""
    return (os.getenv("COGNITION_RANK") or RANK_MODE).lower()


def _tok_index(secs) -> tuple[list[set], dict, float]:
    """词级倒排（R90）：每段的**内容词集合** + 词 IDF。

    为什么要再来一套：R77 起用的是二元组覆盖率，那是没有分词器时的替身——
    「工作台主色是什么蓝色」会切成「工作/作台/台主/主色/是什/什么/么蓝/蓝色」八个二元组，
    而答案只需要命中「主色」。分母天生被虚词撑大，`DOC_MIN=0.30` 于是只在
    "问题几乎复述原文"时才过的了。R89 已经为了让词级口径可用引入 jieba 分词，
    本轮把它接到检索上：**同一把尺，但量的是词**。
    """
    import math
    if _DOC_INDEX.get("tok_n") == len(secs) and _DOC_INDEX.get("tok_sets") is not None:
        return _DOC_INDEX["tok_sets"], _DOC_INDEX["tok_idf"], _DOC_INDEX["tok_hi"]
    cached = _lex_load(_DOC_INDEX.get("fp") or "")
    if cached is not None and len(cached) == len(secs):
        return cached, _DOC_INDEX["tok_idf"], _DOC_INDEX["tok_hi"]
    sets = [set(_content_tokens(t)) for _p, t, _b in secs]
    # 词频与平均长度：排序要用 BM25（见 doc_lookup），它需要 tf 与 |d|/avgdl
    counts = []
    for _p, t, _b in secs:
        c: dict[str, int] = {}
        for w in _content_tokens(t):
            c[w] = c.get(w, 0) + 1
        counts.append(c)
    dl = [sum(c.values()) for c in counts]
    avgdl = (sum(dl) / len(dl)) if dl else 1.0
    lower = [t.lower() for _p, t, _b in secs]
    nospace = [re.sub(r"\s+", "", s) for s in lower]
    df: dict[str, int] = {}
    for s in sets:
        for w in s:
            df[w] = df.get(w, 0) + 1
    n = max(len(sets), 1)
    idf = {w: math.log(1 + n / (1 + c)) for w, c in df.items()}
    hi = max(idf.values()) if idf else math.log(2)
    _DOC_INDEX.update({"tok_sets": sets, "tok_counts": counts, "tok_dl": dl,
                       "tok_avgdl": max(avgdl, 1.0), "lower": lower, "nospace": nospace,
                       "tok_idf": idf, "tok_hi": hi, "tok_n": len(secs),
                       "cooc": None, "tok_df": df})
    # R93：落盘。只存「分词结果」这一层，二进制共现表（R91）不落盘——它在
    # EXPAND_MODE=off 时根本用不上，落盘只会把文件撑大几倍。
    _lex_save(_DOC_INDEX.get("fp") or "", {
        "version": LEX_CACHE_VERSION, "tok_n": len(secs),
        "tok_sets": [list(s) for s in sets],   # set 不能 JSON 化，落盘存 list
        "tok_counts": counts, "tok_dl": dl, "tok_avgdl": max(avgdl, 1.0),
        "lower": lower, "nospace": nospace, "tok_idf": idf, "tok_hi": hi, "tok_df": df,
    })
    return sets, idf, hi


EXPAND_MAX = 3            # 一次查询最多补几个关联词：补多了等于换一道题
EXPAND_W = 0.55           # 关联词的权重折扣：它不是问句里的话，只是"可能同指"
EXPAND_MIN_CO = 3         # 共现次数下限：一次同段是巧合
EXPAND_MIN_PMI = 1.2      # PMI 下限：低于它说明两个词各自就很常见，同段不算证据
# R91 实测（24 条域内 + 13 条域外）：global 共现扩展在 `always` 下 hit@3 = 12（基线 11），
# 三档权重都一样；`fallback`（只在一条都没召回到时才扩）恒为 11，因为这条题集的失败
# 形态是"召回到了错的"，不是"什么都没召回到"。**默认关闭**——+1 在 24 条样本上属于噪声，
# 而扩出来的邻居肉眼可见是垃圾（「限速」→`用尽`/`burst`/`突发`），
# 这种机制一旦默认开启，用户看不到它是怎么错的。保留开关以便复现与后续改造。
EXPAND_MODE = "off"       # off（默认）| fallback（空结果才扩）| always（总是扩）


def _expand_terms(known: list[str], seen: set[str]) -> dict[str, float]:
    """R91：用**同段共现**给问句补关联词（受限查询扩展）。

    动机来自 R90 的残余 8 条：问句用通用词、答案用专名（「限速」↔「令牌桶」）。
    词面检索对这类题在原理上无解，而在线句向量精排（R78，14.7 s）与小模型编码器
    （R80）都已实测否决。剩下的廉价手段只有一种：**从语料自身找"这两个词常在同一段
    里出现"**——不引入模型、不引入外部词典，也不碰评测题（否则就是作弊）。

    纪律：
    - 只扩展**已知词**的邻居，未知词一律不动（未知词守卫照旧，问句里的专名不许被"猜"）；
    - 最多 `EXPAND_MAX` 个、权重打 `EXPAND_W` 折，扩展后仍要过同一套门槛与稀有词守卫；
    - 已经在问句里的词不再重复加权重。
    """
    if os.getenv("COGNITION_EXPAND", "1") == "0":
        return {}
    import math
    cooc = _cooc()
    idf = _DOC_INDEX.get("tok_idf") or {}
    df = _DOC_INDEX.get("tok_df") or {}
    n = max(_DOC_INDEX.get("tok_n", 0), 1)
    if not cooc:
        return {}
    cand: list[tuple[float, str]] = []
    for t in known:
        pa = cooc.get(t) or {}
        for b, c in pa.items():
            if c < EXPAND_MIN_CO or b in seen:
                continue
            # 只收"像个词"的邻居：数字串、纯符号在共现表里全是噪声
            # （实测「限速」的第一名邻居曾是 `703.7`——那是报告里的耗时表格）。
            if not (re.search(r"[\u4e00-\u9fff]", b) or re.search(r"[A-Za-z]", b)):
                continue
            cb = df.get(b, 1)
            ct = df.get(t, 1)
            # PMI = log( p(a,b) / (p(a)p(b)) ) = log( c·N / (df_a·df_b) )
            # 两个词各自越常见、同段越不稀奇；取对数才能跨词比较。
            pmi = math.log(max((c * n) / max(ct * cb, 1), 1e-9))
            if pmi < EXPAND_MIN_PMI:
                continue
            cand.append((pmi, b))
    cand.sort(reverse=True)
    out: dict[str, float] = {}
    for _pmi, b in cand:
        if b in out:
            continue
        out[b] = idf.get(b, 0.0) * EXPAND_W
        if len(out) >= EXPAND_MAX:
            break
    return out


PERSONAS = ("product", "report", "paper")
PERSONA_BONUS = 0.05          # 产品语料同分优先；不足以让弱命中压过强命中
PERSONA_FALLBACK = 0.55       # 产品层最高分低于此值时才去研究档案里翻（R81 实测值）


def persona_of(path: str) -> str:
    """给语料段打 persona 标签（R81）。

    为什么必须分：`docs/R7x_REPORT.md` 与论文里写着方法的阈值与数字，它们既是
    「系统对自己的记录」，又会和产品问题抢召回的 top1。R79、R80 连续两轮被
    「报告里写了评测题面」反噬，说明靠自律不够——分层是结构约束，不是风格约定。

    - `paper`：论文（含 docx/pdf 无关，只看文件名带 paper）
    - `report`：轮次报告 / 评测与过程记录
    - `product`：其余（README、API 索引、legal、hud 页面等对外资料）
    """
    name = os.path.basename(path).lower()
    if "paper" in name:
        return "paper"
    if "report" in name or name.startswith(("r7", "r8")) and "eval" in name:
        return "report"
    return "product"


def _persona_split(secs: list[tuple[str, str, set]]) -> tuple[list, list]:
    prod, arch = [], []
    for s in secs:
        (prod if persona_of(s[0]) == "product" else arch).append(s)
    return prod, arch


def doc_lookup(query: str, k: int = 3, personas: tuple[str, ...] | None = None) -> list[dict]:
    """二级：本地资料（docs/、hud/ 下的 md 与 html）。不联网也能"查"。

    四段式：
    1. **词形快路**：IDF 加权查询覆盖率 ≥ DOC_MIN(0.30) 直接收——零模型成本。
    2. **语义慢路（R78，默认关）**：覆盖率落在 [RERANK_MIN, DOC_MIN) 的边界候选，交给
       句向量精排；逐段现场编码，实测 14.7 s/次，已否决，只留离线开关。
    3. **离线语义索引（R80，默认关）**：段向量线下算一次落库，在线只编码查询一句 + 一次
       矩阵乘。分工是「语义出候选、词形验候选」——因为实测这一层 r@8 = 11/16 而 r@1 只有
       5/16：它擅长把答案捞进候选池，不擅长判断对错。域外拒答仍由词形那把尺负责。
    4. **persona 分层（R81）**：先只在 `product` 语料里找；**产品语料一条都不中**才回退到
       轮次报告与论文，并在结果里标 `persona=report|paper`——让「这是研究记录，不是产品
       说明」对用户可见，而不是让报告悄悄冒充产品文档。

    为什么需要第二段：字面覆盖率解决不了同义改写（「手机窄屏上按钮怎么摆」对不上
    「移动端操作区用图标在上、文字在下」），也解决不了反向错误（文档里恰好引用过
    这句话本身时覆盖率为 1.0，但它并不是答案）——这两类都只能靠语义。
    """
    import math
    from app import evolve, sem_index
    qb = [b for b in dict.fromkeys(evolve.bigrams(query)) if b]
    if not qb:
        return []
    secs = _corpus()
    tok_sets, tok_idf, tok_hi = _tok_index(secs)
    idf = _DOC_INDEX.get("idf", {})
    hi = _DOC_INDEX.get("idf_hi", math.log(2))
    qidf = {b: idf.get(b, hi) for b in qb}
    total = sum(qidf.values()) or 1.0
    # 稀有词守卫：问句里最有信息量的那个二元组若一个都没命中，覆盖率再高也不算懂
    # （R79：「一共有多少位皇帝」靠「多少」这类通用二元组就能刷到 0.82）
    rare_need = RARE_RATIO * max(qidf.values())

    qtoks = _content_tokens(query)
    known, unseen = _query_terms(query)
    # R90 修掉一个会毒死整条检索的真 bug：jieba 偶尔切出语料里根本不存在的伪词
    # （「可见性是怎么判定的」→ 可见 / **性是** / 判定），而旧守卫要求"最高 idf 的那个
    # 词必须命中"——伪词的 df=0、idf 顶格，于是**每一段都不合格**，查询直接返回空。
    # 现在把"语料里没有这个词"单独处理：未知词必须在候选段里**原样出现**才算数。
    qtidf = {t: tok_idf[t] for t in known}
    qttotal = sum(qtidf.values()) or 1.0
    # R91：受限查询扩展（同段共现）。注意它只进**分子**、不进分母——
    # 补进来的词是"可能同指"，不能因为补了就要求原文也必须命中它们，
    # 否则每加一个词就把真命中摊薄一次，等于自己给自己降分。
    xtidf = _expand_terms(known, set(qtoks))
    # 门槛与稀有比都读环境变量：R90 的标定（hit@k vs 域外误答）要靠扫这两根轴，
    # 硬编码就只能改代码才能扫。默认值与常量一致，线上行为不变。
    doc_min_tok = float(os.getenv("COGNITION_DOC_MIN_TOK", DOC_MIN_TOK))
    rare_ratio_tok = float(os.getenv("COGNITION_RARE_TOK", RARE_RATIO_TOK))
    rare_need_tok = rare_ratio_tok * max(qtidf.values()) if qtidf else 0.0
    mode = (os.getenv("COGNITION_RECALL") or RECALL_MODE).lower()
    # R90：引述守卫。评测报告里会把题面原样抄进正文（"包括「红楼梦后四十回是谁写的」"），
    # 于是**问题本身**成了语料里覆盖率 1.0 的一段——它引的是题，不是答。
    # 判据：整句问题去掉空白后原样出现在这一段里 → 这段是在谈这个问题，不是答案。
    qkey = re.sub(r"\s+", "", (query or "").lower())
    quote_guard = os.getenv("COGNITION_QUOTE_GUARD", "1") != "0"

    def _score(i: int, sb: set, xt: dict | None = None) -> tuple[float, str]:
        """一段的分数：(覆盖率, 走的口径)。0 表示这段不该进结论。

        `xt` 是 R91 的关联词权重；只在**第一遍什么都没召回到**才非空（见 `_scan` 的调用处）。
        """
        if quote_guard and len(qkey) >= 6 and qkey in _DOC_INDEX["nospace"][i]:
            return 0.0, ""
        tok_cov = 0.0
        if mode != "bigram" and (qtidf or xt):
            # 未知词守卫：问句里语料没见过的词，必须在这一段里原样出现
            for u in unseen:
                if u not in _DOC_INDEX["lower"][i]:
                    return 0.0, ""
            hit_t = [t for t in qtidf if t in tok_sets[i]]
            hit_x = [t for t in (xt or {}) if t in tok_sets[i]]
            # 稀有词锚点：问句自己最有信息量的词命中，**或者**关联词里最有信息量的命中。
            # R91 之前只认前半句，于是"只靠关联词才对上的段"永远进不了结论——
            # 扩展词根本救不了任何一条题（实测三档权重全 11/24，纹丝不动）。
            # 关联词的权重是打过折的，比较前先还原成未折扣量纲。
            anchor = 0.0
            if hit_t:
                anchor = max(anchor, max(qtidf[t] for t in hit_t))
            if hit_x:
                anchor = max(anchor, max(xt[t] for t in hit_x) / max(EXPAND_W, 1e-6))
            if anchor >= rare_need_tok:
                got = sum(qtidf[t] for t in hit_t)
                if hit_x:
                    got += sum(xt[t] for t in hit_x)
                tok_cov = min(got / qttotal, 1.0)
                if tok_cov < doc_min_tok:
                    tok_cov = 0.0
        if mode == "bigram":
            tok_cov = 0.0
        bg_cov = 0.0
        hit = [b for b in qb if b in sb]
        if hit and max(qidf[b] for b in hit) >= rare_need:
            bg_cov = sum(qidf[b] for b in hit) / total
            if bg_cov < DOC_MIN:
                bg_cov = 0.0
        if tok_cov >= bg_cov and tok_cov > 0:
            # via 保持 "lexical" 不变（前端与既有测试认这个值），口径单独用 recall 报告，
            # 免得"换了个口径"变成"换了个结论来源"。
            return tok_cov, "lexical"
        if bg_cov > 0:
            return bg_cov, "lexical"
        return 0.0, ""

    def _bm25(i: int) -> float:
        """R90：入结论之后的**排序**用 BM25，而不是覆盖率。

        覆盖率有个结构性毛病：它奖励"命中更多词"，而一段讲通用架构的长文往往能顺带
        命中三四个常见词，从而压过真正一句话给出答案的短段。BM25 的两项（idf 权重 +
        长度归一）正好治这个——稀有词值钱，长文按比例打折。
        """
        k1, b = 1.2, 0.75
        cnt = _DOC_INDEX["tok_counts"][i]
        dl = _DOC_INDEX["tok_dl"][i]
        avgdl = _DOC_INDEX["tok_avgdl"]
        s = 0.0
        for t, w in qtidf.items():
            f = cnt.get(t, 0)
            if not f:
                continue
            s += w * (f * (k1 + 1)) / (f + k1 * (1 - b + b * dl / avgdl))
        return s

    def _scan(subset, xt: dict | None = None) -> tuple[dict, list]:
        best: dict[str, dict] = {}
        border: list[dict] = []
        for i, p, text, sb in subset:
            cov, via = _score(i, sb, xt or {})
            if cov <= 0:
                # 边界带仍然按二元组算（语义路只在"差一点"时才值得花一次编码）
                hit = [b for b in qb if b in sb]
                if not hit or max(qidf[b] for b in hit) < rare_need:
                    continue
                bcov = sum(qidf[b] for b in hit) / total
                if bcov >= RERANK_MIN:
                    border.append({"path": p, "text": text, "score": bcov})
                continue
            # 产品语料同分时排前面：+0.05 只是打破平局，不足以让弱命中压过强命中
            score = cov + (PERSONA_BONUS if persona_of(p) == "product" else 0.0)
            # R90 实测：BM25 排序把 hit@3 从 11 拉到 10（`COGNITION_RANK=bm25` 可复现），
            # 与 R79 否决 BM25 的结论一致。默认仍按覆盖率排，BM25 只留作可复现实验。
            rank = (_bm25(i) if _rank_mode() == "bm25" else score) + \
                (PERSONA_BONUS if persona_of(p) == "product" else 0.0)
            cur = best.get(p)
            if cur is None or rank > cur["rank"]:
                best[p] = {"path": p, "text": text, "score": score, "rank": rank, "via": via}
        border.sort(key=lambda x: -x["score"])
        return best, border[:RERANK_TOPK]

    def _scan_all(xt: dict | None = None):
        if personas:
            subset = [(i,) + s for i, s in enumerate(secs) if persona_of(s[0]) in personas]
            return _scan(subset, xt)
        prod, arch = [], []
        for i, s in enumerate(secs):
            (prod if persona_of(s[0]) == "product" else arch).append((i,) + s)
        best_by_file, border = _scan(prod, xt)
        # 产品语料优先，但**不独占**：产品文档解答不了「系统内部细节」这类问题时，
        # 报告与论文仍然要给得出来，只是排在后面并标注 persona。
        prod_top = max((h["score"] for h in best_by_file.values()), default=0.0)
        if prod_top < PERSONA_FALLBACK:
            arch_best, arch_border = _scan(arch, xt)
            for p, h in arch_best.items():
                cur = best_by_file.get(p)
                if cur is None or h["score"] > cur["score"]:
                    best_by_file[p] = h
            border = (border + arch_border)[:RERANK_TOPK]
        return best_by_file, border

    # R91：两遍检索。第一遍只用问句自己的词；一条都没召回到，才拿同段共现的关联词
    # 补一次（`fallback`）。理由是 PRF 的老规矩——扩展只在"没答案"时才值得冒精度风险，
    # 有答案时补词只会把本来就对的排序搅乱。
    expand_mode = (os.getenv("COGNITION_EXPAND_MODE") or EXPAND_MODE).lower()
    used_expand = False
    if expand_mode == "always" and xtidf:
        best_by_file, border = _scan_all(xtidf)
        used_expand = bool(best_by_file)
    else:
        best_by_file, border = _scan_all(None)
        if not best_by_file and xtidf and expand_mode != "off":
            best_by_file, border = _scan_all(xtidf)
            used_expand = bool(best_by_file)

    if border and _rerank_enabled():
        sims = _semantic(query, [b["text"] for b in border])
        if sims:
            for b, cos in zip(border, sims):
                if cos < SEM_MIN:
                    continue
                p = b["path"]
                cur = best_by_file.get(p)
                if cur is None or cos > cur["score"]:
                    best_by_file[p] = {"path": p, "text": b["text"],
                                       "score": cos, "via": "semantic"}

    # 第三路：离线段向量索引（R80）。这是 R78 那次否决的正确做法——编码搬到线下，
    # 在线只编码查询一句、做一次矩阵乘。
    #
    # 实测（R80，2018 段全量索引，16 正样本 + 3 域外）否掉了「用对比度直接下判」：
    # 正样本 top1 对比度 0.595–0.904、域外 0.774–0.813，两者完全重叠——对比度不是
    # 可迁移的「懂/不懂」信号。但同一批实测给了另一条路：**语义的 r@8 = 11/16，
    # 而词形层只有 6/16**。也就是说这一层不擅长「判对错」，却很擅长「把答案捞进候选池」。
    # 于是分工改成：语义出候选，词形验候选（覆盖率与稀有词守卫都是现成的、6 ms 的）。
    # 语义候选必须过与快路同一把尺（DOC_MIN + RARE_RATIO），才允许进结论。
    lex_best = max((h.get("score", 0) for h in best_by_file.values()), default=0.0)
    if _sem_ready() and (not best_by_file or lex_best < SEM2_GATE):
        try:
            s = sem_index.search(query, k=SEM2_TOPK)
        except Exception:                  # 索引损坏/模型卸载：退回词形，不能整条检索失败
            s = {}
        for h in s.get("hits") or []:
            if h["contrast"] < SEM2_MIN_CONTRAST:
                continue                   # 对比度只当粗筛，不做最终判据
            text = h.get("text") or ""
            sb = set(evolve.bigrams(text))
            hit = [b for b in qb if b in sb]
            if not hit:
                continue                   # 候选里一个字都对不上：不认
            if max(qidf[b] for b in hit) < rare_need:
                continue
            cov = sum(qidf[b] for b in hit) / total
            if cov < DOC_MIN:
                continue                   # 语义捞上来的候选，也要过词形这把尺
            p = h["path"]
            cur = best_by_file.get(p)
            if cur is not None and cur.get("score", 0) >= DOC_MIN:
                continue                       # 词形已经很有把握，不拿语义去覆盖它
            best_by_file[p] = {"path": p, "text": text, "score": cov,
                               "via": "semantic-verified"}

    hits = [{"title": _rel(p), "url": "file:///" + p.replace("\\", "/"),
             "snippet": h["text"][:280], "tier": "doc",
             "score": round(h["score"], 3), "rank": round(h.get("rank", h["score"]), 3),
             "via": h.get("via", "lexical"), "recall": mode,
             "persona": persona_of(p), "source": "local-docs"}
            for p, h in best_by_file.items()]
    hits.sort(key=lambda h: -h.get("rank", h["score"]))
    return hits[:k]


def _rel(p: str) -> str:
    best = p
    for root in _doc_roots():
        try:
            r = os.path.relpath(p, os.path.dirname(root))
        except ValueError:
            continue
        if len(r) < len(best):
            best = r
    return best


def lookup(query: str, budget: int = 3, allow_web: bool = True) -> dict:
    """三级检索。返回 {hits, tiers_used, web_error}，并把命中写入签名快记忆。"""
    tiers: list[str] = []
    hits: list[dict] = []

    mem = recall(query, k=max(budget * 2, 4))
    # R89：只有"问的是同一件事"的记忆才配占预算。原来只要 value 里有点词汇重合就
    # 被排在文档之前，于是几段无关旧记忆长期把真正能回答的文档挤出去（实测 12 条
    # 正例里 10 条拿回的是同一段 R88 报告）。
    mem = [m for m in mem if m.get("key_score", 0.0) >= float(os.getenv("COGNITION_MEM_KEY_MIN", "0.5"))]
    if mem:
        tiers.append("memory")
        for h in mem[:budget]:
            hits.append({"title": h["key"], "url": h["source_uri"], "snippet": h["value"],
                         "tier": "memory", "score": h["score"], "source": "signed-memory"})

    if len(hits) < budget:
        d = doc_lookup(query, k=budget - len(hits))
        if d:
            tiers.append("doc")
            hits.extend(d)

    web_error = ""
    if len(hits) < budget and allow_web:
        if _web_down_left() > 0:
            tiers.append("web:cooling")             # 熔断中：显式标"没查"，不是"查了没有"
        else:
            prov = _provider()
            try:
                w = prov.search(query, k=budget - len(hits))
                if w:
                    tiers.append("web")
                    hits.extend(w)
                else:
                    tiers.append("web:" + prov.name)
            except Exception as e:                  # 网络不可达：记下来，不编答案
                web_error = f"{type(e).__name__}: {str(e)[:80]}"
                tiers.append("web:error")
                _web_mark_down()                    # 熔断：接下来 5 分钟不再白等这 6 s

    # 查得即落库（带签名与来源）：下一次同类问题就不必再查——这就是"学会了"
    # key 用「提问原句」而不是标题：同一句话再问，dice=1.0，必然命中。
    # R89 加了**观测准入**：证据和问题几乎不相干时不许落库。否则"NBA 谁夺冠"
    # 也会把随手抓到的一段工作台文档存成"答案"，第二次问就变成"我知道"——这正是
    # 之前 34 条评测题（含 10 条域外）全被判 0.86 的第二个来源。
    store_min = float(os.getenv("COGNITION_STORE_MIN", "0.5"))
    stored, skipped = [], 0
    for h in hits:
        if h["tier"] == "web" and not h.get("snippet"):
            continue
        body = (h.get("snippet") or h.get("title") or "").strip()
        if not body:
            continue
        if support_score(query, [{"snippet": body, "title": h.get("title") or ""}]) < store_min:
            skipped += 1
            continue
        value = (f"【{h.get('title') or '来源'}】" + body)[:1500]
        rec = remember(query[:200], value, h.get("url") or "", ttl=int(h.get("ttl") or 7 * 86400))
        stored.append({"id": rec["id"], "source_uri": rec["source_uri"]})
    return {"hits": hits[:budget], "tiers": tiers, "web_error": web_error,
            "stored": stored, "skipped_irrelevant": skipped}


def prune_mislearned(min_support: float = 0.5) -> dict:
    """清掉历史上"准入没做"时存进来的错记忆（key 与 value 内容词对不上）。

    可撤回原则的运维面：错的东西能被删干净，而且删的是哪几条要能说清。
    """
    with _db() as c:
        rows = c.execute("SELECT id, key, value FROM cognition_memory").fetchall()
        bad = [r["id"] for r in rows
               if support_score(r["key"] or "", [{"snippet": r["value"] or ""}]) < min_support]
        for mid in bad:
            c.execute("DELETE FROM cognition_memory WHERE id=?", (mid,))
        c.commit()
    return {"before": len(rows), "deleted": len(bad), "ids": bad[:50]}


def memory_confidence(query: str, floor: float = 0.62) -> float:
    """快记忆里已经有带签名的答案 → 这件事算「知道」。

    这是双速记忆之间唯一的在线通道：查过的东西不必再查。

    R89 修掉一个真 bug：这里原本看的是 `recall()` 的分数，而 `recall()` 的分数是
    `max(dice(key), dice(value))`。value 是 1500 字的正文，**"的/是/什么/怎么" 这类
    高频二元组会把它顶到 0.62 以上**，于是一句完全无关的话也能拿到 0.86——快记忆
    变成了"永远知道"。实测：34 条评测题（含 10 条域外）**每一条**都被判 0.86。
    现在改成只看**问题原句之间**的内容词重合（jieba 分词、去停用词、Jaccard），
    同一句话再问仍然是 1.0（R77 那条守卫照样过），而"问的是别的事"拿不到分。
    """
    sim = key_similarity(query)
    return 0.86 if sim >= floor else 0.0


_STOP = set("""的 了 是 在 有 和 与 就 都 也 很 又 再 还 这 那 一个 一些 什么 怎么 怎样 如何
多少 哪里 哪个 哪些 我们 你们 他们 它们 自己 一下 可以 需要 现在 时候 为什么 因为 所以
但是 如果 以及 或者 然后 这样 那样 这些 那些 里面 上面 下面 之后 之前 到底 究竟 关于
请问 帮我 告诉 一下 什么样 是不是 有没有""".split())


def _tokens(text: str) -> set[str]:
    """内容词集合。只用于"两句话是不是在问同一件事"。"""
    return set(_content_tokens(text))


def key_similarity(query: str, limit: int = 2000) -> float:
    """与快记忆里**问题原句**的最大内容词 Jaccard。签名不符、已过期的不参与。"""
    q = _tokens(query)
    if not q:
        return 0.0
    with _db() as c:
        rows = c.execute("SELECT * FROM cognition_memory ORDER BY id DESC LIMIT ?",
                         (int(limit),)).fetchall()
    best = 0.0
    for r in rows:
        if _expired(r) or not verify(r):
            continue
        k = _tokens(r["key"] or "")
        if not k:
            continue
        j = len(q & k) / len(q | k)
        if j > best:
            best = j
            if best >= 1.0:
                break
    return round(best, 4)


