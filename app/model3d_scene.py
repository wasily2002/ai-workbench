# -*- coding: utf-8 -*-
"""R192：一组东西（场景）+ 真实世界的尺寸容差。

用户原话拆成两件事：
1. 「模型也可以和真实世界一样组合起来」—— 一句话不是只出一件，而是出一**组**
   （咖啡座 = 桌 + 4 椅 + 花盆），并且各自有相对位置与朝向。
2. 「尺寸不对不能凑合，但真实世界因为密度延展性不同可以有伸缩性，类似挤压进去」
   —— 件与件干涉时不许硬塞，除非干涉量落在两种材料的**压缩容差**之内
   （布面 8%、橡胶 12%、木 1.5%、钢 0.4%、石 0.4%、玻璃 0）。这就是过盈/软接触。

设计取舍：
- 布局用确定性算法（大件成行、小件围第一件），不用 LLM 排位置 —— 排位置要可复现、可校验。
- 校验只做 AABB + 容差：这个精度足够判"椅背压着桌沿 3 cm 算挤进去"，
  精确贴合要真 CAD 内核，不是这一步的事。
"""
from __future__ import annotations

import math
import re

from app import model3d as M

# 各材料的**压缩容差**（占自身该轴尺寸的比例）。含义：被挤进去多少还算合理。
# 这几个数是按常见工程/生活经验取的量级，不是标准值：
#   布/绒/皮 —— 坐垫、椅背海绵本来就能压 1/12；
#   橡胶 —— 12%，密封条、轮胎就是靠这个；
#   木 —— 1.5%，木材顺纹可让一点，横纹几乎不让；
#   钢/铝 0.4%（装配公差 + 倒角），石材 0.4%（磨边），玻璃 0（硬碰硬会碎）。
COMPRESS = {
    "fabric": 0.080, "rubber": 0.120, "plastic": 0.030, "paint": 0.010,
    "wood": 0.015, "metal": 0.004, "stone": 0.004, "glass": 0.0,
    "leaf": 0.100, "emit": 0.0,
}

# 一句话里的「一组」：名称 + 由哪几件组成（数量可被"2 桌 4 椅"覆盖）
PRESETS = [
    (r"咖啡座|露天咖啡|咖啡角|户外咖啡|咖啡厅外摆", "街边咖啡座",
     [("table", 1), ("chair", 4), ("planter", 1)]),
    (r"野餐|野餐桌", "野餐位", [("table", 1), ("bench", 2), ("planter", 1)]),
    (r"街角小景|小景|一角|休息角|驿站", "街角休息角",
     [("table", 1), ("chair", 2), ("tree", 1), ("planter", 2)]),
    (r"庭院|花园|小花园|院子", "庭院一角", [("tree", 2), ("bench", 1), ("planter", 2)]),
    (r"露台|阳台", "露台", [("table", 1), ("chair", 2), ("planter", 1)]),
    (r"办公位|工位|办公角", "办公位", [("desk", 1), ("chair", 1), ("shelf", 1)]),
    (r"客厅|会客", "会客区", [("sofa", 1), ("table", 1), ("floorlamp", 1)]),
]

# 小件：围着大件摆，不单独成行
_SMALL = {"chair", "stool", "planter", "cup", "vase", "lamp", "floorlamp"}

_GAP = 0.35                                    # 通行/伸手净空（米）

_CN = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6,
       "七": 7, "八": 8, "九": 9, "十": 10}


def _count_near(text: str, kind: str, default: int) -> int:
    """「2 张桌子」「四把椅子」→ 数量。认不出就用 preset 的默认值。"""
    names = M.CATALOG[kind]["names"] if kind in M.CATALOG else []
    for nm in sorted(names, key=lambda s: -len(s)):
        i = text.find(nm)
        if i < 0:
            continue
        head = text[max(0, i - 4):i]
        m = re.search(r"(\d+)\s*(?:张|把|个|件|台|只|棵|盆|盏|座|条|排)?\s*$", head)
        if m:
            return max(1, min(12, int(m.group(1))))
        for cn, n in _CN.items():
            if head.endswith(cn) or head.endswith(cn + " "):
                return max(1, min(12, n))
    return max(1, min(12, default))


def _dims(model):
    bb = M._bbox(model["parts"])
    s = model["xf"]["s"]
    return (round(bb["w"] * s[0], 3), round(bb["h"] * s[1], 3), round(bb["d"] * s[2], 3))


def _mat_of(model):
    """该件的主材质：按体积挑最大的那件构件的材质。容差要按"真实接触的那块料"算。"""
    best, best_v, mat = -1.0, -1.0, "wood"
    for q in model["parts"]:
        d = q.get("d")
        if not isinstance(d, list) or not d:
            continue
        v = d[0] * (d[1] if len(d) > 1 else 1.0) * (d[2] if q["t"] == "box" and len(d) > 2 else 1.0)
        if v > best_v:
            best_v, mat = v, q.get("m") or "wood"
    _ = best
    return mat


def _fits(it, dx, dz, placed, gap):
    for o in placed:
        if (abs(dx - o["at"]["dx"]) < (it["w"] + o["w"]) / 2.0 + gap and
                abs(dz - o["at"]["dz"]) < (it["d"] + o["d"]) / 2.0 + gap):
            return False
    return True


def _layout(items):
    """大件沿 x 成行；小件围桌子摆，且**按负载平摊**（2 桌 4 椅 → 每桌 2 把），
    每个候选位都过一遍 AABB 净空校验，放不下就换下一个位，绝不叠着摆。

    第一版是"所有椅子都围第一张桌"，结果第二张桌直接压在那把椅子上（实测相叠 46 cm）——
    位置必须由碰撞决定，不能由循环顺序决定。
    """
    bigs = [it for it in items if it["kind"] not in _SMALL]
    smalls = [it for it in items if it["kind"] in _SMALL]
    placed = []
    x = 0.0
    for it in bigs:
        it["at"] = {"dx": round(x + it["w"] / 2.0, 3), "dz": 0.0}
        it["ry"] = 0
        placed.append(it)
        x += it["w"] + _GAP

    hosts = list(bigs)
    load = {id(h): 0 for h in hosts}
    for it in smalls:
        cands = []
        for h in sorted(hosts, key=lambda z: load[id(z)]):
            hw, hd = h["w"] / 2.0, h["d"] / 2.0
            for ring in (0, 1, 2):
                g = _GAP + ring * 0.30
                cands += [
                    (h["at"]["dx"], h["at"]["dz"] + hd + g + it["d"] / 2.0, 180, h),   # 前
                    (h["at"]["dx"] + hw + g + it["w"] / 2.0, h["at"]["dz"], 270, h),   # 右
                    (h["at"]["dx"], h["at"]["dz"] - hd - g - it["d"] / 2.0, 0, h),     # 后
                    (h["at"]["dx"] - hw - g - it["w"] / 2.0, h["at"]["dz"], 90, h),    # 左
                ]
        for k in range(0, 8):                                  # 兜底：行尾往后排
            cands.append((x + it["w"] / 2.0 + k * (it["w"] + _GAP), 0.0, 0, None))
        for k in range(1, 6):                                  # 再兜底：另起一行
            cands.append((it["w"] / 2.0, -k * (it["d"] + _GAP), 0, None))

        pick = None
        for dx, dz, ry, h in cands:
            if _fits(it, dx, dz, placed, _GAP):
                pick = (dx, dz, ry, h)
                break
        if not pick:
            pick = (x + it["w"] / 2.0, -max(it["d"], 1.0) * 2.5, 0, None)
        it["at"] = {"dx": round(pick[0], 3), "dz": round(pick[1], 3)}
        it["ry"] = pick[2]
        if pick[3] is not None:
            load[id(pick[3])] += 1
        placed.append(it)
        x = max(x, it["at"]["dx"] + it["w"] / 2.0)
    return items


def check(items):
    """件与件干涉 + 材料容差 → 硬冲突不许落，软接触（挤压）放行。

    返回 issues 列表，每条：
      {a, b, overlap(米), allowed(米), kind: 'hard'|'soft', note}
    """
    issues = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = items[i], items[j]
            dx = abs(a["at"]["dx"] - b["at"]["dx"])
            dz = abs(a["at"]["dz"] - b["at"]["dz"])
            ox = (a["w"] + b["w"]) / 2.0 - dx
            oz = (a["d"] + b["d"]) / 2.0 - dz
            if ox <= 0 or oz <= 0:
                continue                            # 两个方向都没叠，就不碰
            ov = min(ox, oz)
            ax = "x" if ox <= oz else "z"
            span = min(a["w"] if ax == "x" else a["d"], b["w"] if ax == "x" else b["d"])
            ta = COMPRESS.get(a["mat"], 0.01)
            tb = COMPRESS.get(b["mat"], 0.01)
            allowed = round(span * (ta + tb), 4)
            soft = ov <= allowed + 1e-9
            note = ("%s 与 %s 相叠 %.1f cm；%s %.1f%% + %s %.1f%% 的压缩量只允许 %.1f cm"
                    % (a["label"], b["label"], ov * 100,
                       _mat_cn(a["mat"]), ta * 100, _mat_cn(b["mat"]), tb * 100, allowed * 100))
            issues.append({"a": a["label"], "b": b["label"], "overlap": round(ov, 4),
                           "allowed": allowed, "axis": ax, "kind": "soft" if soft else "hard",
                           "note": note})
    return issues


def _at_cn(a, b):
    dx = b["at"]["dx"] - a["at"]["dx"]
    dz = b["at"]["dz"] - a["at"]["dz"]
    if abs(dz) >= abs(dx):
        return "后侧" if dz > 0 else "前侧"
    return "右侧" if dx > 0 else "左侧"


_MC = {"wood": "实木", "metal": "金属", "glass": "玻璃", "fabric": "布面",
       "plastic": "塑料", "stone": "石材", "paint": "漆面", "rubber": "橡胶",
       "leaf": "枝叶", "emit": "灯罩"}


def _mat_cn(m):
    return _MC.get(m, m)


def _scene_of(prompt: str):
    """一句话 → 组成表 [(kind, 数量)] + 名称。没有可识别的多件组合就返回 None。"""
    text = prompt or ""
    for pat, name, comp in PRESETS:
        if re.search(pat, text):
            out = [(k, _count_near(text, k, n)) for k, n in comp]
            return name, out
    # 非 preset：扫「构件词 + 数量」，认出两种以上构件才算一组
    found = {}
    for k in M.CATALOG:
        for nm in sorted(M.CATALOG[k]["names"], key=lambda s: -len(s)):
            if nm in text:
                found[k] = max(found.get(k, 0), _count_near(text, k, 1))
                break
    if len(found) >= 2:
        return "组合", list(found.items())
    return None


def scene(prompt: str):
    """R192 主入口：一句中文 → 一组模型（含相对位置、朝向、校验）. 不成组时返回 None。"""
    got = _scene_of(prompt)
    if not got:
        return None
    name, comp = got
    items = []
    for kind, n in comp:
        if kind not in M.CATALOG:
            continue
        for _ in range(n):
            P = dict(M.CATALOG[kind]["d"])
            P["mat"] = M.CATALOG[kind]["mat"]
            res = M.CATALOG[kind]["build"](P)
            parts = res[0] if isinstance(res, tuple) else res
            model = {"rev": 1, "kind": kind, "name": M.CN_LABEL.get(kind, kind),
                     "parts": parts, "xf": {"s": [1, 1, 1], "ry": 0, "t": [0, 0, 0]},
                     "params": {k: v for k, v in P.items() if isinstance(v, (int, float, str))},
                     "notes": ""}
            w, h, d = _dims(model)
            items.append({"kind": kind, "label": M.CN_LABEL.get(kind, kind),
                          "model": model, "w": w, "h": h, "d": d,
                          "mat": _mat_of(model), "at": {"dx": 0.0, "dz": 0.0}, "ry": 0})
    if not items:
        return None
    _layout(items)
    issues = check(items)
    gw = max((it["at"]["dx"] + it["w"] / 2.0) for it in items) - min((it["at"]["dx"] - it["w"] / 2.0) for it in items)
    gd = max((it["at"]["dz"] + it["d"] / 2.0) for it in items) - min((it["at"]["dz"] - it["d"] / 2.0) for it in items)
    hard = [x for x in issues if x["kind"] == "hard"]
    soft = [x for x in issues if x["kind"] == "soft"]

    think = []
    think.append("听到的是「%s」——这是**一组**东西，不是单件。" % (prompt or "")[:40])
    think.append("先定这组是什么：%s。" % name)
    cnt = {}
    for it in items:
        cnt[it["label"]] = cnt.get(it["label"], 0) + 1
    think.append("要放的件：" + "、".join("%s ×%d" % (k, v) for k, v in cnt.items()) + "。")
    think.append("总占地 %.2f × %.2f m；大件成行、小件围着第一件摆，件间留 %.0f cm 通行净空。"
                 % (gw, gd, _GAP * 100))
    think.append("朝向按真实摆放算：椅子一律面朝桌子，椅背朝外。")
    for x in soft:
        think.append("尺寸校核（软）：%s → 落在材料压缩量之内，按**挤压进去**处理，不算错。" % x["note"])
    for x in hard:
        think.append("尺寸校核（硬）：%s → 超了，**不硬塞**。" % x["note"])
    if not issues:
        think.append("尺寸校核：件与件不干涉，全部合格。")

    return {
        "name": name,
        "items": items,
        "gross": {"w": round(gw, 2), "d": round(gd, 2)},
        "issues": issues,
        "ok": not hard,
        "think": think,
        "reply": ("这一组是「%s」：%s，总占地 %.2f × %.2f m。%s"
                  % (name, "、".join("%s ×%d" % (k, v) for k, v in cnt.items()), gw, gd,
                     "尺寸全部合格，可以直接放。"
                     if not hard else
                     "有 %d 处硬冲突（材料压缩量也不够），我不硬塞 —— 要么把间距拉开，要么把这件改小。"
                     % len(hard))),
    }


# ---------------------------------------------------------------- 天空（环境件）

# 天空不是能落地的实体：它只能改环境（太阳高度/云量/雾）。这是"非实体"的正确落地方式。
SKY = [
    (r"晴|蓝天|大太阳|日头", "晴朗", {"sunAlt": 58, "cloud": 0.15, "fog": 0.85}),
    (r"黄昏|傍晚|日落|夕阳|晚霞", "黄昏", {"sunAlt": 7, "sunAz": 262, "cloud": 0.45, "fog": 1.35}),
    (r"黎明|清晨|日出|早晨", "清晨", {"sunAlt": 10, "sunAz": 96, "cloud": 0.30, "fog": 1.55}),
    (r"夜|星|月|深夜", "夜晚", {"sunAlt": 1, "cloud": 0.08, "fog": 1.50}),
    (r"阴|多云|乌云|灰蒙", "阴天", {"sunAlt": 26, "cloud": 0.95, "fog": 1.60}),
    (r"雾|霾|烟", "有雾", {"sunAlt": 20, "cloud": 0.60, "fog": 2.20}),
]


def sky(prompt: str):
    """「傍晚的天空」「星空」→ 环境参数（太阳高度/方位/云量/雾）。

    不加"必须含天/光"这类前置门槛：「星空」「来点雾」都合法，门槛只会把它们挡掉。
    """
    text = prompt or ""
    for pat, name, env in SKY:
        if re.search(pat, text):
            think = ["听到的是「%s」——天空不是能落地的物体，改它只能改环境。" % text[:40],
                     "按「%s」这一档配环境：" % name +
                     "、".join("%s=%s" % ({"sunAlt": "太阳高度角(°)", "sunAz": "太阳方位角(°)",
                                          "cloud": "云量", "fog": "雾感"}[k], v)
                              for k, v in env.items()) + "。",
                     "只改这几项，不动城市和地面；说「撤销」可以退回上一档。"]
            return {"name": name, "env": env, "think": think,
                    "reply": "把天光调成「%s」：" % name +
                             "、".join("%s%s" % ({"sunAlt": "太阳高度 ", "sunAz": "方位 ",
                                                "cloud": "云量 ", "fog": "雾感 "}[k], v)
                                      for k, v in env.items()) + "。"}
    return None
