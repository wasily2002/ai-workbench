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
    """把成功样本收敛成路由。同一个 text_key 命中多个技能时按票数取胜者。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT text, text_key, tool, args_json, COUNT(*) AS n FROM evolve_samples "
            "WHERE ok=1 GROUP BY text_key, tool ORDER BY n DESC").fetchall()
        best: dict[str, dict] = {}
        for r in rows:
            k = r["text_key"]
            if k not in best:
                best[k] = {"text": r["text"], "tool": r["tool"], "args_json": r["args_json"], "hits": r["n"]}
        conn.execute("DELETE FROM learned_routes")
        for k, v in best.items():
            if v["hits"] < MIN_ROUTE_HITS:
                continue
            conn.execute(
                "INSERT INTO learned_routes(text_key, sample_text, tool, args_json, hits, weight, updated_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (k, v["text"][:400], v["tool"], v["args_json"], v["hits"], float(v["hits"]), _now()))
        conn.commit()
        n = conn.execute("SELECT COUNT(*) c FROM learned_routes").fetchone()["c"]
        tools = conn.execute("SELECT tool, COUNT(*) c FROM learned_routes GROUP BY tool ORDER BY c DESC").fetchall()
    return {"routes": n, "by_tool": {t["tool"]: t["c"] for t in tools}}


def routes(limit: int = 200) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM learned_routes ORDER BY weight DESC, id DESC LIMIT ?", (limit,)).fetchall()
    return [{"id": r["id"], "text": r["sample_text"], "tool": r["tool"],
             "args": json.loads(r["args_json"] or "{}"), "hits": r["hits"],
             "weight": round(r["weight"], 2), "updated_at": r["updated_at"]} for r in rows]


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


# ---------------- 固定基准 ----------------

# 期望值只写"该调哪个技能"和必须对上的关键参数，不锁死回答文案。
# variants 是训练用的另一种说法；case 的 text 本身不进训练集，避免背题。
EVAL_SET = [
    {"id": "overview", "text": "家底现在是什么情况", "tool": "workspace.overview",
     "variants": ["工作台有什么", "看一下总览统计", "这里一共有多少东西"]},
    {"id": "worlds", "text": "我能进哪几个星球", "tool": "world.list",
     "variants": ["有哪些世界", "列出星体", "图书馆里有几个星球"]},
    {"id": "search", "text": "报价那块怎么写的", "tool": "files.search",
     "variants": ["帮我找 报价", "检索 报价", "搜一下报价相关的内容"], "args": {"query": "报价"}},
    {"id": "compute", "text": "最近谁在帮我算高程", "tool": "compute.stats",
     "variants": ["算力积分还剩多少", "志愿节点通过率怎么样", "看一下算力账本"]},
    {"id": "board", "text": "还有哪些活儿没人领", "tool": "compute.board",
     "variants": ["任务板待领的有哪些", "看待领任务"]},
    {"id": "locate", "text": "惠州在星球上哪个点 22.5431 114.0579", "tool": "world.locate",
     "variants": ["定位 22.5431 114.0579", "经纬 22.54 114.06 换算坐标"],
     "args": {"lat": 22.5431, "lon": 114.0579}},
    {"id": "time", "text": "现在几号了", "tool": "time.now",
     "variants": ["现在时间", "今天日期是几点"]},
    {"id": "roomlist", "text": "这栋楼有几层几间房", "tool": "room.list",
     "variants": ["室内场景有哪些房间", "楼里户型", "房间列表"]},
    {"id": "route", "text": "带我走到 3 层那个房间", "tool": "room.route",
     "variants": ["导航到房间3 2层", "怎么走到主厅", "领我去房间 2"]},
    {"id": "arm", "text": "把桌上那块东西挪到右边 0.35 0 0.02 0.15 0.25 0.02", "tool": "arm.pick",
     "variants": ["抓 0.35 0 0.02 到 0.15 0.25 0.02", "搬过去 0.35 0 0.02 0.15 0.25 0.02"]},
    {"id": "fileread", "text": "读文件 D:\\wasily-work\\ai-workbench\\README.md", "tool": "file.read",
     "variants": ["打开文件 D:\\wasily-work\\ai-workbench\\README.md", "文件内容 D:\\wasily-work\\ai-workbench\\README.md"],
     "args": {"path": "D:\\wasily-work\\ai-workbench\\README.md"}},
    {"id": "publish", "text": "把那块高程瓦片派出去 0 0", "tool": "compute.publish",
     "variants": ["发布一块高程瓦片 0 0", "外包瓦片任务 0 0"]},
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


def evaluate(limit_cases: int | None = None) -> dict:
    """同一批 case 跑两个规划器，命中率并列展示；结论落 evolve_runs。"""
    cases = EVAL_SET[:limit_cases] if limit_cases else EVAL_SET
    base = [_score_one(plan_rules, c) for c in cases]
    evolved = [_score_one(lambda m: plan_evolved(m)["calls"], c) for c in cases]
    b = sum(1 for x in base if x["hit"])
    e = sum(1 for x in evolved if x["hit"])
    rows = []
    for i, c in enumerate(cases):
        rows.append({"id": c["id"], "text": c["text"], "expect": c["tool"],
                     "base_got": base[i]["got"], "base_hit": base[i]["hit"],
                     "evo_got": evolved[i]["got"], "evo_hit": evolved[i]["hit"],
                     "why": evolved[i]["why"]})
    src = plan_evolved(cases[0]["text"])["source"] if cases else ""
    res = {"total": len(cases), "base_hits": b, "evo_hits": e,
           "base_rate": round(b / len(cases), 3) if cases else 0,
           "evo_rate": round(e / len(cases), 3) if cases else 0,
           "delta": e - b, "rows": rows, "at": _now(), "planner_sample_source": src}
    digest = hashlib.sha256(json.dumps([[r["id"], r["base_hit"], r["evo_hit"]] for r in rows],
                                      sort_keys=True).encode()).hexdigest()[:16]
    res["digest"] = digest
    with get_conn() as conn:
        conn.execute("INSERT INTO evolve_runs(baseline_json, evolved_json, dataset_digest, created_at) "
                     "VALUES (?,?,?,?)",
                     (json.dumps({"hits": b}, ensure_ascii=False),
                      json.dumps({"hits": e}, ensure_ascii=False), digest, _now()))
        conn.commit()
    return res


def runs(limit: int = 20) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM evolve_runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [{"id": r["id"], "base": json.loads(r["baseline_json"] or "{}"),
             "evo": json.loads(r["evolved_json"] or "{}"), "digest": r["dataset_digest"],
             "at": r["created_at"]} for r in rows]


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


def stats() -> dict:
    with get_conn() as conn:
        s = conn.execute(
            "SELECT COUNT(*) n, SUM(ok) ok, COUNT(DISTINCT text_key) uniq FROM evolve_samples").fetchone()
        r = conn.execute("SELECT COUNT(*) n FROM learned_routes").fetchone()
        last = conn.execute("SELECT baseline_json, evolved_json, dataset_digest, created_at "
                            "FROM evolve_runs ORDER BY id DESC LIMIT 1").fetchone()
    return {"samples": s["n"] or 0, "samples_ok": s["ok"] or 0, "utterances": s["uniq"] or 0,
            "routes": r["n"] or 0, "dataset_rows": len(dataset()),
            "last_run": ({"base": json.loads(last["baseline_json"] or "{}"),
                          "evo": json.loads(last["evolved_json"] or "{}"),
                          "digest": last["dataset_digest"], "at": last["created_at"]}
                         if last else None)}
