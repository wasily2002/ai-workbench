# -*- coding: utf-8 -*-
"""R146：属性归属评测 —— 页面里的手写规则 vs jieba 词性锚定，同一套期望表打分。

为什么要这张表：用户原话的诉求是「颜色/尺寸按分句归属」，R142 用字符启发式修过一轮，
但仍是「每件实体各自把整段 grep 一遍」。这里把两套实现放在同一批句子上量分，
赢的一方才值得接进页面。

    & .venv\\Scripts\\python.exe scripts\\spirit_span_eval.py

产出：
- 逐句打印两边结果与失分点；
- 汇总 `RULE x/N`、`SPAN y/N`；
- 成功标志 `RESULT SPAN-EVAL rule=x span=y`。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path as _P

sys.path.insert(0, str(_P(__file__).resolve().parents[1]))
sys.path.insert(0, str(_P(__file__).resolve().parent))

from app import spirit_span  # noqa: E402
from wb_shot import login, wb_session  # noqa: E402

# 期望：每件实体要满足的字段（None 表示"这句没提，应该保持默认/空"）
CASES: list[tuple[str, list[dict]]] = [
    ("占地 30 米，高 40 米的楼",
     [{"cls": "bld", "h": 40, "w": 30, "color": None}]),
    ("一栋 30 米高的米白色楼",
     [{"cls": "bld", "h": 30, "color": "米白"}]),
    ("别人送我一辆蓝色的车，自己做一栋 40 米高的楼",
     [{"cls": "car", "color": "蓝", "from": "gift"},
      {"cls": "bld", "h": 40, "from": "self"}]),
    ("盖一栋楼，高 60 米，蓝色，再给我一辆红色的车",
     [{"cls": "bld", "h": 60, "color": "蓝"},
      {"cls": "car", "color": "红"}]),
    ("来一个 1.5 米的球，天蓝色的",
     [{"cls": "item", "size": 1.5, "color": "天蓝", "shape": "sphere"}]),
    ("放一个灰色的箱子和一个绿色的柱子，都是别人送的",
     [{"cls": "item", "color": "灰", "shape": "box", "from": "gift"},
      {"cls": "item", "color": "绿", "shape": "cyl", "from": "gift"}]),
    ("建一栋三层小楼",
     [{"cls": "bld", "floor": "三层"}]),
    ("别人送我一辆蓝色的车，一栋楼",
     [{"cls": "car", "color": "蓝", "from": "gift"},
      {"cls": "bld", "color": None}]),
]

PAGE_MAP = {"bld": "bld", "car": "car", "item": "item"}


def score_span(text: str, want: list[dict]) -> tuple[int, int, list[str]]:
    r = spirit_span.analyze(text)
    got = r["ents"]
    bad: list[str] = []
    if len(got) != len(want):
        bad.append(f"实体数 {len(got)} != {len(want)}")
    for i, w in enumerate(want):
        if i >= len(got):
            break
        g = got[i]
        if g["cls"] != w["cls"]:
            bad.append(f"#{i+1} 类别 {g['cls']}!={w['cls']}")
        for k, v in w.items():
            if k == "cls":
                continue
            gv = g.get(k)
            if v is None:
                if gv not in (None, "", 0):
                    bad.append(f"#{i+1} {k} 应为空，得到 {gv!r}")
            elif isinstance(v, (int, float)):
                if gv is None or abs(float(gv) - float(v)) > 0.01:
                    bad.append(f"#{i+1} {k} {gv!r}!={v}")
            else:
                if gv != v:
                    bad.append(f"#{i+1} {k} {gv!r}!={v!r}")
    return (len(want) - len(bad)) if not bad else 0, len(want), bad


def _pair_by_cls(got: list, want: list[dict]) -> list[tuple[dict | None, dict]]:
    """按类别配对，而不是按数组下标：页面 spParse 的输出顺序是固定的
    （物品→楼→车），跟句子里的语序无关；按下标比会把"顺序不同"误算成"属性错"。"""
    pool = list(got)
    pairs = []
    for w in want:
        hit = next((g for g in pool if (g.get("cls") or g.get("kind")) == w["cls"]), None)
        if hit is not None:
            pool.remove(hit)
        pairs.append((hit, w))
    return pairs


def score_rule(items: list[dict], want: list[dict]) -> tuple[int, int, list[str]]:
    """把页面 spParse 的输出折成同一套字段再比。

    注意 `__wbSpirit.parse` 给的是**扁平**结构（kind/color/cn/h/w/size/shape/from），
    而 `spParse` 内部 items 是 `value:{...}`；取证走的是扁平那个口子（R142 加的自检口）。
    """
    bad: list[str] = []
    got_idx = [it for it in items if it.get("kind") in PAGE_MAP]
    if len(got_idx) != len(want):
        bad.append(f"实体数 {len(got_idx)} != {len(want)}")
    for it, w in _pair_by_cls(got_idx, want):
        if it is None:
            bad.append(f"{w['cls']} 没解析出来")
            continue
        if "h" in w and (it.get("h") or 0) != w["h"]:
            bad.append(f"{w['cls']} h {it.get('h')}!={w['h']}")
        if "w" in w and (it.get("w") or 0) != w["w"]:
            bad.append(f"{w['cls']} w {it.get('w')}!={w['w']}")
        if "size" in w and abs(float(it.get("size") or 0) - w["size"]) > 0.01:
            bad.append(f"{w['cls']} size {it.get('size')}!={w['size']}")
        if "shape" in w and (it.get("shape") or "") != w["shape"]:
            bad.append(f"{w['cls']} shape {it.get('shape')}!={w['shape']}")
        if "from" in w and (it.get("from") or "") != w["from"]:
            bad.append(f"{w['cls']} from {it.get('from')}!={w['from']}")
        if "color" in w:
            cn = it.get("cn")
            if w["color"] is None:
                if cn not in (None, "", "灰"):
                    bad.append(f"{w['cls']} 颜色应为空，得到 {cn}")
            elif cn != w["color"]:
                bad.append(f"{w['cls']} 颜色 {cn}!={w['color']}")
    return (0 if bad else len(want)), len(want), bad


def main() -> int:
    rule_ok = rule_total = span_ok = span_total = 0
    detail = []

    # ---- 1) 锚定实现（纯本地，秒级）
    for text, want in CASES:
        s, n, bad = score_span(text, want)
        span_ok += s
        span_total += n
        detail.append(("span", text, s, n, bad))

    # ---- 2) 页面规则（Playwright 取真值）
    tok = login()
    with wb_session(width=1280, height=800, tag="r146-eval") as s:
        s.goto_world(tier="high", token=tok, land=True)
        for text, want in CASES:
            items = s.js("(() => JSON.stringify(window.__wbSpirit.parse(%s)))()"
                         % json.dumps(text, ensure_ascii=False))
            try:
                arr = json.loads(items)
            except Exception:
                arr = []
            sc, n, bad = score_rule(arr, want)
            rule_ok += sc
            rule_total += n
            detail.append(("rule", text, sc, n, bad))

    for who, text, s, n, bad in detail:
        flag = "OK " if s == n else "BAD"
        print(f"{flag} [{who:4s}] {s}/{n} {text}")
        for b in bad:
            print("        -", b)
    print(f"RULE {rule_ok}/{rule_total}  SPAN {span_ok}/{span_total}")
    print(f"RESULT SPAN-EVAL rule={rule_ok}/{rule_total} span={span_ok}/{span_total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
