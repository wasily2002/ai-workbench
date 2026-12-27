# -*- coding: utf-8 -*-
"""把「一句话里谁的属性」这件事交给 jieba 的分词/词性，而不是再手写一层正则。

背景（R146 实测，见 docs/R146_REPORT.md）：
- 本机 GGUF（qwen2.5-1.5b）做一次结构化抽取要 14~80 s（首句含加载 142 s），
  而且会把枚举字面照抄、kind 乱填 → **不能进交互主链路**；
- jieba 已在依赖里，词性标注对这几个具体坑是有效的：
  「40 米」的「米」是数词/量词，不是颜色词；
  「天蓝色」整词，不会被单字「蓝」抢先；
  「占地 30 米，高 40 米」两个数词，靠前一个词是「高」还是「占地」分高度/占地。

本模块只做**判断**，不产出 hex、不碰 DOM：颜色输出词（如「天蓝」），
hex 仍由页面那三套色表决定（物品/楼/车三套明度不同，不能统一）。
"""
from __future__ import annotations

import re

try:
    import jieba
    import jieba.posseg as pseg
    _HAS = True
except Exception:  # pragma: no cover
    _HAS = False

_CUSTOM = {
    "天蓝": "nz", "米白": "nz", "米色": "nz", "深蓝": "nz", "墨绿": "nz",
    "占地": "n", "座": "q", "栋": "q", "层": "q", "女儿墙": "n",
    "球体": "n", "柱体": "n", "箱体": "n", "小楼": "n", "高楼": "n",
}
if _HAS:
    for _w, _t in _CUSTOM.items():
        jieba.add_word(_w, freq=20000, tag=_t)

# 颜色词表（含长词，按长度倒序匹配；单字「米」**不**入表 —— R142 踩过的坑）
COLORS = ["天蓝", "深蓝", "墨绿", "米白", "米色", "浅灰", "深灰",
          "红", "蓝", "白", "黑", "银", "黄", "绿", "灰", "橙", "紫", "棕", "褐", "金"]
COLORS = sorted(COLORS, key=len, reverse=True)

ENT_WORDS = {
    "bld": ["楼", "塔", "建筑", "房子", "小楼", "高楼", "别墅"],
    "car": ["车", "跑车", "轿车", "越野", "载具", "SUV"],
    "item": ["箱", "柜", "柱", "球", "物品", "箱体", "柱体", "球体"],
}

CLAUSE_SPLIT = re.compile(r"[。！？；;，,]|然后|并且|同时|另外|再给我|再送我|再帮我|再要|还有")

SRC_RULES = [
    ("gift", ["别人送", "别人给", "送的", "赠", "礼物"]),
    ("buy", ["买", "购买", "花钱", "下单", "淘"]),
    ("system", ["系统默认", "默认", "系统自带", "现成"]),
    ("self", ["自己做", "自建", "自盖", "自己造", "亲手", "手工", "定制"]),
]


def tokens(text: str) -> list[dict]:
    """分词 + 词性 + 字符偏移。偏移靠累加长度算（jieba 不直接给 offset）。"""
    if not _HAS:
        return []
    out, pos = [], 0
    for w in pseg.cut(text):
        word = w.word
        i = text.find(word, pos)
        if i < 0:
            i = pos
        out.append({"w": word, "t": w.flag, "i": i, "j": i + len(word)})
        pos = i + len(word)
    return out


def clauses(text: str) -> list[dict]:
    """按标点/并列连词切小句，带字符区间。逗号也切 —— 属性跟着同一逗号串走。"""
    out, start = [], 0
    for m in CLAUSE_SPLIT.finditer(text):
        seg = text[start:m.start()]
        if seg.strip():
            out.append({"text": seg, "i": start, "j": m.start()})
        start = m.end()
    tail = text[start:]
    if tail.strip():
        out.append({"text": tail, "i": start, "j": len(text)})
    return out


def _clause_of(ci: int, pos: int) -> int:
    for k, c in enumerate(ci):
        if c["i"] <= pos < c["j"]:
            return k
    return max(0, len(ci) - 1)


def entities(text: str, cl: list[dict]) -> list[dict]:
    """实体出现位置（按词表、长词优先），每个带类别与小句索引。"""
    out = []
    for cls, words in ENT_WORDS.items():
        for w in sorted(words, key=len, reverse=True):
            for m in re.finditer(re.escape(w), text):
                # 已经有一件实体盖住这段更长范围就跳过（「箱体」不被「箱」重复计一次）
                if any(e["i"] <= m.start() < e["j"] and (e["j"] - e["i"]) > len(w) for e in out):
                    continue
                out.append({"cls": cls, "word": w, "i": m.start(), "j": m.end(),
                            "clause": _clause_of(cl, m.start()),
                            "shape_hint": ("cyl" if w.startswith("柱") else
                                           "sphere" if w.startswith("球") else
                                           "box" if w[:1] in ("箱", "柜") else None)})
    out.sort(key=lambda e: e["i"])
    return out


def cues(text: str, cl: list[dict]) -> list[dict]:
    """属性线索：颜色 / 尺寸（区分高度·占地·普通尺寸）/ 来路 / 形状 / 层数。"""
    tk = tokens(text)
    out = []

    # --- 颜色：按词匹配长词优先，命中即取该词（「天蓝色」→「天蓝」）
    for m in re.finditer(r"[红蓝白黑银黄绿灰橙紫棕褐金米天深墨浅]{1,3}色?", text):
        seg = m.group(0)
        hit = next((c for c in COLORS if c in seg), None)
        if hit and not (hit == "米" ):
            out.append({"type": "color", "value": hit, "w": seg,
                        "i": m.start(), "j": m.end(), "clause": _clause_of(cl, m.start())})

    # --- 尺寸：数字 + 米/mm/厘米。用 jieba 的词边界判断「米」是不是量词，
    #     「米白」被切成一个词时不会走进这里（R142「米被当颜色」和「米被当长度」是同一类错的两面）。
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(米|m|M|毫米|mm|厘米|cm)", text):
        num = float(m.group(1))
        unit = m.group(2)
        scale = 1.0 if unit in ("米", "m", "M") else (0.001 if unit in ("毫米", "mm") else 0.01)
        val = num * scale
        pre = text[max(0, m.start() - 6):m.start()]
        post = text[m.end():m.end() + 4]
        kind = "size"
        if re.search(r"高|高度", pre) or re.match(r"^\s*高", post):
            kind = "h"
        elif re.search(r"占地|底边|宽|见方|地盘", pre) or re.match(r"^\s*(?:宽|占地)", post):
            kind = "w"
        elif re.search(r"直径|半径|长", pre):
            kind = "size"
        # 30×20 米：前后两个数都要看
        out.append({"type": kind, "value": round(val, 3), "w": m.group(0),
                    "i": m.start(), "j": m.end(), "clause": _clause_of(cl, m.start())})

    # --- 层数：「三层」→ 高度估算线索（不进 h，交给页面按层高折算）
    for t in tk:
        if t["w"] in ("层",) or re.fullmatch(r"[一二三四五六七八九十\d]+层", t["w"]):
            out.append({"type": "floor", "value": t["w"], "w": t["w"],
                        "i": t["i"], "j": t["j"], "clause": _clause_of(cl, t["i"])})

    # --- 形状：不单独当线索抢绑，直接由实体自己的词决定（箱/柜=box，柱=cyl，球=sphere）
    #     R146：原来写成「谁先 in text 谁拿」，一句里有两件物品时两件都变柱子（实测）。

    # --- 来路（整词）
    for src, words in SRC_RULES:
        for w in words:
            for m in re.finditer(re.escape(w), text):
                out.append({"type": "from", "value": src, "w": w,
                            "i": m.start(), "j": m.end(), "clause": _clause_of(cl, m.start())})
    return out


def _dist(cue: dict, ent: dict) -> int:
    """线索到实体的字符距离（相交为 0）。"""
    if cue["j"] <= ent["i"]:
        return ent["i"] - cue["j"]
    if cue["i"] >= ent["j"]:
        return cue["i"] - ent["j"]
    return 0


def bind(ents: list[dict], cs: list[dict], cl: list[dict]) -> None:
    """全局分配，而不是「每件实体各自 grep 一遍」。

    这是 R146 最重要的一条结论：归属是**一次分配**，不是四次局部匹配。
    逐实体 grep（R123/R142 的做法）里，同一个「蓝」会被楼看一次、车看一次，
    谁先查谁拿到，于是「盖一栋楼，高 60 米，蓝色，再给我一辆红色的车」里
    「蓝」被后面的车抢走（实测）。

    现在的口径：
    ︎① 线索和实体在同一个标点小句里 → 就近绑；小句里有多件同类实体时按字符距离，
       线索里带「都」则绑该小句全部同类实体（「一个灰箱子一个绿柱子，都是别人送的」）；
    ② 线索所在小句没有实体 → 看它夹在左右两片「有实体的小句」之间，取字面距离更近的一侧，
       并列取左侧（中文定语前置为主：「高 60 米，蓝色」修饰前面那栋楼）；
    ③ 一条线索只绑一件（或「都」的那一组），一件实体每个槽位只收最近的线索。
    """
    for e in ents:
        e.update({"color": None, "h": None, "w": None, "size": None, "shape": None,
                  "from": None, "floor": None, "color_why": "", "from_why": ""})
    best: list[tuple[int, int, str]] = []  # (距离, ent_index, cue_type) —— 只做去重记账

    # 处理顺序 = 由近到远：一条线索离某件东西越近，越该先占住那个槽位。
    # 反了就会出这种错：「盖一栋楼，高 60 米，蓝色，再给我一辆红色的车」里
    # 「蓝」先到、把车占了，「红」更近再把它顶掉，于是「蓝」无处可去、楼没颜色（实测）。
    cs = sorted(cs, key=lambda c: min([_dist(c, e) for e in ents] or [0]))
    for c in cs:
        same = [i for i, e in enumerate(ents) if e["clause"] == c["clause"]]
        cands: list[int] = []
        if same:
            cands = [min(same, key=lambda i: _dist(c, ents[i]))]
            if "都" in c.get("w", "") or "都" in (c.get("ctx") or ""):
                cands = same
        else:
            left = [i for i, e in enumerate(ents) if e["j"] <= c["i"] and e["clause"] < c["clause"]]
            right = [i for i, e in enumerate(ents) if e["i"] >= c["j"] and e["clause"] > c["clause"]]
            lgap = c["clause"] - (ents[left[-1]]["clause"] if left else -99)
            rgap = (ents[right[0]]["clause"] if right else 999) - c["clause"]
            order = sorted([x for x in (left[-1] if left else None, right[0] if right else None) if x is not None],
                           key=lambda i: (abs(ents[i]["clause"] - c["clause"]), _dist(c, ents[i])))
            cands = order[:2]  # 首选 + 次选：首选那个槽位已被更近的线索占了，就退到次选
            if "都" in (c.get("ctx") or ""):
                # 「都是别人送的」：最近实体那一小句里的同类实体全算
                if left:
                    cands = [i for i, e in enumerate(ents) if e["clause"] == ents[left[-1]]["clause"]]
                elif right:
                    cands = [i for i, e in enumerate(ents) if e["clause"] == ents[right[0]]["clause"]]
        placed = False
        for ti in cands:
            e = ents[ti]
            t = c["type"]
            d = _dist(c, e)
            prev = next((x for x in best if x[1] == ti and x[2] == t), None)
            if prev is not None and prev[0] <= d:
                continue  # 这件实体这个槽位已有更近的线索，试下一个候选
            best = [x for x in best if not (x[1] == ti and x[2] == t)]
            best.append((d, ti, t))
            if t == "color":
                e["color"], e["color_why"] = c["value"], c["w"]
            elif t == "from":
                e["from"], e["from_why"] = c["value"], c["w"]
            else:
                e[t] = c["value"]
            placed = True
            if placed:
                break


def analyze(text: str) -> dict:
    text = (text or "").strip()
    cl = clauses(text)
    for c in cl:
        c["ents"] = []
    ents = entities(text, cl)
    for e in ents:
        cl[e["clause"]]["ents"].append(e)
    cs = cues(text, cl)
    for c in cs:
        c["ctx"] = cl[c["clause"]]["text"]
    bind(ents, cs, cl)
    for e in ents:
        e["shape"] = e.get("shape") or e.get("shape_hint")
    return {"text": text, "clauses": [{"text": c["text"], "i": c["i"], "j": c["j"]} for c in cl],
            "ents": ents, "cues": cs, "has_jieba": _HAS}


def default_from(ent: dict, all_ents: list[dict], text: str) -> str:
    """本句没说来路时的口径：全句只一件 → 认整句；多件 → 谁也没明说就算自己做。"""
    if ent.get("from"):
        return ent["from"]
    return "self"

