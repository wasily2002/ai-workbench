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
import re

from fastapi import APIRouter
from pydantic import BaseModel

from app import model3d

router = APIRouter()
logger = logging.getLogger("workbench.model3d")


class ComposeIn(BaseModel):
    prompt: str = ""
    model: dict | None = None
    # 默认不再等本地模型：GGUF 懒加载 + 推理要 4–10 s，交互上等于卡死。
    # 只有规则编译器连构件都认不出来时才去问它，且带硬超时。
    llm: bool = False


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


def _llm_intent(prompt: str, timeout: float = 8.0) -> dict | None:
    """本地 GGUF 解析意图。任何异常/超时都返回 None，调用方回落规则解析。

    必须带超时：llama.cpp 首次要加载权重（~2.4 s），1.5B 出一句还要 1.5–3 s，
    模型没装好时会一直卡在加载里——不能让一次对话建模挂在一个 HTTP 请求上。
    """
    try:
        from concurrent.futures import ThreadPoolExecutor
        from app import ai_local

        def _run():
            return ai_local.chat([{"role": "system", "content": _SYS},
                                  {"role": "user", "content": prompt}],
                                 max_tokens=160, temperature=0.1)

        with ThreadPoolExecutor(max_workers=1) as ex:
            raw = ex.submit(_run).result(timeout=timeout)
    except Exception as e:                     # 模型没装/超时/加载失败都不该让接口 500
        logger.info("model3d llm 不可用: %s", e)
        return None
    if not raw:
        return None
    m = re.search(r"\{[^{}]*\}", raw, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except Exception:
        return None
    if obj.get("kind") not in model3d.CATALOG:
        return None
    return obj


def _from_intent(obj: dict):
    """把 LLM 的意图对象编译成模型：几何仍走 CATALOG，尺寸/材质只做数值搬运。"""
    kind = obj["kind"]
    spec = model3d.CATALOG[kind]
    text = ""
    dims = obj.get("dims") or {}
    for k in ("h", "w", "d"):
        if isinstance(dims.get(k), (int, float)) and 0.01 <= float(dims[k]) <= 500:
            text += " %s%sm" % ({"h": "高", "w": "宽", "d": "长"}[k], float(dims[k]))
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
        return {"ok": True, "model": model, "reply": reply, "source": src,
                "bb": model3d._bbox(model["parts"])}

    # 顺序定死：**先规则、秒回**；只有规则连构件都没认出来（占位体块）才去问本地模型。
    # 反过来（先问 LLM）在 1.5B 上是 4–10 s 的等待，交互上等于卡死。
    model, reply = model3d.compose(prompt)
    model = model3d.normalize(model)
    source = "rules"
    if model.get("kind") == "block" and body.llm:
        intent = _llm_intent(prompt, timeout=6.0)
        if intent:
            try:
                model = model3d.normalize(_from_intent(intent))
                reply = model3d._reply(model, prompt)
                source = "llm"
            except Exception:
                pass
    return {"ok": True, "model": model, "reply": reply, "source": source,
            "bb": model3d._bbox(model["parts"])}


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
