"""R28：自我进化 —— 从真实交互里学路由，用固定基准证明它真的变好了。

这一轮不假装训了 LoRA。先把「可验收的进化」拆成三步，每步都有数字：

1. **采集**：每次副驾跑技能，把「这句话 + 调了哪个技能 + 参数 + 成没成」落 `evolve_samples`；
2. **学**：把样本收敛成 `learned_routes`（同一句话同一技能合并计权，字符二元组做模糊键）；
3. **验**：固定基准集上跑「规则规划器 vs 规则+学到的路由」，命中率必须涨，涨了多少写进 `evolve_runs`。

为什么不是直接微调：本机只有 llama.cpp 推理运行时，没有 torch/peft，1.5B 的 LoRA 在这台机器上
既训不动也验不准。路由适配是**同一套数据的下游消费者**——将来 `dataset()` 导出的 JSONL
直接能喂给 LoRA，而今天的命中率变化是真的可复现。
"""

import hashlib
import json
import re
import time
from datetime import datetime, timezone

from app.db import get_conn

PUNCT = re.compile(r"[\s，。,.!！?？、；;：:\"'“”‘’（）()\[\]{}<>《》…—\-_/\\|]+")
FUZZY_MIN = 0.45          # 规则无解时才用的下限：低于它宁可说"没听懂"，也别乱调技能
STRONG_MIN = 0.90         # 规则已有结论时，只有这么像才允许改写
MIN_ROUTE_HITS = 1        # 一条路至少被看到一次才敢用


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize(text: str) -> str:
    """同一句话的规范化键：去标点空白、小写。"""
    return PUNCT.sub("", (text or "").strip().lower())


def bigrams(text: str) -> list[str]:
    s = normalize(text)
    if len(s) < 2:
        return [s] if s else []
    return [s[i:i + 2] for i in range(len(s) - 1)]


def _cos(a: list[str], b: list[str]) -> float:
    if not a or not b:
        return 0.0
    from collections import Counter
    ca, cb = Counter(a), Counter(b)
    dot = sum(v * cb.get(k, 0) for k, v in ca.items())
    na = sum(v * v for v in ca.values()) ** 0.5
    nb = sum(v * v for v in cb.values()) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


def _dice(a: list[str], b: list[str]) -> float:
    """重叠系数版相似度。中文短句里查询常是样本的子集，余弦会被长度惩罚，Dice 不会。"""
    if not a or not b:
        return 0.0
    from collections import Counter
    ca, cb = Counter(a), Counter(b)
    inter = sum(min(v, cb.get(k, 0)) for k, v in ca.items())
    return 2 * inter / (len(a) + len(b))


# ---------------- 采集 ----------------

def capture(text: str, tool: str, args: dict | None = None, ok: bool = True,
            source: str = "run", session_id: int | None = None) -> int:
    """记一条交互样本。fail 的也记——"这句话不该这么理解"同样是有用的负样本。"""
    t = (text or "").strip()
    if not t or not tool:
        return 0
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO evolve_samples(text, text_key, tool, args_json, ok, source, session_id, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (t[:400], normalize(t), tool, json.dumps(args or {}, ensure_ascii=False),
             1 if ok else 0, source, session_id, _now()))
        conn.commit()
        return int(cur.lastrowid)


def capture_from_log(limit: int = 500) -> dict:
    """从已有的 ai_actions + ai_messages 里回填样本：动作成功、且能对上最近一句用户话。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT a.id, a.session_id, a.tool, a.args_json, a.ok, a.at "
            "FROM ai_actions a ORDER BY a.id DESC LIMIT ?", (limit,)).fetchall()
        added = 0
        for r in rows:
            u = conn.execute(
                "SELECT content AS text FROM ai_messages WHERE session_id=? AND role='user' AND at<=? "
                "ORDER BY id DESC LIMIT 1", (r["session_id"], r["at"])).fetchone()
            if not u:
                continue
            dup = conn.execute(
                "SELECT 1 FROM evolve_samples WHERE text_key=? AND tool=? AND ok=? LIMIT 1",
                (normalize(u["text"]), r["tool"], r["ok"])).fetchone()
            if dup:
                continue
            conn.execute(
                "INSERT INTO evolve_samples(text, text_key, tool, args_json, ok, source, session_id, created_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (u["text"][:400], normalize(u["text"]), r["tool"], r["args_json"] or "{}",
                 r["ok"], "log", r["session_id"], _now()))
            added += 1
        conn.commit()
    return {"scanned": len(rows), "added": added}


# ---------------- 学 ----------------

def rebuild_routes() -> dict:
    """把成功样本收敛成路由。同一个 text_key 命中多个技能时按票数取胜者。

    每条路由都记来源：只要有一个真样本支撑就是 `run`，全靠演示样本才是 `demo`。
    严格评测只看 `run`/`seed`，否则基准集会用自己的另一种说法给自己打分。
    """
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT text, text_key, tool, args_json, source, COUNT(*) AS n FROM evolve_samples "
            "WHERE ok=1 GROUP BY text_key, tool, source").fetchall()
        best: dict[str, dict] = {}
        for r in rows:
            k = r["text_key"]
            b = best.get(k)
            if b is None:
                best[k] = {"text": r["text"], "tool": r["tool"], "args_json": r["args_json"],
                           "hits": r["n"], "sources": {r["source"]}}
            else:
                b["hits"] += r["n"]
                b["sources"].add(r["source"])
                if r["n"] > b.get("_top", 0):
                    b.update(text=r["text"], tool=r["tool"], args_json=r["args_json"], _top=r["n"])
        conn.execute("DELETE FROM learned_routes")
        # 路由 id 会变，旧向量必然错位，一起清掉（下次 eval / 建索引时重算）
        try:
            conn.execute("DELETE FROM route_vectors")
        except Exception:
            pass
        for k, v in best.items():
            if v["hits"] < MIN_ROUTE_HITS:
                continue
            srcs = v["sources"]
            # 演示样本只在自己人里算 demo；出厂短语算 seed；其余（run/chat/expand）都是真样本。
            # R33 修过一次：expand 之前被错误地归成 seed，导致"扩出来的说法"和"出厂短语"混成一锅。
            src = "demo" if srcs == {"demo"} else ("seed" if srcs == {"seed"} else "run")
            conn.execute(
                "INSERT INTO learned_routes(text_key, sample_text, tool, args_json, hits, weight, "
                "source, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (k, v["text"][:400], v["tool"], v["args_json"], v["hits"], float(v["hits"]), src, _now()))
        conn.commit()
        n = conn.execute("SELECT COUNT(*) c FROM learned_routes").fetchone()["c"]
        bysrc = conn.execute("SELECT source, COUNT(*) c FROM learned_routes GROUP BY source").fetchall()
        tools = conn.execute("SELECT tool, COUNT(*) c FROM learned_routes GROUP BY tool ORDER BY c DESC").fetchall()
    return {"routes": n, "by_source": {x["source"]: x["c"] for x in bysrc},
            "by_tool": {t["tool"]: t["c"] for t in tools}}


def routes(limit: int = 200) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM learned_routes ORDER BY weight DESC, id DESC LIMIT ?", (limit,)).fetchall()
    return [{"id": r["id"], "text": r["sample_text"], "tool": r["tool"],
             "args": json.loads(r["args_json"] or "{}"), "hits": r["hits"],
             "weight": round(r["weight"], 2),
             "source": (r["source"] if "source" in r.keys() else "run"),
             "updated_at": r["updated_at"]} for r in rows]


def match(message: str) -> dict | None:
    """先精确键，再二元组余弦模糊。返回 {tool, args, score, how}。"""
    key = normalize(message)
    if not key:
        return None
    with get_conn() as conn:
        exact = conn.execute("SELECT * FROM learned_routes WHERE text_key=? LIMIT 1", (key,)).fetchone()
        if exact:
            return {"tool": exact["tool"], "args": json.loads(exact["args_json"] or "{}"),
                    "score": 1.0, "how": "exact", "text": exact["sample_text"]}
        rows = conn.execute("SELECT * FROM learned_routes").fetchall()
    q = bigrams(message)
    best, best_s = None, 0.0
    for r in rows:
        rb = bigrams(r["sample_text"])
        s = max(_cos(q, rb), _dice(q, rb))
        # 权重只做轻微加成：见过 5 次的句子不该压过一次的精确语义
        s = s * (1.0 + min(r["weight"], 5.0) * 0.01)
        if s > best_s:
            best, best_s = r, s
    if best and best_s >= FUZZY_MIN:
        return {"tool": best["tool"], "args": json.loads(best["args_json"] or "{}"),
                "score": round(min(best_s, 1.0), 4), "how": "fuzzy", "text": best["sample_text"]}
    return None


# ---------------- 向量一路（R29） ----------------

VEC_MIX = 0.55          # 混合打分里向量占的比重；字面占 1-VEC_MIX
VEC_MIN = 0.60          # 规则无解时，混合分下限（比纯字面的 0.45 高，因为向量那半会虚高）
VEC_STRONG = 0.82       # 规则有结论时，混合分要这么高才改


def _unit(v: list[float]) -> list[float]:
    n = sum(x * x for x in v) ** 0.5
    return [x / n for x in v] if n else v


def _dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def embed_ready() -> bool:
    """模型可用且没被显式关掉。测试里用 EVOLVE_EMBED=0 固定走字面路径。"""
    import os
    if os.getenv("EVOLVE_EMBED", "1") in ("0", "false", "False", ""):
        return False
    try:
        from app import ai_local
        return ai_local.embed_available()
    except Exception:
        return False


def build_vectors(force: bool = False) -> dict:
    """给每条路由算一份向量，存 `route_vectors`。已算过的跳过（除非 force）。"""
    from app import ai_local
    rows = routes(1000)
    if not rows:
        return {"ok": True, "vectors": 0, "skipped": 0, "reason": "no_routes"}
    with get_conn() as conn:
        have = {r["route_id"] for r in conn.execute("SELECT route_id FROM route_vectors")}
    todo = [r for r in rows if force or r["id"] not in have]
    if not todo:
        return {"ok": True, "vectors": 0, "skipped": len(rows)}
    try:
        vecs = ai_local.embed([r["text"] for r in todo])
    except Exception as e:
        return {"ok": False, "vectors": 0, "skipped": len(rows), "error": str(e)}
    with get_conn() as conn:
        for r, v in zip(todo, vecs):
            conn.execute("INSERT OR REPLACE INTO route_vectors(route_id, dim, vec_json, model, source, "
                         "updated_at) VALUES (?,?,?,?,?,?)",
                         (r["id"], len(v), json.dumps([round(x, 6) for x in v]),
                          (ai_local.embed_status() or {}).get("model"),
                          r["source"] if "source" in r.keys() else "run", _now()))
        conn.commit()
    return {"ok": True, "vectors": len(todo), "skipped": len(rows) - len(todo), "dim": len(vecs[0]) if vecs else 0}


def vector_index(strict: bool = False) -> list[dict]:
    """strict=True 时剔掉演示路由：基准集不能靠自己另一种说法拿分。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT r.id, r.sample_text, r.tool, r.args_json, r.weight, r.source, v.vec_json "
            "FROM learned_routes r JOIN route_vectors v ON v.route_id = r.id").fetchall()
    out = []
    for r in rows:
        src = r["source"] if "source" in r.keys() else "run"
        if strict and src == "demo":
            continue
        out.append({"id": r["id"], "text": r["sample_text"], "tool": r["tool"],
                    "args": json.loads(r["args_json"] or "{}"), "weight": r["weight"],
                    "source": src, "vec": json.loads(r["vec_json"])})
    return out


NEG_W = 0.35            # 负样本最多扣掉多少：够重到能把误判压下去，又不至于一票否决
NEG_KIND_W = {"human": 1.0, "fail": 0.55}   # 人工踩是「理解错了」，动作失败可能只是环境问题
NEG_SEM_BUDGET = 40     # 语义负样本最多算多少条向量：一次 40 条约 0.2 s，再多就该走索引了
NEG_SEM_MIN = 0.86      # 语义阈值必须定得高：1.5B 当句向量用，无关短句也能到 0.7
NEG_CACHE: dict = {"key": None, "map": {}, "vec_key": None, "vecs": {}}
_QVEC: dict = {}        # 一句话的向量只算一次：negative_penalty 会按候选工具被调很多次


def negative_index() -> dict[str, list]:
    """每个工具「挨过 👎 的说法」。返回 {tool: [(text, bigrams, weight), ...]}。

    evolve_samples 里 ok=0 的两类来源要分开看：
    - `source='feedback'` 是用户亲手点的踩 → 「你理解错了」，权重 1.0；
    - 其余是动作执行失败 → 可能是路径写错、模型没加载，不一定是理解错，权重 0.55。
    以前两者混在一起，一条环境导致的失败，会把正确理解也压掉一半。
    """
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT text, tool, source, MAX(id) AS mid FROM evolve_samples WHERE ok=0 "
            "GROUP BY text_key, tool ORDER BY mid DESC LIMIT 400").fetchall()
        total = conn.execute("SELECT COUNT(*) AS n, MAX(id) AS mid FROM evolve_samples WHERE ok=0").fetchone()
    key = (total["n"], total["mid"])
    if NEG_CACHE["key"] == key:
        return NEG_CACHE["map"]
    m: dict[str, list] = {}
    for r in rows:
        kind = "human" if (r["source"] or "").startswith("feedback") else "fail"
        m.setdefault(r["tool"], []).append((r["text"], bigrams(r["text"]), NEG_KIND_W[kind]))
    NEG_CACHE.update(key=key, map=m, vec_key=None, vecs={})
    return m


def _neg_vectors(texts: list[str]) -> dict[str, list]:
    """人工踩的那些句子算一份向量（带预算、带缓存）。嵌不可用就返回空表，退回纯字面。"""
    if not texts:
        return {}
    key = tuple(texts)
    if NEG_CACHE.get("vec_key") == key:
        return NEG_CACHE["vecs"]
    from app import ai_local
    if not ai_local.embed_available():
        NEG_CACHE.update(vec_key=key, vecs={})
        return {}
    try:
        vecs = ai_local.embed(list(texts))
    except Exception:
        NEG_CACHE.update(vec_key=key, vecs={})
        return {}
    out = {t: v for t, v in zip(texts, vecs) if v}
    NEG_CACHE.update(vec_key=key, vecs=out)
    return out


def _query_vector(message: str) -> list | None:
    if message in _QVEC:
        return _QVEC[message]
    from app import ai_local
    vec = None
    try:
        got = ai_local.embed([message])
        vec = got[0] if got else None
    except Exception:
        vec = None
    if len(_QVEC) > 64:
        _QVEC.clear()
    _QVEC[message] = vec
    return vec


def negative_penalty(message: str, tool: str, negs: dict | None = None) -> tuple[float, str | None]:
    """这句话有多像「以前被这个工具答错的那句话」。返回 (扣分, 最像的那句)。

    字面永远算（便宜）。人工踩的再叠一层语义：用户说「这答的是另一件事」时，
    换一种说法往往字面完全不像，但意思就是同一件被答错的事。
    """
    if not message or not tool:
        return 0.0, None
    negs = negative_index() if negs is None else negs
    rows = negs.get(tool) or []
    if not rows:
        return 0.0, None
    qb = bigrams(message)
    human = [t for t, _bg, w in rows if w >= 1.0][:NEG_SEM_BUDGET]
    sem = _neg_vectors(human)
    qvec = None
    if sem:
        qvec = _query_vector(message)
    best_s, best_t = 0.0, None
    for text, bg, w in rows:
        s = max(_cos(qb, bg), _dice(qb, bg))
        if qvec is not None and text in sem:
            cs = _dot(_unit(qvec), _unit(sem[text]))
            if cs >= NEG_SEM_MIN:
                s = max(s, cs * 0.85)    # 语义算出来的分再打折：它更容易「看着像」
        s *= w
        if s > best_s:
            best_s, best_t = s, text
    if best_s < 0.45:            # 不像就别扣，否则把整个工具都压死了
        return 0.0, None
    return round(NEG_W * best_s, 4), best_t


def hybrid_rank(message: str, vec: list[float] | None = None,
                index: list[dict] | None = None) -> list[dict]:
    """按混合分给所有路由排序。[{tool,args,score,gap,text,how,neg}]，gap = 与第二名的差。"""
    index = index if index is not None else vector_index()
    if not index:
        return []
    if vec is None:
        try:
            from app import ai_local
            vec = ai_local.embed([message])[0]
        except Exception:
            vec = None
    qb = bigrams(message)
    negs = negative_index()
    scored = []
    for r in index:
        lex = max(_cos(qb, bigrams(r["text"])), _dice(qb, bigrams(r["text"])))
        if vec is None:
            s = lex
        else:
            s = VEC_MIX * max(0.0, _dot(_unit(vec), _unit(r["vec"]))) + (1 - VEC_MIX) * lex
        s *= (1.0 + min(r["weight"], 5.0) * 0.01)
        s = min(s, 1.0)
        # 负样本降权：这句话以前被这个工具答错过，就别再给它满分底气
        pen, neg_text = negative_penalty(message, r["tool"], negs)
        s = max(0.0, s - pen) if pen else s
        scored.append((s, dict(r, neg=neg_text, pen=pen)))
    scored.sort(key=lambda x: -x[0])
    out = []
    for i, (s, r) in enumerate(scored[:5]):
        nxt = scored[i + 1][0] if i + 1 < len(scored) else 0.0
        out.append({"tool": r["tool"], "args": r["args"], "score": round(s, 4),
                    "gap": round(s - nxt, 4), "text": r["text"],
                    "how": "vector" if vec is not None else "fuzzy",
                    "penalty": r["pen"], "neg": r["neg"]})
    if out and any(o.get("penalty") for o in out):
        out[0]["how"] = "vector-neg" if vec is not None else "fuzzy-neg"
    return out


def hybrid_match(message: str, vec: list[float] | None = None,
                 index: list[dict] | None = None) -> dict | None:
    """最近邻那一条（保持 R29 的接口形状）。"""
    rank = hybrid_rank(message, vec, index)
    return rank[0] if rank else None


def plan_hybrid(message: str) -> dict:
    """规则 + 混合匹配。阈值比纯字面更高：向量那半会系统性地把分数抬起来。"""
    rules = plan_rules(message)
    hit = hybrid_match(message)
    if hit:
        strong = hit["score"] >= VEC_STRONG
        carries_slot = bool(hit["args"]) and (not rules or not (rules[0].get("args") or {}))
        rich = carries_slot and hit["score"] >= VEC_MIN + 0.10
        if not rules or strong or rich:
            return {"calls": [{"tool": hit["tool"], "args": hit["args"]}],
                    "source": "hybrid:" + hit["how"], "score": hit["score"],
                    "overrode": bool(rules) and not strong}
    return {"calls": rules, "source": "rules", "score": None}


# ---------------- 阈值标定（R30） ----------------

def calib() -> dict:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM evolve_calib").fetchall()
    return {r["tool"]: {"floor": r["floor"], "margin": r["margin"],
                        "n_pos": r["n_pos"], "n_neg": r["n_neg"],
                        "updated_at": r["updated_at"]} for r in rows}


def calibrate() -> dict:
    """在 dev 集上学「这个工具要到多少分才算数、要比第二名高多少」。

    只用 dev 用例，test 用例完全不碰——所以 test 上的数字才是真数字。
    规则很简单、可解释：floor 取「同工具最近邻最低分」与「错答案最高分」的中点，
    样本太少（<2 条正例）就退回全局兜底；margin 取「正确用例里最小的领先幅度」× 0.6。
    """
    if not embed_ready():
        return {"ok": False, "error": "no_embedding"}
    dev = [c for c in EVAL_SET if c.get("split") == "dev"]
    build_vectors()
    index = vector_index()
    if not index:
        return {"ok": False, "error": "no_vectors"}
    from app import ai_local
    try:
        qvecs = ai_local.embed([c["text"] for c in dev])
    except Exception as e:
        return {"ok": False, "error": f"embed_failed:{type(e).__name__}"}
    pos: dict[str, list[float]] = {}
    gaps_ok: list[float] = []
    negs: list[float] = []
    for i, c in enumerate(dev):
        rank = hybrid_rank(c["text"], qvecs[i] if i < len(qvecs) else None, index)
        if not rank:
            continue
        top = rank[0]
        if top["tool"] == c["tool"]:
            pos.setdefault(top["tool"], []).append(top["score"])
            gaps_ok.append(top["gap"])
        else:
            negs.append(top["score"])

    all_pos = [s for v in pos.values() for s in v]
    if not all_pos:
        return {"ok": False, "error": "no_positive_dev_cases"}
    margin = max(0.01, round(0.6 * min(gaps_ok), 3)) if gaps_ok else 0.02
    floor_all = (min(all_pos) + (max(negs) if negs else min(all_pos) - 0.1)) / 2
    floor_all = round(min(0.95, max(0.35, floor_all)), 3)

    recs = [{"tool": "*", "floor": floor_all, "margin": margin,
             "n_pos": len(all_pos), "n_neg": len(negs)}]
    for tool, scores in pos.items():
        if len(scores) < 2:
            continue                       # 样本太少就别给这个工具单独定规矩
        f = (min(scores) + (max(negs) if negs else min(scores) - 0.05)) / 2
        recs.append({"tool": tool, "floor": round(min(0.95, max(0.35, f)), 3),
                     "margin": margin, "n_pos": len(scores), "n_neg": len(negs)})

    with get_conn() as conn:
        conn.execute("DELETE FROM evolve_calib")
        for r in recs:
            conn.execute("INSERT INTO evolve_calib(tool, floor, margin, n_pos, n_neg, updated_at) "
                         "VALUES (?,?,?,?,?,?)",
                         (r["tool"], r["floor"], r["margin"], r["n_pos"], r["n_neg"], _now()))
        conn.commit()
    return {"ok": True, "global": recs[0], "tools": {r["tool"]: r["floor"] for r in recs[1:]},
            "dev_cases": len(dev), "positives": len(all_pos), "negatives": len(negs)}


def negative_stats() -> dict:
    """负样本在路由里的实际规模：多少条、覆盖几个技能、上限扣多少分。"""
    with get_conn() as conn:
        row = conn.execute("SELECT COUNT(*) AS n FROM evolve_samples WHERE ok=0").fetchone()
        tools = conn.execute("SELECT COUNT(DISTINCT tool) AS n FROM evolve_samples WHERE ok=0").fetchone()
    return {"negatives": row["n"], "neg_tools": tools["n"], "neg_max": NEG_W}


def plan_calibrated(message: str, vec: list[float] | None = None,
                    index: list[dict] | None = None, table: dict | None = None) -> dict:
    """用标定出来的 floor/margin 决定「信不信最近邻」。

    与 plan_hybrid 的差别：不再比一个统一分数，而是比「够不够高」+「领先第二名够不够多」。
    分数虚高的工具（每个工具量纲不一样）因此各按各的尺子。
    """
    rules = plan_rules(message)
    rank = hybrid_rank(message, vec, index)
    if not rank:
        return {"calls": rules, "source": "rules", "score": None}
    table = table if table is not None else calib()
    top = rank[0]
    g = table.get("*") or {"floor": VEC_MIN, "margin": 0.02}
    t = table.get(top["tool"]) or g
    floor = max(g["floor"], t["floor"]) if top["tool"] != "*" else g["floor"]
    margin = max(g["margin"], t.get("margin", g["margin"]))
    ok = top["score"] >= floor and top["gap"] >= margin
    if rules:
        # 规则已有结论：还得再高一点才许改写，避免"差一点就够了"的抖动
        ok = ok and top["score"] >= max(floor, 0.60)
    if ok:
        return {"calls": [{"tool": top["tool"], "args": top["args"]}],
                "source": "calibrated", "score": top["score"], "gap": top["gap"],
                "floor": floor, "overrode": bool(rules)}
    return {"calls": rules, "source": "rules", "score": None,
            "rejected": {"tool": top["tool"], "score": top["score"], "gap": top["gap"],
                        "floor": floor, "margin": margin}}


# ---------------- 规划器的两条路 ----------------

def plan_rules(message: str) -> list[dict]:
    from app import ai_copilot
    return ai_copilot.plan(message)


def plan_evolved(message: str) -> dict:
    """先问学到的路由，问不到（或不敢确定）再退回规则。

    优先级有意偏保守：规则说得出技能时，只有**精确命中**或**模糊 ≥ STRONG_MIN** 才允许改写，
    否则学过的一两句口音就能把"读文件"抢成"查算力"。规则无解时模糊阈值才降到 FUZZY_MIN。
    """
    rules = plan_rules(message)
    hit = match(message)
    if hit:
        strong = hit["how"] == "exact" or hit["score"] >= STRONG_MIN
        # 第三条通道：规则只靠一个泛词命中、且把参数丢了；学到的路由更像还带着槽位
        # （典型："惠州在星球上哪个点 22.54 114.06" 被"星球"抢成 world.list，坐标丢了）
        carries_slot = bool(hit["args"]) and (not rules or not (rules[0].get("args") or {}))
        weak_but_richer = carries_slot and hit["score"] >= FUZZY_MIN + 0.20
        if not rules or strong or weak_but_richer:
            same = rules and rules[0]["tool"] == hit["tool"] and _args_compatible(rules[0].get("args") or {}, hit["args"])
            return {"calls": [{"tool": hit["tool"], "args": hit["args"]}],
                    "source": "learned:" + hit["how"], "score": hit["score"],
                    "agreed": bool(same), "overrode": bool(rules) and not strong}
    return {"calls": rules, "source": "rules", "score": None}


def _args_compatible(a: dict, b: dict) -> bool:
    """规则给出的必填参数被学到的路由丢掉了就不算同意（例如路径）。"""
    return all(k in b for k in a.keys())


def seed_demo() -> dict:
    """把基准集的 variants 当成"用户说过的另一种说法"灌进样本，仅用于演示。

    标记 source='demo'，统计时能区分真样本与演示样本——演示数据只证明管线通，
    不代表这台机器上真的有人这么说过。
    """
    n = 0
    for case in EVAL_SET:
        for t in case["variants"]:
            capture(t, case["tool"], case.get("args"), ok=True, source="demo")
            n += 1
    return {"seeded": n}



# ---------------- 短语库（随工作台出厂的"见过的话"） ----------------
# 每条都是人工写的口语说法，刻意不抄基准用例的措辞：它代表"出厂就会认的说法"，
# 不是"把考卷抄进教材"。source='seed'，与 run/demo 分开统计。
ROUTE_BANK = [
    ("把工作台的资产盘一遍", "workspace.overview", None),
    ("我手上现在有多少文件多少世界", "workspace.overview", None),
    ("帮我找出提到合同的那一份", "files.search", {"query": "合同"}),
    ("搜一下发票这个词", "files.search", {"query": "发票"}),
    ("世界库里有几颗星", "world.list", None),
    ("我还能去哪些地方", "world.list", None),
    ("把 116.4 39.9 定位出来", "world.locate", {"lat": 39.9, "lon": 116.4}),
    ("这个坐标落在哪", "world.locate", None),
    ("算力账本翻出来看看", "compute.stats", None),
    ("我挣了多少积分", "compute.stats", None),
    ("把这格高程外包给链上的人", "compute.publish", {"tx": 0, "ty": 0}),
    ("发个瓦片任务 100 200", "compute.publish", {"tx": 100, "ty": 200}),
    ("任务板上还挂着什么", "compute.board", None),
    ("哪桩活还没人接", "compute.board", None),
    ("现在什么钟点", "time.now", None),
    ("今天周几", "time.now", None),
    ("把 docs/README.md 打开念给我", "file.read", {"path": "docs/README.md"}),
    ("读一下那个说明文档", "file.read", None),
    ("把我刚说的记进笔记", "file.write", None),
    ("写进 notes.md", "file.write", {"path": "notes.md"}),
    ("让机械臂去夹那个积木", "arm.pick", None),
    ("把零件抓起来", "arm.pick", None),
    ("楼里都有哪些屋子", "room.list", None),
    ("房间是怎么分的", "room.list", None),
    ("领我去会议室", "room.route", None),
    ("从这儿走到 302 怎么走", "room.route", None),
]


def seed_bank() -> dict:
    """把出厂短语灌进样本库（幂等：同一句话同一技能只留一条）。"""
    with get_conn() as conn:
        have = {(r["text_key"], r["tool"]) for r in
                conn.execute("SELECT text_key, tool FROM evolve_samples WHERE source='seed'").fetchall()}
    n = 0
    for text, tool, args in ROUTE_BANK:
        if (normalize(text), tool) in have:
            continue
        capture(text, tool, args, ok=True, source="seed")
        n += 1
    return {"seeded": n, "skipped": len(ROUTE_BANK) - n, "bank": len(ROUTE_BANK)}


# ---------------- 固定基准 ----------------

# 期望值只写"该调哪个技能"和必须对上的关键参数，不锁死回答文案。
# variants 是训练用的另一种说法；case 的 text 本身不进训练集，避免背题。
EVAL_SET = [
    {"id": "overview", "split": "dev", "text": "家底现在是什么情况", "tool": "workspace.overview",
     "variants": ["工作台有什么", "看一下总览统计", "这里一共有多少东西"]},
    {"id": "worlds", "split": "test", "text": "我能进哪几个星球", "tool": "world.list",
     "variants": ["有哪些世界", "列出星体", "图书馆里有几个星球"]},
    {"id": "search", "split": "dev", "text": "报价那块怎么写的", "tool": "files.search",
     "variants": ["帮我找 报价", "检索 报价", "搜一下报价相关的内容"], "args": {"query": "报价"}},
    {"id": "compute", "split": "test", "text": "最近谁在帮我算高程", "tool": "compute.stats",
     "variants": ["算力积分还剩多少", "志愿节点通过率怎么样", "看一下算力账本"]},
    {"id": "board", "split": "dev", "text": "还有哪些活儿没人领", "tool": "compute.board",
     "variants": ["任务板待领的有哪些", "看待领任务"]},
    {"id": "locate", "split": "dev", "text": "惠州在星球上哪个点 22.5431 114.0579", "tool": "world.locate",
     "variants": ["定位 22.5431 114.0579", "经纬 22.54 114.06 换算坐标"],
     "args": {"lat": 22.5431, "lon": 114.0579}},
    {"id": "time", "split": "test", "text": "现在几号了", "tool": "time.now",
     "variants": ["现在时间", "今天日期是几点"]},
    {"id": "roomlist", "split": "dev", "text": "这栋楼有几层几间房", "tool": "room.list",
     "variants": ["室内场景有哪些房间", "楼里户型", "房间列表"]},
    {"id": "route", "split": "test", "text": "带我走到 3 层那个房间", "tool": "room.route",
     "variants": ["导航到房间3 2层", "怎么走到主厅", "领我去房间 2"]},
    {"id": "arm", "split": "dev", "text": "把桌上那块东西挪到右边 0.35 0 0.02 0.15 0.25 0.02", "tool": "arm.pick",
     "variants": ["抓 0.35 0 0.02 到 0.15 0.25 0.02", "搬过去 0.35 0 0.02 0.15 0.25 0.02"]},
    {"id": "fileread", "split": "test", "text": "读文件 D:\\wasily-work\\ai-workbench\\README.md", "tool": "file.read",
     "variants": ["打开文件 D:\\wasily-work\\ai-workbench\\README.md", "文件内容 D:\\wasily-work\\ai-workbench\\README.md"],
     "args": {"path": "D:\\wasily-work\\ai-workbench\\README.md"}},
    {"id": "publish", "split": "test", "text": "把那块高程瓦片派出去 0 0", "tool": "compute.publish",
     "variants": ["发布一块高程瓦片 0 0", "外包瓦片任务 0 0"]},
    {"id": "who_calc", "split": "test", "text": "谁在算我那块地", "tool": "compute.stats",
     "variants": ["算力积分怎么样", "谁在帮我算", "志愿节点通过率怎么样"]},
    {"id": "clock", "split": "dev", "text": "几点了", "tool": "time.now",
     "variants": ["现在时间", "今天日期是几点"]},
    {"id": "floorsize", "split": "test", "text": "这栋楼多大", "tool": "room.list",
     "variants": ["室内场景有哪些房间", "楼里户型", "房间列表"]},
    {"id": "second_floor", "split": "dev", "text": "我想去二楼那间", "tool": "room.route",
     "variants": ["导航到房间2 2层", "怎么走到主厅", "领我去房间 2"]},
    {"id": "gen_height", "split": "dev", "text": "生成一块高程任务", "tool": "compute.publish",
     "variants": ["发布一块高程瓦片 0 0", "外包瓦片任务 0 0"]},
    {"id": "else_planet", "split": "dev", "text": "除了这个星球还有别的吗", "tool": "world.list",
     "variants": ["有哪些世界", "列出星体", "图书馆里有几个星球"]},
    {"id": "restroom", "split": "test", "text": "这层楼怎么走到厕所", "tool": "room.route",
     "variants": ["带我走到房间3 1层", "怎么走到主厅", "领我去房间 1"]},
    {"id": "pool", "split": "test", "text": "积分池里还剩多少", "tool": "compute.stats",
     "variants": ["算力积分还剩多少", "算力账本", "志愿节点通过率怎么样"]},
]



def _arg_ok(expect: dict | None, got: dict | None) -> bool:
    if not expect:
        return True
    got = got or {}
    for k, v in expect.items():
        if k not in got:
            return False
        g = got[k]
        if isinstance(v, str):
            if str(g).replace("/", "\\").lower() != v.replace("/", "\\").lower():
                return False
        elif isinstance(v, (int, float)):
            try:
                if abs(float(g) - float(v)) > 1e-6:
                    return False
            except (TypeError, ValueError):
                return False
    return True


def _score_one(planner, case: dict) -> dict:
    t0 = time.time()
    try:
        out = planner(case["text"])
    except Exception as e:
        return {"id": case["id"], "text": case["text"], "expect": case["tool"],
                "got": [], "hit": False, "why": f"{type(e).__name__}: {e}", "ms": 0}
    calls = out["calls"] if isinstance(out, dict) else out
    got = [c.get("tool") for c in (calls or [])]
    hit = case["tool"] in got
    if hit and case.get("args"):
        args = next((c.get("args") for c in calls if c.get("tool") == case["tool"]), {})
        hit = _arg_ok(case["args"], args)
    return {"id": case["id"], "text": case["text"], "expect": case["tool"], "got": got,
            "hit": bool(hit), "why": "" if hit else ("没规划出技能" if not got else "参数不对"),
            "ms": int((time.time() - t0) * 1000)}


def evaluate(limit_cases: int | None = None, use_calibration: bool = True) -> dict:
    """同一批 case 跑四个规划器：规则 / 字面 / 向量混合 / 标定后混合。

    数据集分成 dev（可用来标定阈值）与 test（只用来报数），两边的命中率分开列——
    混在一起报就是在自欺。向量一路在模型不可用时 `vec_available=false`，如实标"未测"。
    """
    cases = EVAL_SET[:limit_cases] if limit_cases else EVAL_SET
    base = [_score_one(plan_rules, c) for c in cases]
    evolved = [_score_one(lambda m: plan_evolved(m)["calls"], c) for c in cases]
    b = sum(1 for x in base if x["hit"])
    e = sum(1 for x in evolved if x["hit"])

    vec_ok = embed_ready()
    vec_hits, vec_rows = None, []
    cal_hits, clean_hits, cal_info = None, None, {}
    cases_note = "no_embedding_runtime"
    if vec_ok:
        try:
            build_vectors()
            index = vector_index()
            from app import ai_local
            qvecs = ai_local.embed([c["text"] for c in cases]) if index else []
            if use_calibration:
                cal_info = calibrate()
            table = calib() if use_calibration else {}
            # 严格索引：剔掉演示路由，只留真样本与出厂短语——这才是"没见过考题"的成绩
            sindex = vector_index(strict=True)
            vec_hits, cal_hits, clean_hits = 0, (0 if use_calibration else None), (0 if sindex else None)
            for i, c in enumerate(cases):
                v = qvecs[i] if i < len(qvecs) else None
                hy = plan_hybrid_with(c["text"], v, index) if v is not None else plan_hybrid(c["text"])
                cl = (plan_calibrated(c["text"], v, index, table) if use_calibration else None)
                cn = (plan_hybrid_with(c["text"], v, sindex) if (v is not None and sindex) else None)
                row = {"hy": hy, "cl": cl, "cn": cn, "hit_hy": _hit_of(c, hy),
                       "hit_cl": (_hit_of(c, cl) if cl else None),
                       "hit_cn": (_hit_of(c, cn) if cn else None)}
                vec_rows.append(row)
                vec_hits += 1 if row["hit_hy"] else 0
                if cal_hits is not None:
                    cal_hits += 1 if row["hit_cl"] else 0
                if clean_hits is not None:
                    clean_hits += 1 if row["hit_cn"] else 0
            cases_note = ""
        except Exception as exc:            # 模型挂了：明确标未测
            vec_ok, vec_hits, vec_rows, cal_hits, clean_hits = False, None, [], None, None
            cases_note = f"{type(exc).__name__}: {exc}"

    rows = []
    for i, c in enumerate(cases):
        vrow = vec_rows[i] if vec_rows else {}
        rows.append({"id": c["id"], "split": c.get("split", "dev"), "text": c["text"],
                     "expect": c["tool"],
                     "base_got": base[i]["got"], "base_hit": base[i]["hit"],
                     "evo_got": evolved[i]["got"], "evo_hit": evolved[i]["hit"],
                     "vec_got": (vrow.get("hy") or {}).get("calls") and
                                [x["tool"] for x in vrow["hy"]["calls"]] or None,
                     "vec_hit": vrow.get("hit_hy"),
                     "cal_got": (vrow.get("cl") or {}).get("calls") and
                                [x["tool"] for x in vrow["cl"]["calls"]] or None,
                     "cal_hit": vrow.get("hit_cl"),
                     "cal_rejected": (vrow.get("cl") or {}).get("rejected"),
                     "clean_hit": vrow.get("hit_cn"),
                     "clean_got": (vrow.get("cn") or {}).get("calls") and
                                  [x["tool"] for x in vrow["cn"]["calls"]] or None,
                     "why": evolved[i]["why"]})

    def split_sum(key: str) -> dict:
        out = {}
        for sp in ("dev", "test"):
            sub = [r[key] for r in rows if r["split"] == sp and r[key] is not None]
            out[sp] = {"hits": sum(1 for x in sub if x), "total": len(sub)}
        return out

    nd = sum(1 for c in cases if c.get("split") == "dev")
    src = plan_evolved(cases[0]["text"])["source"] if cases else ""
    res = {"total": len(cases), "dev_total": nd, "test_total": len(cases) - nd,
           "base_hits": b, "evo_hits": e, "vec_hits": vec_hits, "cal_hits": cal_hits,
           "clean_hits": clean_hits,
           "vec_available": bool(vec_ok), "vec_note": cases_note,
           "calibration": ({k: cal_info[k] for k in ("ok", "global", "tools", "positives", "negatives")
                            if k in cal_info} if use_calibration else None),
           "base_rate": round(b / len(cases), 3) if cases else 0,
           "evo_rate": round(e / len(cases), 3) if cases else 0,
           "vec_rate": round(vec_hits / len(cases), 3) if (vec_ok and cases and vec_hits is not None) else None,
           "cal_rate": round(cal_hits / len(cases), 3) if (cal_hits is not None and cases) else None,
           "clean_rate": round(clean_hits / len(cases), 3) if (clean_hits is not None and cases) else None,
           "delta": e - b, "vec_delta": (vec_hits - b) if vec_hits is not None else None,
           "cal_delta": (cal_hits - b) if cal_hits is not None else None,
           "splits": {"base": split_sum("base_hit"), "evo": split_sum("evo_hit"),
                      "vec": split_sum("vec_hit"), "cal": split_sum("cal_hit"),
                      "clean": split_sum("clean_hit")},
           "rows": rows, "at": _now(), "planner_sample_source": src}
    digest = hashlib.sha256(json.dumps(
        [[r["id"], r["base_hit"], r["evo_hit"], r["vec_hit"], r["cal_hit"], r["clean_hit"]] for r in rows],
        sort_keys=True).encode()).hexdigest()[:16]
    res["digest"] = digest
    with get_conn() as conn:
        conn.execute("INSERT INTO evolve_runs(baseline_json, evolved_json, vector_json, dataset_digest, created_at) "
                     "VALUES (?,?,?,?,?)",
                     (json.dumps({"hits": b}, ensure_ascii=False),
                      json.dumps({"hits": e}, ensure_ascii=False),
                      json.dumps({"hits": vec_hits, "cal_hits": cal_hits, "clean_hits": clean_hits,
                                  "available": bool(vec_ok)}, ensure_ascii=False),
                      digest, _now()))
        conn.commit()
    return res


def _hit_of(case: dict, out: dict | None) -> bool:
    if not out:
        return False
    calls = out.get("calls") or []
    got = [c.get("tool") for c in calls]
    if case["tool"] not in got:
        return False
    if case.get("args"):
        return _arg_ok(case["args"], next((c.get("args") for c in calls if c.get("tool") == case["tool"]), {}))
    return True


def plan_hybrid_with(message: str, vec: list[float], index: list[dict]) -> dict:
    """已经算好查询向量时走这条，省一次模型调用。"""
    rules = plan_rules(message)
    hit = hybrid_match(message, vec=vec, index=index)
    if hit:
        strong = hit["score"] >= VEC_STRONG
        carries_slot = bool(hit["args"]) and (not rules or not (rules[0].get("args") or {}))
        rich = carries_slot and hit["score"] >= VEC_MIN + 0.10
        if not rules or strong or rich:
            return {"calls": [{"tool": hit["tool"], "args": hit["args"]}],
                    "source": "hybrid:" + hit["how"], "score": hit["score"],
                    "overrode": bool(rules) and not strong}
    return {"calls": rules, "source": "rules", "score": None}


def runs(limit: int = 20) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM evolve_runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [{"id": r["id"], "base": json.loads(r["baseline_json"] or "{}"),
             "evo": json.loads(r["evolved_json"] or "{}"),
             "vec": json.loads((r["vector_json"] if "vector_json" in r.keys() else "{}") or "{}"),
             "digest": r["dataset_digest"], "at": r["created_at"]} for r in rows]




# ---------------- 参数型技能的槽位化扩写（R32） ----------------
# 纯文本扩写会把句子里的坐标/路径弄丢，于是 arm.pick、world.locate 这类缺口永远补不上。
# 做法：先把"数字/路径"抠成一个占位符，让模型只改"说法"部分，再把槽位填回去，
# 顺带把参数一起存进路由——这样扩出来的路由不仅能命中，还能直接执行。

_PH = "@"
_NUM = r"-?\d+(?:\.\d+)?"


def _slot_arm(text: str) -> dict | None:
    """六个数字 = 起点 xyz + 终点 xyz。"""
    nums = re.findall(_NUM, text)
    if len(nums) < 6:
        return None
    run = re.search(rf"({_NUM}(?:[\s,，]+{_NUM}){{5}})", text)
    if not run:
        return None
    vals = [float(x) for x in re.findall(_NUM, run.group(1))][:6]
    return {"span": run.group(1),
            "args": {"start": vals[:3], "goal": vals[3:]}}


def _slot_locate(text: str) -> dict | None:
    """一对数字，前一个像纬度（|x|≤90）、后一个像经度（|y|≤180）。"""
    for m in re.finditer(rf"({_NUM})[\s,，]+({_NUM})", text or ""):
        a, b = float(m.group(1)), float(m.group(2))
        if abs(a) <= 90 and abs(b) <= 180:
            return {"span": m.group(0), "args": {"lat": a, "lon": b}}
    return None


def _slot_publish(text: str) -> dict | None:
    nums = re.findall(_NUM, text)
    if len(nums) < 2:
        return None
    run = re.search(rf"({_NUM})[\s,，]+({_NUM})", text)
    if not run:
        return None
    return {"span": run.group(0), "args": {"cx": float(run.group(1)), "cz": float(run.group(2))}}


_BARE_FILE = r"[\w\-]+\.[A-Za-z0-9]{1,6}"


def _slot_path(text: str) -> dict | None:
    # R36：`notes.md` 这种裸文件名也算参数——用户不会每次都打字盘符路径
    m = re.search(r"([A-Za-z]:\\[^\s，。]+|[\w.\-]+(?:[\\/][\w.\-]+)+\.[A-Za-z0-9]{1,6}|" + _BARE_FILE + r"\b)", text)
    if not m:
        return None
    return {"span": m.group(1), "args": {"path": m.group(1)}}


_SLOT_SPECS = {
    "arm.pick": _slot_arm,
    "world.locate": _slot_locate,
    "compute.publish": _slot_publish,
    "file.read": _slot_path,
    "file.write": _slot_path,
}


def slotify(text: str, tool: str) -> dict | None:
    """把一句话拆成"说法模板 + 槽位"。拆不动就返回 None（不是参数型技能，或句子里没参数）。"""
    fn = _SLOT_SPECS.get(tool)
    if not fn:
        return None
    got = fn(text or "")
    if not got:
        return None
    span = got["span"]
    idx = text.find(span)
    if idx < 0:
        return None
    tpl = (text[:idx] + _PH + text[idx + len(span):]).strip()
    return {"template": tpl, "span": span, "args": got["args"]}


_REPAIR_BAD = ("第", "这", "那", "说明", "注意", "抱歉", "无法", "输出", "占位符", "规则")


def _repair_slot(line: str, info: dict) -> str:
    """1.5B 常见两种手滑：把 @ 丢了、或者把原数字抄了。这里按模板位置补回来。
    补 @ 只对"像一句人话"的行做，模型的解释/复读行不给它机会变成路由。"""
    t = (line or "").strip()
    span = info.get("span") or ""
    if span and span in t:
        t = t.replace(span, _PH)
    if _PH in t:
        return t
    if not (4 <= len(t) <= 24) or any(c.isdigit() for c in t) or t.startswith(_REPAIR_BAD):
        return t
    if (info.get("template") or "").rstrip().endswith(_PH):
        return f"{t.rstrip()} {_PH}".strip()
    return t


def expand_slot(text: str, tool: str, n: int = 3) -> dict:
    """只扩"说法"，槽位用 @ 占位，出来后再填回去。"""
    from app import ai_local
    info = slotify(text, tool)
    if not info:
        return {"ok": False, "error": "no_slot", "texts": [], "calls": []}
    sys_p = ("你是语料扩写器。任务：把用户原句的<b>说法</b>换几种，但保持在同样的位置原样写上 @。\n"
             "示范：\n技能：world.locate 原句：惠州在星球上哪个点 @\n输出：\n查一下 @ 这个坐标在哪\n"
             "@ 换算成世界坐标\n@ 落在哪个星球\n\n"
             "规则：每行一条；每行必须且只能有一个 @；@ 的位置替代那句数字/路径；不编号、不解释、不回答问题。")
    prompt = f"技能：{tool} 原句：{info['template']}\n输出："
    # 1.5B 一次往往只肯写一行（甚至把 @ 丢掉），所以按不同温度多打几轮再合并——
    # 这是"宽度优先"的取舍：宁可多花 10 s 在一个离线的扩写任务上，也不要一条缺口补不出说法。
    raws, tpls, ms, passes = [], [], 0, 0
    for temp in (0.6, 0.8, 0.95):
        passes += 1
        try:
            raw, meta = ai_local.chat([{"role": "system", "content": sys_p},
                                       {"role": "user", "content": prompt}],
                                      max_tokens=80, temperature=temp)
        except Exception as e:
            if passes == 1:
                return {"ok": False, "error": f"{type(e).__name__}: {e}", "texts": [], "calls": []}
            break
        if not meta.get("ok"):
            if passes == 1:
                return {"ok": False, "error": meta.get("error") or "model_failed",
                        "texts": [], "calls": []}
            break
        ms += meta.get("elapsed_ms") or 0
        raws.append(raw)
        for t in _clean_lines(raw, info["template"], n):
            t = _repair_slot(t, info)
            if t.count(_PH) == 1 and t not in tpls:
                tpls.append(t)
        if len(tpls) >= n:
            break
    raw = "\n".join(raws)
    texts, calls = [], []
    for t in tpls[:n]:
        line = t.replace(_PH, info["span"])
        texts.append(line)
        calls.append({"text": line, "args": dict(info["args"])})
    return {"ok": bool(texts), "texts": texts, "calls": calls, "template": info["template"],
            "args": info["args"], "raw": raw, "slot": True, "passes": passes, "ms": ms}


# ---------------- 缺口清单（R31） ----------------
# 进化的瓶颈是"库里没有这种说法"，不是阈值。所以先把"没听懂的话"记下来，
# 再让本机模型对着这些缺口写同义说法——数据自己长，人只做一次复核。

def record_miss(text: str, guess_tool: str | None = None, score: float | None = None,
                source: str = "chat") -> int:
    """一句话没被任何规划器接住：进缺口清单。同一句话重复撞见只累计次数。

    R33 起顺手分级：库里没有同类说法就标成 ask（该问人归哪个技能），
    别硬猜一个技能再对着它扩写——那是以模型的想象力给错数据扩量。
    """
    t = (text or "").strip()
    if not t:
        return 0
    key = normalize(t)
    tr = triage_text(t, guess_tool)
    tool = guess_tool or tr.get("tool")
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO evolve_gaps(text, text_key, guess_tool, score, source, triage, "
            "candidates_json, question, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(text_key) DO UPDATE SET "
            "n=evolve_gaps.n+1, updated_at=excluded.updated_at, "
            "score=COALESCE(excluded.score, evolve_gaps.score), "
            "guess_tool=COALESCE(evolve_gaps.guess_tool, excluded.guess_tool), "
            "triage=excluded.triage, candidates_json=excluded.candidates_json, "
            "question=excluded.question",
            (t[:400], key, tool, score, source, tr["triage"],
             json.dumps(tr.get("candidates") or [], ensure_ascii=False), tr.get("question"),
             _now(), _now()))
        gid = cur.lastrowid
        if not gid:
            row = conn.execute("SELECT id FROM evolve_gaps WHERE text_key=?", (key,)).fetchone()
            gid = row["id"] if row else 0
        conn.commit()
    return gid


def gaps(limit: int = 100, status: str = "open") -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM evolve_gaps WHERE status=? ORDER BY n DESC, id DESC LIMIT ?",
                            (status, limit)).fetchall()
    keys = rows[0].keys() if rows else []
    return [{"id": r["id"], "text": r["text"], "guess_tool": r["guess_tool"], "score": r["score"],
             "n": r["n"], "source": r["source"], "status": r["status"],
             "triage": (r["triage"] if "triage" in keys else "tool"),
             "candidates": json.loads((r["candidates_json"] if "candidates_json" in keys else None) or "[]"),
             "question": (r["question"] if "question" in keys else None),
             "expanded": json.loads(r["expanded_json"] or "[]"), "at": r["created_at"]} for r in rows]


def assign_gap(gid: int, tool: str, learn: bool = True) -> dict:
    """用户从候选里点了"就是它"：把缺口钉到这个技能上，并且**把这句话本身作为真样本入库**。

    R34 之前这里只记一个 guess_tool——人来过、判断过，可这句话对库依然没用，
    下次同一个说法还得再问一遍。现在钉住的同时回填：提取槽位参数 → capture(source=assign)
    → 重建路由，于是"下次一说这句话直接命中"。
    """
    if not tool:
        return {"ok": False, "error": "need_tool"}
    text = _gap_text(gid) or ""
    info = slotify(text, tool)
    args = info["args"] if info else None
    filled = False
    if learn and text:
        filled = bool(capture(text, tool, args, ok=True, source="assign"))
        if filled:
            rebuild_routes()
    tr = triage_text(text, tool)
    with get_conn() as conn:
        conn.execute("UPDATE evolve_gaps SET guess_tool=?, triage='tool', question=NULL, updated_at=? "
                     "WHERE id=?", (tool, _now(), gid))
        conn.commit()
    return {"ok": True, "id": gid, "tool": tool, "filled": filled, "args": args,
            "candidates": tr.get("candidates") or []}


def _gap_text(gid: int) -> str | None:
    with get_conn() as conn:
        row = conn.execute("SELECT text FROM evolve_gaps WHERE id=?", (gid,)).fetchone()
    return row["text"] if row else None


def dismiss_gap(gid: int) -> dict:
    with get_conn() as conn:
        conn.execute("UPDATE evolve_gaps SET status='dismissed', updated_at=? WHERE id=?", (_now(), gid))
        conn.commit()
    return {"ok": True, "id": gid}


# ---------------- 缺口分级 + 扩写自检（R33） ----------------
# 两个都是"闸门"，目的只有一个：别拿模型的想象力给错数据扩量。
# ① 分级：库里根本没有这句话的同类说法时，先问清是哪个技能，别硬猜一个再扩写；
# ② 自检：扩出来的说法必须"最像自己的技能"，像别人的就丢掉。

ASK_FLOOR = 0.25      # 最强候选都低于这个分：这句子库里真的没有同类说法，该问人
SELF_MARGIN = 0.10    # 别的技能领先这么多才算"更像别人"；差一点点的算平手，宁可留着

# 字面相似度有个死穴：`这栋楼有多少层` 会被 `我手上现在有多少文件多少世界` 抢走（"有多少"三个字）。
# 所以补一张"这些词只可能属于这个技能"的表，命中一次加 0.15、最多加 0.30。
# 这不是规则规划器——它只在分级和自检里当偏置，真正的规划仍然走规则/路由/向量。
TOOL_HINTS: dict[str, tuple[str, ...]] = {
    "room.list": ("楼", "层", "屋子", "房间", "几间"),
    "room.route": ("走", "带我去", "导航", "会议室", "怎么去", "路线"),
    "files.search": ("搜", "找", "在哪", "文件", "文档", "报价", "合同", "发票"),
    "file.read": ("读", "念", "打开", "看一下"),
    "file.write": ("写", "记进", "保存", "改一下"),
    "world.list": ("星球", "世界库", "宇宙", "哪些地方"),
    "world.locate": ("坐标", "经纬", "定位", "换算"),
    "compute.stats": ("算力", "积分", "账本", "挣"),
    "compute.publish": ("外包", "任务单", "发个", "瓦片", "派出去"),
    "compute.board": ("任务板", "没人接", "挂着", "待领"),
    "arm.pick": ("机械臂", "夹", "抓", "捏", "搬", "零件", "物块"),
    "time.now": ("几点", "时间", "周几", "日期", "钟点"),
    "workspace.overview": ("工作台", "概览", "总览", "资产", "多少文件"),
}


def _hint_bonus(text: str, tool: str) -> float:
    hits = sum(1 for h in TOOL_HINTS.get(tool, ()) if h in text)
    learned = sum(w for h, w in _learned_hints().get(tool, ()) if h in text)
    return min(0.30, 0.15 * hits + learned)


_LEARNED_HINTS: dict[str, list[tuple[str, float]]] = {}
_LEARNED_AT: float = -1.0


def _learned_hints() -> dict[str, list[tuple[str, float]]]:
    """学到的词表（带 5 s 缓存：分级一次要调十几遍，别每次都查库）。"""
    global _LEARNED_HINTS, _LEARNED_AT
    now = time.time()
    if now - _LEARNED_AT < 5.0:
        return _LEARNED_HINTS
    try:
        with get_conn() as conn:
            rows = conn.execute("SELECT tool, hint, weight FROM evolve_hints").fetchall()
        out: dict[str, list[tuple[str, float]]] = {}
        for r in rows:
            out.setdefault(r["tool"], []).append((r["hint"], r["weight"]))
        _LEARNED_HINTS = out
    except Exception:
        _LEARNED_HINTS = {}
    _LEARNED_AT = now
    return _LEARNED_HINTS


def _cjk(text: str) -> str:
    return "".join(ch for ch in text if "\u4e00" <= ch <= "\u9fff")


def learn_hints(min_n: int = 2, weight: float = 0.12) -> dict:
    """从路由库按工具统计"独有词"，把词表从 13 行手写变成能自己长的一层。

    只留两类：① 在该工具的路由里至少出现 min_n 次；② 别的工具一条都没有。
    第 ② 条是关键——`文件` 这种到处都有的词加进去只会把分数全抬高，等于没加。
    """
    rs = routes(2000)
    per_tool: dict[str, dict[str, int]] = {}
    for r in rs:
        s = _cjk(re.sub(r"[0-9.]+", " ", r["text"]))
        seen = set(bigrams(s)) | set(s)
        bucket = per_tool.setdefault(r["tool"], {})
        for g in seen:
            bucket[g] = bucket.get(g, 0) + 1
    rows = []
    for tool, bucket in per_tool.items():
        others: set[str] = set()
        for t2, b2 in per_tool.items():
            if t2 != tool:
                others |= set(b2)
        for g, n in bucket.items():
            if n >= min_n and len(g) >= 1 and g not in others:
                rows.append((tool, g, weight, n, "learn", _now()))
    with get_conn() as conn:
        conn.execute("DELETE FROM evolve_hints")
        conn.executemany(
            "INSERT OR REPLACE INTO evolve_hints(tool, hint, weight, n, source, updated_at) "
            "VALUES (?,?,?,?,?,?)", rows)
        conn.commit()
        by_tool = conn.execute("SELECT tool, COUNT(*) c FROM evolve_hints GROUP BY tool").fetchall()
    global _LEARNED_AT
    _LEARNED_AT = -1.0          # 必须打全局，否则只是建了个同名局部变量，缓存永远不失效
    _LEARNED_HINTS.clear()
    return {"ok": True, "hints": len(rows), "by_tool": {r["tool"]: r["c"] for r in by_tool}}


def hints(tool: str | None = None, limit: int = 200) -> list[dict]:
    with get_conn() as conn:
        if tool:
            rows = conn.execute("SELECT * FROM evolve_hints WHERE tool=? ORDER BY n DESC LIMIT ?",
                                (tool, limit)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM evolve_hints ORDER BY tool, n DESC LIMIT ?",
                                (limit,)).fetchall()
    return [{"tool": r["tool"], "hint": r["hint"], "weight": r["weight"], "n": r["n"],
             "source": r["source"]} for r in rows]


def triage_eval() -> dict:
    """分级在固定 20 例上的口径：几个直接给对、几个给错、几个老老实实问人。

    这三个数比"准确率"有用：`ask` 不是失败，它是"我不猜"的正确行为——
    真正的错只有"给了个错的技能"（那才会去扩写、去污染库）。
    """
    rows = []
    for case in EVAL_SET:
        t = triage_text(case["text"], case["tool"])
        got = t.get("tool")
        if t["triage"] == "ask":
            verdict = "ask"
        elif got == case["tool"]:
            verdict = "right"
        else:
            verdict = "wrong"
        rows.append({"id": case["id"], "split": case["split"], "text": case["text"],
                     "expect": case["tool"], "got": got, "verdict": verdict,
                     "top": (t.get("candidates") or [{}])[0].get("tool")})
    def tally(key):
        sub = [r for r in rows if key == "all" or r["split"] == key]
        return {v: sum(1 for r in sub if r["verdict"] == v) for v in ("right", "wrong", "ask")}
    return {"rows": rows, "overall": tally("all"),
            "splits": {"dev": tally("dev"), "test": tally("test")}}


def tool_label(tool: str) -> str:
    """技能的一句话说明，用来拼"你是想……还是……"的问句。"""
    try:
        from app import ai_copilot
        d = (ai_copilot.SKILLS.get(tool) or {}).get("desc") or ""
    except Exception:
        d = ""
    return d.split("（")[0].split("：")[0][:16] or tool


def _lex(a: str, b: str) -> float:
    """字面相似度：二元组余弦/骰子取大，再兜一层"汉字单字重合"。

    单字这层是必须的：中文短句经常整句没有一个共同二元组（`这栋楼有多少层` vs `楼里都有哪些屋子`），
    只数二元组会把明明同一个技能的话判成路人。数字不参与单字层，否则坐标会冒充语义。
    """
    # 先把数字整段剔掉：坐标里的 `0 0 0.2` 会让两句毫不相干的话因为"都是数字"显得像
    # （实测 `握紧那个零件 0.6 …` 会被 `发个瓦片任务 100 200` 拉到 0.456）。字才是语义。
    a = re.sub(r"[0-9.]+", " ", a)
    b = re.sub(r"[0-9.]+", " ", b)
    A, B = bigrams(a), bigrams(b)
    best = max(_cos(A, B), _dice(A, B))
    ca = {ch for ch in a if "\u4e00" <= ch <= "\u9fff"}
    cb = {ch for ch in b if "\u4e00" <= ch <= "\u9fff"}
    if ca and cb:
        best = max(best, 0.8 * len(ca & cb) / len(ca | cb))
    return best


def _tool_scores(text: str, pool: list[dict] | None = None) -> list[dict]:
    """这句话对每个技能的最高分 = 字面相似 + 该技能的词表偏置。

    纯字面/词表是刻意的：分级发生在"库里没有这句话"的时候，索引本身就是空的，
    再借向量只会把同一个空洞放大；而且两级闸门都要能在没有模型时复现。
    """
    pool = pool if pool is not None else routes(500)
    best: dict[str, float] = {}
    for r in pool:
        if normalize(r["text"]) == normalize(text):
            continue
        s = _lex(text, r["text"])
        if s > best.get(r["tool"], 0.0):
            best[r["tool"]] = s
    for tool in set(list(best) + list(TOOL_HINTS)):
        b = _hint_bonus(text, tool)
        if b:
            best[tool] = min(1.0, best.get(tool, 0.0) + b)
    out = [{"tool": t, "label": tool_label(t), "score": round(s, 4)} for t, s in best.items()]
    out.sort(key=lambda x: -x["score"])
    return out


def triage_text(text: str, guess_tool: str | None = None) -> dict:
    """该直接扩写（tool），还是先问用户归哪个技能（ask）。"""
    sc = _tool_scores(text)
    top = sc[0] if sc else None
    guess = next((x for x in sc if x["tool"] == guess_tool), None) if guess_tool else None
    cands = sc[:3]
    if guess and guess["score"] >= ASK_FLOOR:
        return {"triage": "tool", "tool": guess_tool, "candidates": cands,
                "question": None, "why": "候选技能有同类说法"}
    if top and top["score"] >= ASK_FLOOR:
        return {"triage": "tool", "tool": top["tool"], "candidates": cands,
                "question": None, "why": "最像的技能够得着"}
    q = None
    if len(cands) >= 2:
        q = f"「{text[:24]}」这句我不确定归哪个技能——你是想「{cands[0]['label']}」还是「{cands[1]['label']}」？"
    elif len(cands) == 1:
        q = f"「{text[:24]}」这句是要「{cands[0]['label']}」吗？"
    else:
        q = f"「{text[:24]}」这句我完全没见过同类说法，能说清你要哪个技能吗？"
    return {"triage": "ask", "tool": None, "candidates": cands, "question": q,
            "why": "库里没有同类说法"}


def selfcheck(texts: list[str], tool: str, pool: list[dict] | None = None) -> dict:
    """扩出来的说法先过一遍自检：是不是最像自己的技能。

    只看"更像谁"，不设绝对分——出厂短语本身分数就低（0.11–0.43），拿绝对阈会把
    真短语一起砍掉。判据三条：自己的分够一点（≥0.05）、不比别人低（差 >0.02 才算更像别人）、
    且不是空话。被丢掉的连分数一起返回，页面要能解释"为什么没进库"。
    """
    pool = pool if pool is not None else routes(500)
    kept, dropped = [], []
    for t in texts:
        sc = _tool_scores(t, pool)
        mine = next((x["score"] for x in sc if x["tool"] == tool), 0.0)
        other = max([x["score"] for x in sc if x["tool"] != tool], default=0.0)
        best = sc[0] if sc else None
        if mine < 0.05 and other < 0.05:
            dropped.append({"text": t, "score": mine, "best": best and best["tool"],
                            "why": "没有同类证据"})
        elif other - mine > SELF_MARGIN:
            dropped.append({"text": t, "score": mine, "best": best and best["tool"],
                            "why": f"更像 {best['tool']}" if best else "更像别的技能"})
        else:
            kept.append({"text": t, "score": round(mine, 4)})
    return {"kept": kept, "dropped": dropped,
            "ok": bool(kept), "tool": tool}


_EXPAND_SYS = ("你是语料扩写器。任务：给定一个技能和用户原句，写出同一批用户可能说的、意思相近的其他说法。\n"
               "示范：\n技能：files.search 原句：合同放哪了\n输出：\n帮我找一份合同\n合同文件在哪\n搜一下合同\n\n"
               "规则：每行一条；纯口语短句；不超过 14 个字；不编号、不解释、不回答问题、不加引号。")
# 提示词是量出来的：不给示范时 1.5B 会直接"回答"用户（"找到了，就在最下面。"），
# 给了示范才肯写同类问句；温度 0.6、上限 80 token 是"够三条又不至于跑题"的位置。


_ANSWER_HINTS = ("找到", "就在", "已经", "没有找到", "找不到", "抱歉", "无法")


def _clean_lines(raw: str, original: str, n: int) -> list[str]:
    """把模型输出洗成可入库的说法。

    清洗规则是打出来的：1.5B 有一半概率不去"写同类说法"，而是直接**回答**用户
    （"供应商的报价单在哪？找来找去都找不到。"）。所以除了去编号、去重、限长，
    还要挡掉"答案腔"——句中出现句号/感叹号、以"找到/就在/已经/抱歉"开头的一律丢。
    """
    out, seen = [], {normalize(original)}
    for line in (raw or "").splitlines():
        t = line.strip().strip("-*·•").strip()
        t = t.lstrip("0123456789.、)） ").strip().strip("“”\"'")
        t = t.rstrip("。！!；;，,").strip()
        t = t.rstrip("？?").strip()
        if not t or len(t) < 3 or len(t) > 16:
            continue
        if any(ch in t for ch in "。！；") or "，" in t:
            continue
        if any(t.startswith(h) for h in _ANSWER_HINTS):
            continue
        k = normalize(t)
        if k in seen:
            continue
        seen.add(k)
        out.append(t)
        if len(out) >= n:
            break
    return out


def expand(text: str, tool: str, n: int = 3) -> dict:
    """让本机模型给这句话写 n 条同类说法。模型不可用就如实返回 empty，不编。"""
    from app import ai_local
    prompt = f"技能：{tool} 原句：{text}\n输出："
    try:
        raw, info = ai_local.chat([{"role": "system", "content": _EXPAND_SYS},
                                   {"role": "user", "content": prompt}],
                                  max_tokens=80, temperature=0.6)
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}", "texts": []}
    if not info.get("ok"):
        return {"ok": False, "error": info.get("error") or "model_failed", "texts": []}
    texts = _clean_lines(raw, text, n)
    tries, ms = 1, info.get("elapsed_ms")
    while len(texts) < 2 and tries < 2:      # 一条都没洗出来就再要一次，最多两次
        more, info2 = ai_local.chat([{"role": "system", "content": _EXPAND_SYS},
                                     {"role": "user", "content": prompt}],
                                    max_tokens=80, temperature=0.8)
        tries += 1
        ms = (ms or 0) + (info2.get("elapsed_ms") or 0)
        before = len(texts)
        texts = _clean_lines(raw + "\n" + more, text, n)
        raw = raw + "\n" + more
        if len(texts) == before and tries >= 2:
            break
    return {"ok": bool(texts), "texts": texts, "raw": raw, "ms": ms, "tries": tries}


def expand_gap(gid: int, tool: str | None = None, n: int = 3, apply: bool = True) -> dict:
    """对一个缺口扩写并（可选）直接入库成路由。tool 不给就用当时想选的那个。"""
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM evolve_gaps WHERE id=?", (gid,)).fetchone()
    if not row:
        return {"ok": False, "error": "gap_not_found"}
    tool = tool or row["guess_tool"]
    if not tool:
        return {"ok": False, "error": "need_tool", "hint": "这条缺口没有候选技能，得先指定一个",
                "question": (row["question"] if "question" in row.keys() else None)}
    info = slotify(row["text"], tool)
    r = expand_slot(row["text"], tool, n)
    if not r.get("texts"):
        r = expand(row["text"], tool, n)          # 拆不出槽位（或模型不会写 @）就退回纯文本扩写
        if r.get("texts") and info:
            # 说法换了，但参数本来就是原句里的那一组，照样带上——否则这条路由执行不了。
            r["calls"] = [{"text": t, "args": dict(info["args"])} for t in r["texts"]]
            r["args"] = info["args"]
            r["degraded"] = True
    if not r.get("texts"):
        return {"ok": False, "error": r.get("error") or "no_texts", "gap": gid, "tool": tool}
    # 自检：只放行"最像自己技能"的说法。被丢掉的不入库，但要把理由带回去。
    chk = selfcheck(r["texts"], tool)
    by_text = {x["text"]: x for x in chk["kept"]}
    r["texts"] = [t for t in r["texts"] if t in by_text]
    if r.get("calls"):
        r["calls"] = [c for c in r["calls"] if c["text"] in by_text]
    if not r["texts"]:
        with get_conn() as conn:
            conn.execute("UPDATE evolve_gaps SET triage='ask', updated_at=? WHERE id=?", (_now(), gid))
            conn.commit()
        return {"ok": False, "error": "selfcheck_rejected", "gap": gid, "tool": tool,
                "dropped": chk["dropped"], "question": None}
    added = 0
    if apply:
        pairs = r.get("calls") or [{"text": t, "args": None} for t in r["texts"]]
        for p in pairs:
            added += 1 if capture(p["text"], tool, p.get("args"), ok=True, source="expand") else 0
        rebuild_routes()
        with get_conn() as conn:
            conn.execute("UPDATE evolve_gaps SET status='expanded', expanded_json=?, updated_at=? WHERE id=?",
                         (json.dumps(r["texts"], ensure_ascii=False), _now(), gid))
            conn.commit()
    return {"ok": True, "gap": gid, "tool": tool, "texts": r["texts"], "added": added,
            "slot": bool(r.get("slot")), "degraded": bool(r.get("degraded")),
            "args": r.get("args"), "ms": r.get("ms"), "applied": bool(apply),
            "kept": chk["kept"], "dropped": chk["dropped"]}


# ---------------- 数据集导出（给将来的 LoRA 用） ----------------

def dataset() -> list[dict]:
    """SFT 形状：一句话 → 应有的技能调用 JSON。只出成功样本，按 text_key 去重。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT text, text_key, tool, args_json FROM evolve_samples WHERE ok=1 "
            "GROUP BY text_key, tool ORDER BY MIN(id)").fetchall()
    out = []
    for r in rows:
        calls = [{"tool": r["tool"], "args": json.loads(r["args_json"] or "{}")}]
        out.append({"messages": [
            {"role": "system", "content": "你是工作台的规划器。把用户一句话变成技能调用 JSON。"},
            {"role": "user", "content": r["text"]},
            {"role": "assistant", "content": json.dumps({"calls": calls}, ensure_ascii=False)}]})
    return out


def dataset_digest(rows: list[dict] | None = None) -> str:
    rows = rows if rows is not None else dataset()
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def has_vectors() -> bool:
    try:
        with get_conn() as conn:
            return conn.execute("SELECT 1 FROM route_vectors LIMIT 1").fetchone() is not None
    except Exception:
        return False


def stats() -> dict:
    with get_conn() as conn:
        s = conn.execute(
            "SELECT COUNT(*) n, SUM(ok) ok, COUNT(DISTINCT text_key) uniq FROM evolve_samples").fetchone()
        r = conn.execute("SELECT COUNT(*) n FROM learned_routes").fetchone()
        v = conn.execute("SELECT COUNT(*) n, MAX(dim) dim, MAX(model) model FROM route_vectors").fetchone()
        last = conn.execute("SELECT baseline_json, evolved_json, vector_json, dataset_digest, created_at "
                            "FROM evolve_runs ORDER BY id DESC LIMIT 1").fetchone()
        try:
            g = conn.execute("SELECT COUNT(*) n FROM evolve_gaps WHERE status='open'").fetchone()["n"]
        except Exception:
            g = None
    return {"samples": s["n"] or 0, "samples_ok": s["ok"] or 0, "utterances": s["uniq"] or 0,
            "routes": r["n"] or 0, "vectors": v["n"] or 0, "vector_dim": v["dim"],
            "vector_model": v["model"],
            "embed_ready": embed_ready(),
            "dataset_rows": len(dataset()), "gaps_open": g,
            "negatives": (s["n"] or 0) - (s["ok"] or 0), "neg_tools": negative_stats()["neg_tools"],
            "neg_max": NEG_W,
            "last_run": ({"base": json.loads(last["baseline_json"] or "{}"),
                          "evo": json.loads(last["evolved_json"] or "{}"),
                          "vec": json.loads((last["vector_json"] or "{}")),
                          "digest": last["dataset_digest"], "at": last["created_at"]}
                         if last else None)}
