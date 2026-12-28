"""R179 · AI 内核：多模型按需加载 + 最小上下文 + 生成式路由 + 自我迭代。

为什么要有这一层
----------------
R179 之前副驾只有一个模型、一个 SYSTEM、一句正则路由：
  · 规则只认固定说法，换个说法就落了空；进化路由是相似度匹配，样本外的说法同样落空；
  · 深度模式只是「把工具结果喂给小模型写一句总结」，不做判断、不做多步；
  · 上下文是粗暴的「history 取 4 条、各截 400 字」，谁在用、够不够、丢没丢，没人知道。

这一层把四件事做成可度量的：
  1. 角色化多模型：router(1.5B) / planner(3B) / writer(3B) / vision(moondream)，
     一个进程内只驻留一份权重（1.5B+3B 同时驻留会把这台机器顶爆），按角色换载并计时；
     「多模型复用」在这里的真实含义是：多个角色共用同一个推理进程，谁需要谁上，用完换出。
  2. 最小上下文：按「区段 + 优先级 + 预算」编译提示，超预算丢低优先级并报告丢了什么；
     技能卡只召回命中的前 K 个，不把全部 21 个塞进去。
  3. 生成式路由：规则先跑（零成本）；规则空才动模型，模型输出严格 JSON，
     置信度不够由 planner 复核，还不行就给候选让用户点，而不是硬猜。
  4. 自我迭代：金标集 → 评测 → 失败样本自动改写成 few-shot → 新版本重测 →
     分数涨了才启用，不涨就丢掉，历史版本可回滚。
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any

from app.db import get_conn

# ---------------------------------------------------------------- 角色表
# model_like 是 ai_local 的模糊名；解析不到就退回全局默认权重（不让角色把功能卡死）
ROLE_SPECS: dict[str, dict[str, Any]] = {
    "router":  {"model_like": "1.5b", "max_tokens": 72,  "temperature": 0.0, "ctx": 1200, "desc": "意图分类，快"},
    "planner": {"model_like": "3b",   "max_tokens": 140, "temperature": 0.1, "ctx": 1800, "desc": "复核 / 补参数"},
    "writer":  {"model_like": "3b",   "max_tokens": 320, "temperature": 0.35, "ctx": 2400, "desc": "写答案"},
    "vision":  {"model_like": "moondream", "max_tokens": 120, "temperature": 0.1, "ctx": 1200, "desc": "看图"},
}

# 预算：默认每区段上限（估算 token；中文按 1 字 1 token 计，够用且保守）
SECTION_BUDGET = {"sys": 220, "shots": 260, "cards": 320, "history": 180, "tools": 520, "user": 120}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_kernel_cases(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  query TEXT NOT NULL, expect_tool TEXT NOT NULL, note TEXT DEFAULT '',
  created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS ai_kernel_versions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL, body_json TEXT NOT NULL,
  score REAL DEFAULT 0, hit INTEGER DEFAULT 0, total INTEGER DEFAULT 0,
  active INTEGER DEFAULT 0, note TEXT DEFAULT '', created_at TEXT);
CREATE TABLE IF NOT EXISTS ai_kernel_runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, version_id INTEGER, score REAL, hit INTEGER,
  total INTEGER, detail_json TEXT, created_at TEXT);
"""

# 内置 few-shot（v1）。迭代层会在它上面生长新版本，内置这三条永远兜底。
BASE_SHOTS = [
    {"q": "还有什么没提交", "tool": "git.status", "args": {}},
    {"q": "帮我把提到报价的文件翻出来", "tool": "files.search", "args": {"query": "报价"}},
    {"q": "北纬 22.5 东经 114.1 在世界的什么位置", "tool": "world.locate", "args": {"lat": 22.5, "lon": 114.1}},
]

# 宽口径规则分支：命中一个词就算，句子里有数字时最容易走偏，交给模型复核
WEAK_RULES = {"world.list", "workspace.overview", "room.list", "files.search"}

# 蒸馏词表直接采用的门槛：分数够高、且领先第二名足够多才敢不走模型
HINT_MIN = 2.2
# 召回的噪声底：两个 bigram 重叠（0.24）以下视为偶合，不当候选
RECALL_MIN = 0.24
_LOCK = threading.Lock()
_KEEP: dict[str, Any] = {"loads": 0, "switch_ms": 0, "calls": 0, "last_role": "", "last_model": "",
                         "budget": {"used": 0, "budget": 0, "dropped": 0, "n": 0}}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ensure():
    with get_conn() as c:
        c.executescript(_SCHEMA)
        c.commit()


_ensure()


# ---------------------------------------------------------------- 工具函数
def est_tokens(text: str) -> int:
    """粗估 token：中日韩按 1 字 1 token，ASCII 按 4 字符 1 token。只用于预算与对比。"""
    s = text or ""
    cjk = sum(1 for ch in s if "\u4e00" <= ch <= "\u9fff")
    rest = len(s) - cjk
    return int(cjk + (rest + 3) // 4)


def compile_ctx(sections: list[tuple[str, int, str]], budget: int) -> tuple[str, dict]:
    """按优先级编译上下文。

    sections: [(name, priority, text)]，priority 数字越小越先装。
    返回 (合并文本, 报告)。报告里写清「装了什么、丢了多少 token」——
    不报告丢弃量的预算管理等于没有预算，没人知道模型到底看到了什么。
    """
    total, kept, dropped = 0, [], []
    for name, prio, text in sorted(sections, key=lambda x: x[1]):
        if not (text or "").strip():
            continue
        cap = SECTION_BUDGET.get(name, 400)
        t = text.strip()
        tk = est_tokens(t)
        if tk > cap:                      # 单区超上限：截断，别让一个区段吃掉整份预算
            t = t[: max(40, int(len(t) * cap / max(tk, 1)))] + "…"
            tk = est_tokens(t)
        if total + tk > budget:
            dropped.append({"name": name, "tokens": tk})
            continue
        total += tk
        kept.append((name, t))
    body = "\n\n".join(f"## {n}\n{t}" for n, t in kept)
    return body, {"used": total, "budget": budget, "kept": [n for n, _ in kept],
                  "dropped": dropped, "dropped_tokens": sum(d["tokens"] for d in dropped)}


# ---------------------------------------------------------------- 技能卡与召回
def _skills() -> dict:
    from app import ai_copilot
    base = dict(ai_copilot.SKILLS)
    # R193：外采技能（GitHub 学到、用户采纳过）并进同一张表 —— 召回、路由、技能卡
    # 走的都是这一个 dict，不需要给外部技能另开一条通路。enabled=0 的不在这里。
    try:
        from app import skill_mine
        base.update(skill_mine.ext_skill_map())
    except Exception:
        pass
    return base


def card_of(sid: str, s: dict, full: bool = False) -> str:
    """一行技能卡：id(参数): 说明。full=True 时带上副作用标记。"""
    params = (s.get("params") or "").strip()
    desc = (s.get("desc") or "").strip()
    if not full:
        desc = desc[:34]
    flag = " [写库]" if s.get("side_effect") else ""
    return f"- {sid}({params}): {desc}{flag}" if params else f"- {sid}: {desc}{flag}"


_SYN = {
    "找": "files.search", "搜": "files.search", "检索": "files.search", "翻": "files.search",
    "查": "files.search", "列": None, "有哪些": None, "都有啥": None, "多少": None,
    "几": None, "提交": "git.status", "改动": "git.status", "干净": "git.status",
    "跑": "shell.run", "执行": "shell.run", "测试": "shell.run",
    "改成": "code.edit", "换成": "code.edit", "替换": "code.edit",
    "去": "room.route", "走": "room.route", "导航": "room.route", "带我去": "room.route",
    "进": "bldg.enter", "楼": "bldg.enter", "星球": "world.list", "世界": "world.list",
    "积分": "compute.stats", "任务板": "compute.board", "待领": "compute.board",
    "工位": "bench.pin", "搬": "arm.pick", "抓": "arm.pick",
    "几点": "time.now", "日期": "time.now", "几号": "time.now", "时间": "time.now",
}


_HINT_CACHE: dict = {"at": 0.0, "map": {}}


def kw_hints() -> dict[str, str]:
    """当前版本蒸馏出来的「关键词 → 技能」表（模型教规则，零成本复用）。"""
    import time as _t
    if _t.time() - _HINT_CACHE["at"] < 20:
        return _HINT_CACHE["map"]
    m = {}
    try:
        with get_conn() as c:
            r = c.execute("SELECT body_json FROM ai_kernel_versions WHERE kind='router' AND active=1 "
                          "ORDER BY id DESC LIMIT 1").fetchone()
        if r:
            body = json.loads(r["body_json"])
            m = {str(k): str(v) for k, v in (body.get("kw_hints") or {}).items() if k and v}
    except Exception:
        m = {}
    _HINT_CACHE.update({"at": _t.time(), "map": m})
    return m


def recall(message: str, k: int = 6) -> list[dict]:
    """技能召回：字符 bigram 重叠 + 关键词直投 + 迭代蒸馏出的词表 + 名字命中。

    只召回前 K 个——这是「最小上下文」的第一道闸：21 个技能全塞提示，
    1.5B 的模型会被无关卡片带偏，而且每次都要多算 600+ token。
    """
    skills = _skills()
    text = (message or "").lower()
    bg = {text[i:i + 2] for i in range(len(text) - 1)} or {text}
    # 关键词直投：命中的技能先加分
    boots: dict[str, float] = {}
    for word, sid in _SYN.items():
        if word and word in text and sid:
            boots[sid] = boots.get(sid, 0) + 1.6
    # 迭代层蒸馏的词（来自历史失败样本）：权重略低于内置词表，但同样是零模型成本
    for word, sid in kw_hints().items():
        if word and word in text and sid in skills:
            boots[sid] = boots.get(sid, 0) + 1.4
    scored = []
    # 外采技能自带一串中文触发词（skill_mine 采纳时按缺口翻出来的）：中文原话命中
    # 就直投，和内置词表同等权重 —— 否则英文描述的外部技能永远进不了候选。
    for sid, s in skills.items():
        zh = (s.get("zh") or "").split() if isinstance(s, dict) else []
        if any(len(w) >= 2 and w.lower() in text for w in zh):
            boots[sid] = boots.get(sid, 0.0) + 1.5
    for sid, s in skills.items():
        blob = (sid + " " + (s.get("name") or "") + " " + (s.get("desc") or "")).lower()
        sb = {blob[i:i + 2] for i in range(len(blob) - 1)}
        overlap = len(bg & sb)
        name_hit = 0.8 if re.search(re.escape(sid.split(".")[-1]), text) else 0.0
        score = overlap * 0.12 + name_hit + boots.get(sid, 0.0)
        # R180：单个 bigram 的 0.12 分等于噪声——以前它也进候选，于是「这台机器今天表现怎么样」
        # 的候选里只有个 image.see，反问就成了「你是想让我看图吗」。低于两个字的偶合一律不要。
        if score >= RECALL_MIN:
            scored.append({"tool": sid, "score": round(score, 3)})
    scored.sort(key=lambda x: -x["score"])
    return scored[:k]


# ---------------------------------------------------------------- 模型调用
def _role_model(role: str) -> str:
    """把角色解析成具体权重名；解析不到返回空（ai_local 会退回全局默认）。"""
    spec = ROLE_SPECS.get(role) or {}
    want = spec.get("model_like") or ""
    try:
        from app import ai_local
        if role == "vision":                 # 视觉档要主干 + mmproj 成对存在才算可用
            return want if ai_local.vision_status().get("ready") else ""
        if ai_local.resolve_model(want):
            return want
    except Exception:
        pass
    return ""


def call_role(role: str, messages: list[dict], max_tokens: int | None = None) -> tuple[str, dict]:
    """按角色调模型，并把「换载花了多久」记录下来。

    换载代价是真实的：1.5B→3B 要重新 mmap 权重（本机约 2~4 s）。不记录就会有人以为
    「多模型复用」是免费的。
    """
    from app import ai_local
    spec = ROLE_SPECS.get(role) or ROLE_SPECS["writer"]
    want = _role_model(role)
    t0 = time.time()
    prev = getattr(getattr(ai_local, "_runner", None), "model", None) or {}
    # ai_local.chat 返回 (文本, 运行信息)，不是裸字符串——这里必须解包，
    # 否则下游拿到的是一整个 tuple（R179 首跑就是死在这里）。
    text, info = ai_local.chat(messages, max_tokens=max_tokens or spec["max_tokens"],
                               temperature=spec["temperature"], model=want)
    ms = int((time.time() - t0) * 1000)
    cur = getattr(getattr(ai_local, "_runner", None), "model", None) or {}
    switched = bool(prev.get("path")) and prev.get("path") != cur.get("path")
    with _LOCK:
        _KEEP["calls"] += 1
        load_ms = int(info.get("load_ms") or 0)
        _KEEP["load_ms"] = _KEEP.get("load_ms", 0) + load_ms
        if load_ms:
            _KEEP["reloads"] = _KEEP.get("reloads", 0) + 1
        if switched:
            _KEEP["loads"] += 1
            _KEEP["switch_ms"] += ms
        _KEEP["last_role"] = role
        _KEEP["last_model"] = cur.get("name") or want
    return text, {"role": role, "model": cur.get("name") or want, "ms": ms, "switched": switched,
                  "load_ms": load_ms, "ok": bool(info.get("ok")), "error": info.get("error") or ""}


def see_image(path: str, question: str = "") -> dict:
    """看图：中文问题 →（planner 译英）→ moondream 看图 →（writer 译中）。

    moondream2 不懂中文提问，直接喂中文它会给「Yes」这种废答案（实测过），
    所以这条链路上有两个翻译枢：一个是问题、一个是答案。代价是每次多 2~4 s，
    换来的是「中文问、中文答」真的能用。
    """
    from app import ai_local
    st = ai_local.vision_status()
    if not st.get("ready"):
        return {"ok": False, "error": "vision_unavailable", "status": st}
    q_en = ""
    if question.strip():
        try:
            txt, _ = call_role("planner", [
                {"role": "system", "content": "Translate the user's question into ONE short English "
                                              "sentence asking about an image. Output only that sentence."},
                {"role": "user", "content": question.strip()[:200]}], max_tokens=48)
            q_en = (txt or "").strip().splitlines()[0][:140] if (txt or "").strip() else ""
        except Exception:
            q_en = ""
    try:
        desc, info = ai_local.vision_caption(path, q_en)
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    zh = ""
    if desc:
        try:
            zh, _ = call_role("writer", [
                {"role": "system", "content": "把这段英文的图片描述译成简洁中文，1~2 句；"
                                              "只翻译，不要补充不存在的细节。"},
                {"role": "user", "content": desc[:600]}], max_tokens=140)
            zh = (zh or "").strip()
        except Exception:
            zh = ""
    return {"ok": True, "zh": zh or desc, "en": desc, "q_en": q_en,
            "ms": info.get("ms"), "model": info.get("model"), "path": path}


def _json_of(text: str) -> dict | None:
    """从模型输出里抠 JSON。小模型爱加解释、爱用单引号，要能兜住。"""
    t = (text or "").strip()
    m = re.search(r"\{[\s\S]*\}", t)
    if not m:
        return None
    raw = m.group(0)
    for cand in (raw, raw.replace("'", '"').replace("，", ","), re.sub(r",\s*}", "}", raw)):
        try:
            v = json.loads(cand)
            if isinstance(v, dict):
                return v
        except Exception:
            continue
    return None


_ROUTER_SYS = (
    "你是工作台的路由器。只从给定技能里选一个，输出一行 JSON："
    '{"tool":"技能id","args":{},"conf":0.0}。'
    "conf 是你对判断的确信度，0~1。选不出就把 tool 留空、conf 给 0。不要解释。"
)


def _router_messages(message: str, cards: list[str], shots: list[dict]) -> list[dict]:
    sec = [("sys", 1, _ROUTER_SYS)]
    if shots:
        sec.append(("shots", 2, "\n".join(
            f"用户：{s['q']}\n输出：{json.dumps({'tool': s['tool'], 'args': s.get('args') or {}, 'conf': 0.9}, ensure_ascii=False)}"
            for s in shots)))
    sec.append(("cards", 3, "候选技能：\n" + "\n".join(cards)))
    sec.append(("user", 9, "用户：" + message))
    body, rep = compile_ctx(sec, ROLE_SPECS["router"]["ctx"])
    with _LOCK:
        b = _KEEP["budget"]
        b["used"] += rep["used"]; b["budget"] += rep["budget"]
        b["dropped"] += rep["dropped_tokens"]; b["n"] += 1
    return [{"role": "system", "content": body}, {"role": "user", "content": message}], rep


def active_shots() -> list[dict]:
    """当前启用的 few-shot 集（迭代层产物）；没有就退回内置三条。"""
    try:
        with get_conn() as c:
            r = c.execute("SELECT body_json FROM ai_kernel_versions WHERE kind='router' AND active=1 "
                          "ORDER BY id DESC LIMIT 1").fetchone()
        if r:
            body = json.loads(r["body_json"])
            if body.get("few_shots"):
                return body["few_shots"]
    except Exception:
        pass
    return list(BASE_SHOTS)


def route(message: str, allow_model: bool = True, shots: list[dict] | None = None,
          debug: bool = False) -> dict:
    """一句话 → 技能调用。返回 {calls, source, conf, clarify, ctx, ms}。

    顺序：规则（零成本、确定）→ router 模型 → planner 复核 → 反问候选。
    「错命中比空更糟」：模型给的置信度低于 0.6 一律不执行，宁可让用户点一下候选。
    """
    from app import ai_copilot
    t0 = time.time()
    out = {"calls": [], "source": "none", "conf": 0.0, "clarify": [], "ctx": None, "ms": 0}
    rules = ai_copilot.plan(message) if message else []
    if rules:
        out.update({"calls": rules, "source": "rules", "conf": 1.0})
        # 弱规则复核：这几条分支是「看见一个词就命中」的宽口径（世界/概览/房间/找文件），
        # 句子里又带着数字时最容易走偏。让 3B 在「规则结果 + 召回前 3」里再选一次，
        # 它说了算——规则快、模型纠，比两边各执一词强。
        weak = [c["tool"] for c in rules if c["tool"] in WEAK_RULES]
        if weak and allow_model and re.search(r"\d", message or ""):
            alt = [{"tool": t, "score": 1.0} for t in weak] + recall(message, k=4)
            seen, cand = set(), []
            for p in alt:
                if p["tool"] in seen or p["tool"] not in _skills():
                    continue
                seen.add(p["tool"])
                cand.append(card_of(p["tool"], _skills()[p["tool"]], full=True))
            msgs, rep = _router_messages(
                message, cand[:5], (shots if shots is not None else active_shots()))
            try:
                text, meta = call_role("planner", msgs)
                v = _json_of(text) or {}
                tool = str(v.get("tool") or "").strip()
                conf = float(v.get("conf") or 0)
                out["ctx"] = rep
                out["model"] = meta.get("model")
                out["model_ms"] = meta.get("ms")
                if debug:
                    out["raw"] = {"check": (text or "")[:300]}
                if tool in _skills() and tool not in weak and conf >= 0.7:
                    out.update({"calls": [{"tool": tool,
                                           "args": v.get("args") if isinstance(v.get("args"), dict) else {}}],
                                "source": "model:check", "conf": round(conf, 2)})
            except Exception as e:
                out["error"] = f"check:{type(e).__name__}: {e}"
        out["ms"] = int((time.time() - t0) * 1000)
        return out
    skills = _skills()
    picks = recall(message, k=6)
    # 蒸馏词表层（零成本）：迭代学到的「词 → 技能」如果分数高、且明显领先第二名，
    # 直接采用——但只允许**无参数技能**（列星体 / 看仓库状态 / 列房间），
    # 有参数的技能（改文件、搜文件）乱给空参会改错地方，那是比答错更糟的事。
    # 这一层必须排在 allow_model 早退之前：模型不可用时，它才是唯一的救兵。
    if picks:
        top = picks[0]
        gap = top["score"] - (picks[1]["score"] if len(picks) > 1 else 0.0)
        s = skills.get(top["tool"]) or {}
        if (top["score"] >= HINT_MIN and gap >= 0.8 and not (s.get("params") or "").strip()):
            out.update({"calls": [{"tool": top["tool"], "args": {}}], "source": "hint",
                        "conf": round(min(0.9, top["score"] / 4), 2)})
            out["ms"] = int((time.time() - t0) * 1000)
            return out
    if not allow_model:
        out["source"] = "no_model"
        out["ms"] = int((time.time() - t0) * 1000)
        return out
    if not picks:                        # 一个都召不回来，模型也没得选
        # 但也不能就这么答一句「没有对应技能」了事——那在用户眼里就是「蠢」。
        # 给三个最常用的兜底候选让人点一下，也算把话接住。
        fallback = [t for t in ("workspace.overview", "files.search", "git.status") if t in skills]
        out["source"] = "no_skill"
        # R181：候选带上「点了要填什么」（spec/missing），前端才知道该直接跑还是先弹表单
        out["clarify"] = [ai_copilot.clarify_card(t) for t in fallback]
        out["ms"] = int((time.time() - t0) * 1000)
        return out
    cards = [card_of(p["tool"], skills.get(p["tool"]) or {}) for p in picks if p["tool"] in skills]
    msgs, rep = _router_messages(message, cards, (shots if shots is not None else active_shots()))
    out["ctx"] = rep

    def _try(role: str, cards_: list[str]) -> dict | None:
        m, r = _router_messages(message, cards_, (shots if shots is not None else active_shots()))
        try:
            text, meta = call_role(role, m)
        except Exception as e:
            out["error"] = f"{type(e).__name__}: {e}"
            return None
        if debug:
            out.setdefault("raw", {})[role] = (text or "")[:300]
        out["ctx"] = r
        out["model"] = meta.get("model")
        out["model_ms"] = meta.get("ms")
        v = _json_of(text)
        if not v:
            return None
        tool = str(v.get("tool") or "").strip()
        if tool not in skills:
            return None
        try:
            conf = float(v.get("conf") or 0)
        except Exception:
            conf = 0.0
        args = v.get("args") if isinstance(v.get("args"), dict) else {}
        return {"tool": tool, "args": args, "conf": conf}

    got = _try("router", cards)
    if got and got["conf"] >= 0.6:
        out.update({"calls": [{"tool": got["tool"], "args": got["args"]}],
                    "source": "model:router", "conf": round(got["conf"], 2)})
        out["ms"] = int((time.time() - t0) * 1000)
        return out

    # router 不确定：让 3B 在更窄的候选里复核（前 3 个 + 完整描述，仍是最小上下文）
    narrow = picks[:3] or picks
    cards3 = [card_of(p["tool"], skills.get(p["tool"]) or {}, full=True) for p in narrow if p["tool"] in skills]
    got2 = _try("planner", cards3)
    if got2 and got2["conf"] >= 0.6:
        out.update({"calls": [{"tool": got2["tool"], "args": got2["args"]}],
                    "source": "model:planner", "conf": round(got2["conf"], 2)})
        out["ms"] = int((time.time() - t0) * 1000)
        return out

    out["source"] = "clarify"
    cand = [p["tool"] for p in narrow if p["tool"] in skills]
    # 候选只有一条时用户没法选：补上三个最常用的兜底，凑成「要我做哪个」的三个按钮
    for t in ("workspace.overview", "files.search", "git.status"):
        if len(cand) >= 3:
            break
        if t in skills and t not in cand:
            cand.append(t)
    out["clarify"] = [ai_copilot.clarify_card(t) for t in cand[:3]]
    out["conf"] = round((got2 or got or {}).get("conf", 0.0), 2)
    out["ms"] = int((time.time() - t0) * 1000)
    return out


# ---------------------------------------------------------------- 自我迭代
def cases_list() -> list[dict]:
    with get_conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM ai_kernel_cases ORDER BY id")]


def seed_cases(rows: list[tuple]) -> int:
    """写金标样本；query 已存在就更新期望，不重复插入。"""
    n = 0
    with get_conn() as c:
        for q, tool, note in rows:
            r = c.execute("SELECT id FROM ai_kernel_cases WHERE query=?", (q,)).fetchone()
            if r:
                c.execute("UPDATE ai_kernel_cases SET expect_tool=?, note=?, updated_at=? WHERE id=?",
                          (tool, note, _now(), r["id"]))
            else:
                c.execute("INSERT INTO ai_kernel_cases(query,expect_tool,note,created_at,updated_at) "
                          "VALUES (?,?,?,?,?)", (q, tool, note, _now(), _now()))
            n += 1
        c.commit()
    return n


def _evaluate(shots: list[dict], allow_model: bool = True, limit: int = 40) -> dict:
    rows = cases_list()[:limit]
    hit = wrong = miss = 0
    detail = []
    for r in rows:
        res = route(r["query"], allow_model=allow_model, shots=shots)
        got = [c["tool"] for c in res["calls"]]
        if r["expect_tool"] in got:
            hit += 1
            tag = "hit"
        elif got:
            wrong += 1
            tag = "wrong"
        else:
            miss += 1
            tag = "miss"
        detail.append({"q": r["query"], "want": r["expect_tool"], "got": got,
                       "src": res["source"], "conf": res["conf"], "tag": tag})
    total = max(len(rows), 1)
    return {"hit": hit, "wrong": wrong, "miss": miss, "total": len(rows),
            "score": round(hit / total, 3), "detail": detail}


def _make_shot(case: dict) -> dict:
    """把一条失败样本改写成 few-shot + 待蒸馏的关键词。

    tool 已知（金标），只让 planner 补 args 和 1-2 个关键词——上下文里只有这一句和这一个
    技能的参数名，比「让模型自己猜工具还能猜对参数」现实得多。关键词是给规则侧用的：
    模型这次看懂了，下次这类话就该零成本认得，不用再叫模型。
    """
    skills = _skills()
    s = skills.get(case["expect_tool"]) or {}
    params = (s.get("params") or "").strip()
    args, kws = {}, []
    if params or True:
        try:
            msg, _ = compile_ctx([
                ("sys", 1, "只输出一行 JSON：{\"args\":{参数名:值},\"keywords\":[\"1~2 个能识别这类话的中文词\"]}。不要解释。"),
                ("cards", 2, f"技能 {case['expect_tool']} 参数：{params or '无'}；说明：{(s.get('desc') or '')[:60]}"),
                ("user", 9, "用户：" + case["query"]),
            ], ROLE_SPECS["planner"]["ctx"])
            text, _meta = call_role("planner", [{"role": "system", "content": msg},
                                                {"role": "user", "content": case["query"]}])
            v = _json_of(text)
            if isinstance(v, dict):
                a = v.get("args") if isinstance(v.get("args"), dict) else {}
                args = {k: a[k] for k in a if k in params} if params else {}
                raw = [str(x).strip() for x in (v.get("keywords") or []) if str(x).strip()]
                # 清洗：必须是这句话里真出现过的中文词——小模型会把提示词里的说明
                # （「1~2 个能识别这类话的中文词」）原样抄成关键词，抄出来的词对规则毫无用处。
                kws = [w for w in raw if 1 < len(w) <= 8 and w in case["query"]
                       and not re.fullmatch(r"[\d.]+", w)][:2]
        except Exception:
            args, kws = {}, []
    return {"q": case["query"], "tool": case["expect_tool"], "args": args, "keywords": kws}


def iterate(allow_model: bool = True, max_new: int = 8) -> dict:
    """跑一轮自我迭代：离线口径评测 → 失败样本蒸馏成 few-shot/关键词 → 新版本重测 → 涨分才启用。

    两个口径都报：`rule`（不动模型，靠规则+蒸馏词表）与 `full`（规则+模型）。
    只看 full 会掩盖问题——模型一旦不可用（内存不够、权重损坏），系统会退回 rule 口径，
    那个数字才是「没算力时有多聪明」。
    """
    cur_shots = active_shots()
    cur_hints = dict(kw_hints())
    before_rule = _evaluate(cur_shots, allow_model=False)
    fails = [d for d in before_rule["detail"] if d["tag"] != "hit"][:max_new]
    made, new_hints = [], dict(cur_hints)
    for d in fails:
        if any((s.get("q") or "").strip() == d["q"].strip() for s in cur_shots):
            continue
        shot = _make_shot({"query": d["q"], "expect_tool": d["want"]})
        made.append(shot)
        for w in shot.get("keywords") or []:
            if 1 < len(w) <= 8:
                new_hints[w] = d["want"]
    _HINT_CACHE["at"] = 0.0                    # 让 recall 立刻读到候选词表
    cand_shots = made + cur_shots
    # 评测候选版本：词表先进 DB 也不行（不该为评测污染线上），这里直接临时换缓存
    old = dict(_HINT_CACHE)
    _HINT_CACHE.update({"at": time.time() + 3600, "map": new_hints})
    after_rule = _evaluate(cand_shots, allow_model=False)
    full = _evaluate(cand_shots, allow_model=True) if allow_model else None
    promoted = bool(made) and after_rule["score"] > before_rule["score"]
    if not promoted:
        _HINT_CACHE.clear(); _HINT_CACHE.update(old)
    else:
        _HINT_CACHE.update({"at": time.time(), "map": new_hints})
    with get_conn() as c:
        c.execute("INSERT INTO ai_kernel_runs(version_id,score,hit,total,detail_json,created_at) "
                  "VALUES (?,?,?,?,?,?)",
                  (0, after_rule["score"], after_rule["hit"], after_rule["total"],
                   json.dumps({"before": before_rule["detail"], "after": after_rule["detail"],
                               "full": (full or {}).get("detail")}, ensure_ascii=False), _now()))
        if promoted:
            c.execute("UPDATE ai_kernel_versions SET active=0 WHERE kind='router'")
            c.execute("INSERT INTO ai_kernel_versions(kind,body_json,score,hit,total,active,note,created_at) "
                      "VALUES ('router',?,?,?,?,1,?,?)",
                      (json.dumps({"few_shots": cand_shots, "kw_hints": new_hints}, ensure_ascii=False),
                       after_rule["score"], after_rule["hit"], after_rule["total"],
                       f"自动迭代 +{len(made)} 例 / +{len(new_hints) - len(cur_hints)} 词", _now()))
        c.commit()
        vid = c.execute("SELECT id FROM ai_kernel_versions WHERE kind='router' AND active=1 "
                        "ORDER BY id DESC LIMIT 1").fetchone()
    return {"before": {"score": before_rule["score"], "hit": before_rule["hit"], "total": before_rule["total"]},
            "after": {"score": after_rule["score"], "hit": after_rule["hit"], "total": after_rule["total"]},
            "full": ({"score": full["score"], "hit": full["hit"], "total": full["total"]} if full else None),
            "new_shots": len(made), "new_hints": len(new_hints) - len(cur_hints),
            "promoted": promoted, "version": (vid["id"] if vid else 0),
            "shots": [{"q": s["q"], "tool": s["tool"], "keywords": s.get("keywords")} for s in made],
            "fails": [{"q": d["q"], "want": d["want"], "got": d["got"]} for d in fails]}


def versions() -> list[dict]:
    with get_conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT id,kind,score,hit,total,active,note,created_at FROM ai_kernel_versions ORDER BY id DESC")]
    return rows


def activate(version_id: int) -> dict:
    with get_conn() as c:
        r = c.execute("SELECT * FROM ai_kernel_versions WHERE id=?", (version_id,)).fetchone()
        if not r:
            return {"ok": False, "error": "版本不存在"}
        c.execute("UPDATE ai_kernel_versions SET active=0 WHERE kind=?", (r["kind"],))
        c.execute("UPDATE ai_kernel_versions SET active=1 WHERE id=?", (version_id,))
        c.commit()
    return {"ok": True, "id": version_id}


# ---------------------------------------------------------------- 状态
def status() -> dict:
    try:
        from app import ai_local
        st = ai_local.status()
        models = ai_local.list_models()
        vst = ai_local.vision_status()
    except Exception as e:
        st, models, vst = {"error": str(e)}, [], {}
    roles = {}
    for role, spec in ROLE_SPECS.items():
        roles[role] = {"model_like": spec["model_like"], "ctx": spec["ctx"],
                       "resolved": bool(_role_model(role)), "desc": spec["desc"]}
    with _LOCK:
        keep = json.loads(json.dumps(_KEEP))
    b = keep["budget"]
    return {
        "runtime": st.get("runtime"), "enabled": st.get("enabled"),
        "resident": {"model": st.get("model"), "loaded": st.get("loaded"),
                     "gb": st.get("model_gb"), "calls": st.get("calls"), "last_ms": st.get("last_ms"),
                     "error": st.get("error")},
        "roles": roles,
        "models": [{"name": m.get("name"), "gb": m.get("gb"), "vision": m.get("vision"),
                    "lora": m.get("lora"), "current": m.get("current")} for m in models],
        "keepalive": keep,
        "budget": {"avg_used": round(b["used"] / b["n"], 1) if b["n"] else 0,
                   "avg_budget": round(b["budget"] / b["n"], 1) if b["n"] else 0,
                   "dropped": b["dropped"], "samples": b["n"]},
        "active_version": (versions() or [{}])[0].get("id", 0),
        "cases": len(cases_list()),
        "vision": vst,
    }
