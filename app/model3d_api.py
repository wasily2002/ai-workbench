"""对话式三维建模接口（R172）。

分工写死，别混：
- **本地小模型只做意图解析**：把「我要一张 1.6 米长的原木餐桌，两个」翻译成
  `{"kind":"table","dims":{"d":1.6},"mat":"wood","count":2}`，它不生成几何；
- **几何永远由 `model3d.CATALOG` 里的确定性构造函数产出**：同一句话永远出同一个形体，
  尺寸合法、坐标闭合、能被前端 100 行画出来。

这样 1.5B 的模型也能用：它只需要挑一个枚举值 + 抄几个数字，不需要写 JSON 嵌套。

接口
----
POST /api/model3d/compose  {prompt, model?, llm?} → {ok, model, reply, source, bb}
GET  /api/model3d/catalog                          → 可用构件清单（给前端做快捷短语）
POST /api/model3d/validate {model}                 → 规范化后的模型（前端导入外部模型时用）
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time

from fastapi import APIRouter
from pydantic import BaseModel

from app import model3d

router = APIRouter()
logger = logging.getLogger("workbench.model3d")


class ComposeIn(BaseModel):
    prompt: str = ""
    model: dict | None = None
    # 默认不再等本地模型：GGUF 懒加载 + 推理要 3–8 s，交互上等于卡死。
    # 只有规则编译器连构件都认不出来时才去问它，且带硬超时。
    llm: bool = False
    timeout: float = 12.0          # 首次含加载权重（实测 3.5 s），留足余量
    local_model: str = ""          # 指定权重名片段，空=用全局选中的


class ValidateIn(BaseModel):
    model: dict


_KIND_HINT = "、".join("%s=%s" % (v["names"][0], k) for k, v in model3d.CATALOG.items())

_SYS = (
    "你是三维建模的需求解析器。只输出一行 JSON，不要解释，不要代码块。\n"
    "字段：kind（构件类型，只能取下面枚举之一）、dims（尺寸对象，米，可含 h/w/d）、"
    "mat（wood/metal/glass/fabric/plastic/stone/paint 之一）、color（颜色中文词，可为空）、"
    "count（整数，默认 1）。\n"
    "构件枚举：%s\n"
    "示例输入：画一张一米六长的原木餐桌\n示例输出：{\"kind\":\"table\",\"dims\":{\"d\":1.6},\"mat\":\"wood\",\"color\":\"\",\"count\":1}"
    % _KIND_HINT
)


def _grab_json(text: str) -> str | None:
    """从一堆话里捞出第一个**完整的** JSON 对象。

    不能用 `re.search(r"\\{[^{}]*\\}")`：模型的输出是 `{"kind":"desk","dims":{"d":0.5},...}`，
    有嵌套大括号，正则会在第一个 `}` 处停下并捞到半截，然后 `json.loads` 失败、
    整条 AI 兜底静默失效（表现出来就是「AI 好像没起作用」）。
    这里按括号深度配平，并跳过字符串里的引号与转义。
    """
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None


_KIND_ALIAS = {
    "table": "table", "diningtable": "table", "desk": "desk", "chair": "chair",
    "stool": "stool", "sofa": "sofa", "couch": "sofa", "bed": "bed",
    "cabinet": "cabinet", "wardrobe": "cabinet", "shelf": "shelf", "bookshelf": "shelf",
    "lamp": "lamp", "floorlamp": "floorlamp", "vase": "vase", "cup": "cup",
    "mug": "cup", "stairs": "stairs", "staircase": "stairs", "arch": "arch",
    "railing": "railing", "house": "house", "tower": "tower", "robot": "robot",
    "car": "car", "planter": "planter", "flowerpot": "planter", "pot": "planter",
    "bench": "bench", "streetlamp": "streetlamp", "fountain": "fountain",
    "tent": "tent", "billboard": "billboard",
    # 中文直给也认
    "桌": "table", "餐桌": "table", "茶几": "table", "办公桌": "desk", "书桌": "desk",
    "椅": "chair", "椅子": "chair", "凳": "stool", "圆凳": "stool",
    "沙发": "sofa", "床": "bed", "柜": "cabinet", "柜子": "cabinet",
    "书架": "shelf", "台灯": "lamp", "落地灯": "floorlamp", "花瓶": "vase",
    "杯": "cup", "杯子": "cup", "楼梯": "stairs", "拱门": "arch", "栏杆": "railing",
    "房子": "house", "塔楼": "tower", "塔": "tower", "机器人": "robot", "小车": "car",
    "花盆": "planter", "长椅": "bench", "路灯": "streetlamp", "喷泉": "fountain",
    "帐篷": "tent", "广告牌": "billboard",
}

_EN_COLOR = {
    "white": "白", "black": "黑", "gray": "灰", "grey": "灰", "silver": "银",
    "red": "红", "orange": "橙", "yellow": "黄", "green": "绿", "blue": "蓝",
    "purple": "紫", "pink": "粉", "brown": "棕", "wood": "木", "beige": "米",
    "gold": "金", "navy": "深蓝", "cyan": "青", "teal": "青",
}


def _llm_intent(prompt: str, timeout: float = 8.0, want: str = "") -> tuple[dict | None, dict]:
    """本地 GGUF 解析意图。返回 (意图|None, 诊断信息)。

    任何异常/超时都返回 None，调用方回落规则解析。

    必须带超时：llama.cpp 首次要加载权重（实测 1.5B-q4 在 CPU 上 3.5 s），
    出一句还要 1.5–3 s，模型没装好时会一直卡在加载里——
    不能让一次对话建模挂在一个 HTTP 请求上。

    坑：`ai_local.chat()` 返回的是 `(文本, 运行信息)` 元组，不是字符串。
    早期版本直接对元组做正则，`TypeError: expected string or bytes-like object`，
    而这条路径默认关闭（前端 llm:false），所以一直没人发现。
    """
    info: dict = {"ok": False, "ms": 0, "err": ""}
    t0 = time.time()
    # 必须**点名用 GGUF**，不能跟着全局 pin 走：这台机器上 pin 可能指向
    # `lora:wb-sft-v2`（一个训练出来的适配器），它要经外部 runner 冷启动 + 生成，
    # 实测一句话 15–52 s，交互建模扛不住。GGUF 1.5B-q4 在 CPU 上 3.5 s 加载 + 2 s 出句。
    if not want:
        want = os.getenv("AI_M3D_MODEL", "1.5b")
    try:
        from concurrent.futures import ThreadPoolExecutor
        from app import ai_local

        def _run():
            return ai_local.chat([{"role": "system", "content": _SYS},
                                  {"role": "user", "content": prompt}],
                                 max_tokens=96, temperature=0.1, model=want)

        with ThreadPoolExecutor(max_workers=1) as ex:
            text, meta = ex.submit(_run).result(timeout=timeout)
    except Exception as e:                     # 模型没装/超时/加载失败都不该让接口 500
        logger.info("model3d llm 不可用: %s", e)
        info["err"] = "%s: %s" % (type(e).__name__, e)
        info["ms"] = int((time.time() - t0) * 1000)
        return None, info
    info["ms"] = int((time.time() - t0) * 1000)
    info["model"] = (meta or {}).get("model") or ""
    if not (meta or {}).get("ok"):
        info["err"] = (meta or {}).get("error") or "chat_failed"
        return None, info
    if not text:
        info["err"] = "empty"
        return None, info
    blob = _grab_json(text)
    if not blob:
        info["err"] = "no_json"
        info["raw"] = text[:160]
        return None, info
    try:
        obj = json.loads(blob)
    except Exception:
        info["err"] = "bad_json"
        info["raw"] = text[:160]
        return None, info
    if not isinstance(obj, dict):
        info["err"] = "not_object"
        return None, info
    raw_kind = str(obj.get("kind") or "").strip()
    kind = _KIND_ALIAS.get(raw_kind.lower()) or _KIND_ALIAS.get(raw_kind)
    if not kind:
        # 模型给了个我们不认识的词：如果规则层已经认出构件，交给规则层更稳
        info["err"] = "kind_not_in_catalog:%s" % (raw_kind or "None")
        info["raw"] = text[:160]
        return None, info
    obj["kind"] = kind
    c = str(obj.get("color") or "").strip().lower()
    if c in _EN_COLOR:
        obj["color"] = _EN_COLOR[c]
    info["ok"] = True
    return obj, info


def _from_intent(obj: dict):
    """把 LLM 的意图对象编译成模型：几何仍走 CATALOG，尺寸/材质只做数值搬运。"""
    kind = obj["kind"]
    spec = model3d.CATALOG[kind]
    text = ""
    dims = obj.get("dims") or {}
    base = spec["d"]
    for k in ("h", "w", "d"):
        v = dims.get(k)
        if not isinstance(v, (int, float)):
            continue
        v = float(v)
        # 1.5B 会给出「花盆 d=10 米」这种离谱数字。别信绝对值，只信量级：
        # 与构件默认尺寸差 3 倍以上就丢掉，让它回落到默认形体。
        ref = base.get(k) or (base.get("r", 0.5) * 2)
        if 0.28 * ref <= v <= 2.8 * ref:
            text += " %s%sm" % ({"h": "高", "w": "宽", "d": "长"}[k], v)
    if obj.get("mat") in model3d.MATS:
        text += " " + {"wood": "木", "metal": "金属", "glass": "玻璃", "fabric": "布",
                       "plastic": "塑料", "stone": "石", "paint": "漆"}.get(obj["mat"], "")
    if obj.get("color"):
        text += " %s色" % obj["color"]
    c = obj.get("count")
    if isinstance(c, int) and 1 < c <= 12:
        text += " %d个" % c
    text = model3d.CATALOG[kind]["names"][0] + text
    model, _ = model3d.compose(text)
    return model


@router.post("/api/model3d/compose")
def compose(body: ComposeIn):
    prompt = (body.prompt or "").strip()
    if not prompt and not body.model:
        return {"ok": False, "detail": "prompt 不能为空"}

    # 已有模型：优先走「修订」，因为「高一点」这种指令交给 LLM 反而容易跑偏
    if body.model:
        try:
            base = model3d.normalize(body.model)
        except ValueError as e:
            return {"ok": False, "detail": "模型非法: %s" % e}
        model, reply = model3d.revise(base, prompt)
        model = model3d.normalize(model)
        # revise 里遇到「画一个机器人」这种换对象的指令会重走 compose，这里如实标出来
        src = "revise" if model.get("kind") == base.get("kind") else "switch"
        llm_info = None
        # 规则没听懂（既不是修订词、也不是词表里的构件）时，才让本机模型判断
        # 「这是不是一个新对象」——否则用户手里有张桌子、说「边几」会被一直当成改尺寸。
        if src == "revise" and body.llm and "没听懂" in (reply or ""):
            intent, llm_info = _llm_intent(prompt, timeout=body.timeout, want=body.local_model)
            if intent and intent.get("kind") != base.get("kind"):
                try:
                    model = model3d.normalize(_from_intent(intent))
                    reply = model3d._reply(model, prompt)
                    src = "switch"
                except Exception as e:
                    llm_info["err"] = "compile_failed: %s" % e
        out = {"ok": True, "model": model, "reply": reply, "source": src,
               "bb": model3d._bbox(model["parts"])}
        if llm_info is not None:
            out["llm"] = llm_info
        return out

    # 顺序定死：**先规则、秒回**；只有规则连构件都没认出来（占位体块）才去问本地模型。
    # 反过来（先问 LLM）在 1.5B 上是 4–10 s 的等待，交互上等于卡死。
    model, reply = model3d.compose(prompt)
    model = model3d.normalize(model)
    source = "rules"
    llm_info = None
    if model.get("kind") == "block" and body.llm:
        intent, llm_info = _llm_intent(prompt, timeout=body.timeout, want=body.local_model)
        if intent:
            try:
                model = model3d.normalize(_from_intent(intent))
                reply = model3d._reply(model, prompt)
                source = "llm"
            except Exception as e:
                llm_info["err"] = "compile_failed: %s" % e
    out = {"ok": True, "model": model, "reply": reply, "source": source,
           "bb": model3d._bbox(model["parts"])}
    if llm_info is not None:
        out["llm"] = llm_info
    return out


_WARM_LOCK = threading.Lock()
_WARM = {"state": "idle", "ms": 0, "err": ""}


def _do_warm():
    global _WARM
    with _WARM_LOCK:
        _WARM = {"state": "loading", "ms": 0, "err": ""}
        t0 = time.time()
        try:
            from app import ai_local
            llm = ai_local._runner.ensure("")        # 只加载权重，不推理
            ok = llm is not None
            _WARM = {"state": "ready" if ok else "failed",
                     "ms": int((time.time() - t0) * 1000),
                     "err": "" if ok else (ai_local._runner.error or "load_failed")}
        except Exception as e:
            _WARM = {"state": "failed", "ms": int((time.time() - t0) * 1000),
                     "err": "%s: %s" % (type(e).__name__, e)}


@router.get("/api/model3d/engine")
def engine():
    """这台机器上「智能模式」的真实处境：运行时有没有、权重有没有、加载到哪一步。

    页面靠它决定「引擎」徽标是绿（可用）还是灰（只能用规则），
    而不是假装自己有 AI。
    """
    st = {"runtime": "missing", "enabled": False, "model": "", "models": 0,
          "loaded": False, "warm": _WARM, "error": ""}
    try:
        from app import ai_local
        s = ai_local.status()
        ms = [m for m in ai_local.find_models() if not m.get("vision")]
        st.update({"runtime": s.get("runtime"), "enabled": s.get("enabled"),
                   "model": s.get("model") or "", "models": len(ms),
                   "loaded": bool(s.get("loaded")), "error": s.get("error") or "",
                   "calls": s.get("calls"), "last_ms": s.get("last_ms")})
        st["usable"] = bool(st["runtime"] == "llama-cpp-python" and st["enabled"] and st["models"])
    except Exception as e:
        st["error"] = "%s: %s" % (type(e).__name__, e)
        st["usable"] = False
    st["warm"] = _WARM
    return st


@router.post("/api/model3d/warm")
def warm():
    """后台预热权重：第一句话不至于卡 3.5 s。重复调用不重复加载。"""
    if _WARM.get("state") == "loading":
        return {"ok": True, "state": "loading", "ms": _WARM.get("ms", 0)}
    try:
        from app import ai_local
        if ai_local._runner.llm is not None:
            _WARM["state"] = "ready"
            return {"ok": True, "state": "ready", "ms": 0}
    except Exception:
        pass
    threading.Thread(target=_do_warm, daemon=True).start()
    return {"ok": True, "state": "loading", "ms": 0}


@router.get("/api/model3d/catalog")
def catalog():
    out = []
    for k, v in model3d.CATALOG.items():
        out.append({"kind": k, "name": model3d.CN_LABEL.get(k, k),
                    "aliases": v["names"], "defaults": v["d"], "mat": v["mat"]})
    return {"ok": True, "count": len(out), "items": out,
            "mats": list(model3d.MATS.keys()), "colors": model3d.COLORS}


@router.post("/api/model3d/validate")
def validate(body: ValidateIn):
    try:
        m = model3d.normalize(body.model)
    except ValueError as e:
        return {"ok": False, "detail": str(e)}
    return {"ok": True, "model": m, "bb": model3d._bbox(m["parts"])}


# ---------------------------------------------------------------- R192：场景（一组）与天空

class SceneIn(BaseModel):
    prompt: str = ""


@router.post("/api/model3d/scene")
def scene(body: SceneIn):
    """一句话 → 一组模型（相对位置 + 朝向 + 尺寸容差校核）。

    `ok=False` 表示有硬冲突（材料压缩量也不够），前端**不许落位**，
    把 issues 原样念给用户 —— 这就是"尺寸不对不能凑合"。
    """
    from app import model3d_scene

    prompt = (body.prompt or "").strip()
    if not prompt:
        return {"ok": False, "detail": "prompt 不能为空"}
    try:
        sc = model3d_scene.scene(prompt)
    except Exception as e:                      # 场景解析不能把 500 抛给前端
        logger.info("model3d scene 失败: %s", e)
        return {"ok": False, "detail": "%s: %s" % (type(e).__name__, e)}
    if not sc:
        return {"ok": False, "detail": "这句话里没有可组合的两件以上东西"}
    # 逐件过 normalize：前端拿到的一定是合法模型
    for it in sc["items"]:
        it["model"] = model3d.normalize(it["model"])
    return {"ok": True, "scene": sc, "reply": sc["reply"],
            "compress": model3d_scene.COMPRESS}


@router.post("/api/model3d/sky")
def sky(body: SceneIn):
    """「傍晚的天空」「星空」→ 环境参数（太阳高度/方位/云量/雾）。天空不是实体，只能改环境。"""
    from app import model3d_scene

    prompt = (body.prompt or "").strip()
    sk = model3d_scene.sky(prompt) if prompt else None
    if not sk:
        return {"ok": False, "detail": "没听出要哪种天空（晴朗/黄昏/清晨/夜晚/阴天/有雾）"}
    return {"ok": True, "sky": sk, "reply": sk["reply"]}

