# -*- coding: utf-8 -*-
"""R198：模型分层 —— **拆解层**（大模型）+ **执行层**（本机小模型）。

## 为什么是「反过来」
用户原本的方向是「调 1.5B，用多个 1.5B 拼出更大模型的能力，把问题拆成子任务，
再靠一个总向量库做长记忆」。这条路的瓶颈不在编排，而在**裁判质量**：
1.5B 拆出来的子任务彼此不认（拆得不对、依赖没说清），后面再拼也拼不回来。
所以顺序反一下：**拆解交给一个能写代码的大模型**，本机小模型只做「按给定步骤执行」。
这也是「用最小上下文完成多项工作」的真实前提：每一步的上下文是由拆解层裁好的，
执行层不需要看见整段历史。

## 铁律（不许含糊的地方）
- 拆解层没配好时，`split()` 必须返回 `planner_not_configured` 并写清「没有拆」，
  **不许**拿本机 1.5B 冒充拆解层，也不许假装拆过。
- 拆解层返回的不是合法 JSON 时，把**原文尾部**一起返回，让人看见它到底吐了什么。
- 执行层加载不了模型时，明确 `degraded=true` 并给出原因，不返回空字符串冒充成功。

## 配置
存 `settings` 表 key=`model_tiers`，形如：
    {"planner": {"base_url": "...", "model": "...", "key": "...", "timeout": 60},
     "executor": {"model": "", "max_tokens": 192}}
API key 只在服务端保存，回给前端时只给 `has_key`，不回传明文。
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

from app.db import get_conn

SETTING_KEY = "model_tiers"


def _load() -> dict:
    try:
        with get_conn() as c:
            r = c.execute("SELECT value FROM settings WHERE key=?", (SETTING_KEY,)).fetchone()
        if r:
            return json.loads(r["value"]) if isinstance(r["value"], str) else json.loads(r[0])
    except Exception:
        pass
    # 环境变量兜底：想用现成的 OpenAI 兼容服务，不必先进界面
    if os.getenv("WB_PLANNER_BASE_URL"):
        return {"planner": {"base_url": os.getenv("WB_PLANNER_BASE_URL"),
                            "model": os.getenv("WB_PLANNER_MODEL", ""),
                            "key": os.getenv("WB_PLANNER_KEY", "")}}
    return {"planner": {}, "executor": {}}


def save(cfg: dict) -> dict:
    cur = _load()
    out = {"planner": dict(cur.get("planner") or {}), "executor": dict(cur.get("executor") or {})}
    for sec in ("planner", "executor"):
        src = cfg.get(sec) or {}
        for k, v in src.items():
            if k == "key":
                if v == "__keep__":       # 前端没改 key，别把已有的抹掉
                    continue
                out[sec]["key"] = str(v or "").strip()
            else:
                out[sec][k] = v
    with get_conn() as c:
        c.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (SETTING_KEY, json.dumps(out, ensure_ascii=False)))
        c.commit()
    return {"ok": True, "cfg": mask(out)}


def mask(cfg: dict) -> dict:
    """回给前端用：key 只留「有没有」，明文不出服务端。"""
    p = dict(cfg.get("planner") or {})
    k = p.pop("key", "") or ""
    p["has_key"] = bool(k)
    p["key_tail"] = ("…" + k[-4:]) if len(k) >= 4 else ""
    return {"planner": p, "executor": dict(cfg.get("executor") or {})}


def planner_ready(cfg: dict | None = None) -> tuple[bool, str]:
    p = ((cfg or _load()).get("planner") or {})
    if not (p.get("base_url") or "").strip():
        return False, "拆解层没配地址（base_url）"
    if not (p.get("model") or "").strip():
        return False, "拆解层没填模型名"
    if not (p.get("key") or "").strip():
        return False, "拆解层没有 API key"
    return True, ""


def status() -> dict:
    from app import ai_local
    cfg = _load()
    ok, why = planner_ready(cfg)
    ex = ai_local.status()
    try:
        models = ai_local.list_models()
    except Exception:
        models = []
    dflt = default_executor(models)
    pick = (cfg.get("executor") or {}).get("model") or ""
    return {"ok": True, "planner": {**mask(cfg)["planner"], "ready": ok, "why": why},
            "executor": {**ex, "kind": "local_gguf",
                         "ready": bool(ex.get("enabled")) and ex.get("runtime") != "missing",
                         "model": ex.get("model"),
                         "pick": pick,
                         "default": dflt,
                         "effective": pick or dflt,
                         "choices": [{"name": m.get("name"), "gb": m.get("gb"),
                                      "vision": bool(m.get("vision")), "lora": bool(m.get("lora"))}
                                     for m in models]},
            "rule": "拆解层出步骤，执行层照步骤做；两层互不替代"}


# R198D：执行层默认权重钉在基础 instruct 权重上，不跟会话 pin 的 LoRA。
# 理由（实测）：同一组步骤 wb-sft-v2 跑 21.7 s，qwen2.5-1.5b 跑 4.0 s；
# LoRA 是为「说话方式」训的，拿它当通用执行器既慢又不是它的强项。
DEFAULT_EXEC = "qwen2.5-1.5b-instruct-q4_k_m.gguf"


def default_executor(models: list | None = None) -> str:
    """挑一个本机真有的基础权重当执行层默认；优先钉死的那只，其次 1.5b 档，最后任取非 LoRA。"""
    from app import ai_local
    try:
        names = [str(m.get("name")) for m in (models if models is not None else ai_local.list_models())]
    except Exception:
        names = []
    if DEFAULT_EXEC in names:
        return DEFAULT_EXEC
    base = [n for n in names if not n.startswith("lora:")]
    small = [n for n in base if "1.5b" in n.lower()]
    return (small or base or [""])[0]


PLAN_SYS = (
    "你是一个任务拆解器。用户给你一句话需求，你把它拆成 2-5 个可独立执行的子任务，"
    "每个子任务只做一件事。必须只输出 JSON 数组，不要解释、不要代码块。"
    "每个元素形如 {\"goal\": \"一句话要做什么\", \"tool\": \"建议用的工具名，没有就写 none\", "
    "\"expect\": \"这一步完成的可验收结果\"}。"
)


def split(need: str, ctx: str = "") -> dict:
    """调用拆解层。没配置就明确说没拆，绝不伪造。"""
    cfg = _load()
    ok, why = planner_ready(cfg)
    if not ok:
        return {"ok": False, "error": "planner_not_configured", "detail": why,
                "note": "这一步没有拆解，也没有拿本机小模型顶替——小模型当拆解器拆出来的子任务互相不认。"}
    p = cfg["planner"]
    base = p["base_url"].rstrip("/")
    url = base + ("/chat/completions" if base.endswith("/v1") else "/v1/chat/completions")
    body = {"model": p.get("model"),
            "messages": [{"role": "system", "content": PLAN_SYS},
                         {"role": "user", "content": (ctx + "\n" if ctx else "") + need}],
            "temperature": 0.2, "max_tokens": 700, "stream": False}
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                headers={"Content-Type": "application/json",
                                         "Authorization": "Bearer " + p.get("key", "")},
                                method="POST")
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=float(p.get("timeout") or 60)) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        return {"ok": False, "error": "planner_http_%s" % e.code, "detail": detail or str(e),
                "ms": int((time.time() - t0) * 1000)}
    except Exception as e:
        return {"ok": False, "error": "planner_unreachable",
                "detail": "%s: %s" % (type(e).__name__, e), "ms": int((time.time() - t0) * 1000)}

    ms = int((time.time() - t0) * 1000)
    try:
        data = json.loads(raw)
        text = (data["choices"][0]["message"]["content"] or "").strip()
    except Exception:
        return {"ok": False, "error": "planner_bad_response", "detail": raw[-300:], "ms": ms}

    steps = _parse_steps(text)
    if steps is None:
        return {"ok": False, "error": "planner_not_json", "detail": text[-300:], "ms": ms,
                "note": "它回了话，但不是 JSON 数组。原文尾部见 detail。"}
    return {"ok": True, "steps": steps, "raw": text[:800], "ms": ms,
            "model": p.get("model"), "usage": (data.get("usage") or {})}


def _parse_steps(text: str):
    """容错解析：去代码块 → 找 JSON 值 → 找出数组。

    R198D 补：大模型回「对象裹数组」（`{"steps":[...]}`）也得认。顺序：
      ① 整段能解析成 list → 直接用；
      ② 整段/首个 `{...}` 是 dict → 在里面找第一个「元素是 dict 或 str 的 list」值；
      ③ 都不是，再退回「第一个 [ 到最后一个 ]」的截取（原来那条路）。
    绝不在解析失败时编步骤：返回 None，调用方会如实说「没有拆」。
    """
    s = text.strip()
    if s.startswith("```"):
        s = s.split("```")[1] if "```" in s[3:] else s.strip("`")
        s = s.lstrip("json").strip() if s.lower().startswith("json") else s

    def _clean(arr):
        if not isinstance(arr, list) or not arr:
            return None
        out = []
        for i, x in enumerate(arr[:6]):
            if isinstance(x, str):
                out.append({"n": i + 1, "goal": x, "tool": "none", "expect": ""})
            elif isinstance(x, dict):
                out.append({"n": i + 1, "goal": str(x.get("goal") or x.get("task") or "").strip(),
                            "tool": str(x.get("tool") or "none"), "expect": str(x.get("expect") or "")})
        return [x for x in out if x["goal"]] or None

    def _from_obj(o):
        """对象裹数组：在 dict 里找第一个「看着像步骤表」的 list。"""
        if not isinstance(o, dict):
            return None
        for key in ("steps", "tasks", "plan", "items", "subtasks", "list"):
            got = _clean(o.get(key))
            if got:
                return got
        for v in o.values():
            if isinstance(v, list) and v and all(isinstance(x, (dict, str)) for x in v[:3]):
                got = _clean(v)
                if got:
                    return got
        return None

    try:
        whole = json.loads(s)
        got = _clean(whole) or _from_obj(whole)
        if got:
            return got
    except Exception:
        pass
    a, b = s.find("{"), s.rfind("}")
    if a >= 0 and b > a:
        try:
            got = _from_obj(json.loads(s[a:b + 1]))
            if got:
                return got
        except Exception:
            pass
    a, b = s.find("["), s.rfind("]")
    if a < 0 or b <= a:
        return None
    try:
        return _clean(json.loads(s[a:b + 1]))
    except Exception:
        return None


EXEC_SYS = (
    "你是一个执行器。用户会给你一个**已经拆好的单步子任务**，你只做这一步，不要扩展、"
    "不要顺手做别的。回答控制在 120 字以内，直接给结果。"
)


def run_plan(steps: list[dict], need: str = "", max_tokens: int = 192) -> dict:
    """逐步交给本机小模型执行。每步的上下文只有这一步 + 原需求，不带整段历史。"""
    from app import ai_local
    cfg = _load()
    ex = cfg.get("executor") or {}
    use_model = ex.get("model") or ""
    st = ai_local.status()
    if not st.get("enabled") or st.get("runtime") == "missing":
        return {"ok": False, "error": "executor_unavailable",
                "detail": "本机模型没开或没装 llama-cpp-python（runtime=%s，enabled=%s）"
                          % (st.get("runtime"), st.get("enabled")), "steps": []}
    out, t0 = [], time.time()
    warn = ""
    asked = use_model
    # 没指定就用钉死的默认：不跟会话 pin 的 LoRA 走
    if not use_model:
        use_model = default_executor()
    if use_model:
        try:
            names = {m.get("name") for m in ai_local.list_models()}
            if use_model not in names:
                fallback = default_executor()
                warn = "指定的执行权重 %s 不在本机清单里，已退回默认权重 %s" % (
                    use_model, fallback or "（本机无基础权重）")
                use_model = fallback
        except Exception:
            use_model = ""
    used = ""
    for s in steps:
        msg = [{"role": "system", "content": EXEC_SYS},
               {"role": "user", "content": "总需求：%s\n这一步：%s\n验收：%s"
                % (need or "-", s.get("goal"), s.get("expect") or "-")}]
        text, info = ai_local.chat(msg, max_tokens=int(max_tokens), temperature=0.2,
                                   model=use_model)
        used = used or (info.get("model") or "")
        out.append({"n": s.get("n"), "goal": s.get("goal"),
                    "out": (text or "").strip()[:400],
                    "ok": bool(info.get("ok")), "ms": info.get("elapsed_ms"),
                    "error": info.get("error") or ""})
    okn = sum(1 for x in out if x["ok"])
    # model 报的是**真正加载起来的那一个**（info 里的），不是「我想用的那个」
    return {"ok": okn > 0, "steps": out, "done": okn, "total": len(out),
            "model": used or st.get("model"), "asked": asked or "",
            "ms": int((time.time() - t0) * 1000),
            "degraded": okn < len(out), "warn": warn}


def do(need: str, ctx: str = "") -> dict:
    """一条链：拆 → 执行。任一环失败都如实返回，不拼一个「看起来成功」的结果。"""
    sp = split(need, ctx)
    if not sp.get("ok"):
        return {"ok": False, "stage": "split", **{k: v for k, v in sp.items() if k != "ok"}}
    rp = run_plan(sp["steps"], need)
    return {"ok": bool(rp.get("ok")), "stage": "run" if rp.get("ok") else "execute",
            "plan": sp["steps"], "raw": sp.get("raw"), "split_ms": sp.get("ms"),
            "run": rp, "error": rp.get("error")}
