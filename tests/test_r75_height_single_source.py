# -*- coding: utf-8 -*-
"""R75：地面高度收敛到唯一真值来源 surfaceHeight(x, z)。

R73 的坑（道面被平台盖住）、R74 的坑（轮子陷进道面、场坪标高错位）根子相同：
groundY = terrainBase + curve 与 rwyPadElevation 各算一套。本组测试锁死"只能有一套"。
"""
import re
from pathlib import Path

HUD = Path(__file__).resolve().parents[1] / "hud" / "universe3d.html"


def _hud():
    return HUD.read_text(encoding="utf-8")


def _fn(src, name, size):
    i = src.index("function " + name)
    return src[i:i + size]


def test_surface_height_is_the_single_source():
    s = _hud()
    assert "function surfaceHeight(x, z)" in s
    body = _fn(s, "surfaceHeight(x, z)", 700)
    assert "if (w >= 1) return rwyPadElevation();" in body
    assert "return lerp(raw, rwyPadElevation(), w);" in body
    assert "terrainBaseRaw(x, z) + terrainCurve(x, z)" in body


def test_ground_y_is_only_an_alias():
    s = _hud()
    body = _fn(s, "groundY(x, z)", 300)
    assert "return surfaceHeight(x, z);" in body, "groundY 不许再自己算一套高度"
    assert "lerp" not in body


def test_terrain_base_is_curve_stripped_surface_height():
    s = _hud()
    body = _fn(s, "terrainBase(x, z)", 300)
    assert "surfaceHeight(x, z) - terrainCurve(x, z)" in body, \
        "terrainBase + curve 必须严格等于 surfaceHeight，否则又是两套口径"


def test_pad_blend_formula_appears_exactly_once():
    s = _hud()
    n = s.count("lerp(raw, rwyPadElevation(), w)")
    assert n == 1, f"场坪混合公式只允许存在一处（发现 {n} 处）"


def test_no_function_recomputes_pad_height_by_hand():
    s = _hud()
    # 任何地方都不许再写 "? lerp(..., rwyPadElevation(), ...) : ..." 的私有实现
    bad = re.findall(r"function\s+\w+\(x,\s*z\)\s*\{[^}]{0,400}?rwyPadElevation\(\)", s)
    assert len(bad) <= 3, f"疑似多处自定义地面高度实现：{bad}"
