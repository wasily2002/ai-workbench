"""R264：左侧导航的分组标题（世界 / 沟通 / 创作 …）必须比它下面的菜单项更大、更亮。

这一条是用户明确改口定的，直接把 R259「标签比项小一号」的口径反过来。
数字从 nav.js 的 CSS 里真读出来比，不靠字符串存在性，改字号时会真的失败。
"""

import re
from pathlib import Path

import pytest

JS = (Path(__file__).resolve().parents[1] / "hud" / "nav.js").read_text(encoding="utf-8")


def _px(selector):
    """取某条规则里的 font-size（px）与 font-weight，规则不存在就直接失败。"""
    m = re.search(re.escape(selector) + r"\{([^}]*)\}", JS)
    assert m, f"nav.js 里找不到规则 {selector}"
    body = m.group(1).replace("\n", " ")
    size = re.search(r"font-size:\s*([\d.]+)px", body)
    assert size, f"{selector} 没写字号"
    weight = re.search(r"font-weight:\s*(\d+)", body)
    return float(size.group(1)), (int(weight.group(1)) if weight else 400)


def test_group_label_larger_than_items():
    label, label_w = _px("#hudNav .morebox>b")
    item, _ = _px("#hudNav .morebox a")
    assert label > item, f"分组标题 {label}px 不大于菜单项 {item}px（R264 要求更大）"
    # 大一号还要看得出来：至少差 2px，否则只是「碰巧大一点」
    assert label - item >= 2, f"只差 {label - item}px，看着还是一般大"
    assert label_w >= 600, "标题要加粗，不然只是字大一号、不像分类"


def test_group_label_brighter_than_items():
    """大字 + 更亮，才读得出来是「这一片的名字」。"""
    body_b = re.search(r"#hudNav \.morebox>b\{([^}]*)\}", JS).group(1)
    body_a = re.search(r"#hudNav \.morebox a\{([^}]*)\}", JS).group(1)
    cb = re.search(r"color:\s*#([0-9a-fA-F]{6})", body_b).group(1)
    ca = re.search(r"color:\s*#([0-9a-fA-F]{6})", body_a).group(1)
    lum = lambda h: sum(int(h[i:i + 2], 16) for i in (0, 2, 4))  # noqa: E731
    assert lum(cb) > lum(ca), f"标题色 #{cb} 不比项色 #{ca} 亮"


@pytest.mark.parametrize("name", ["世界", "沟通", "创作"])
def test_groups_still_present(name):
    """字号改了，分组本身不能被顺手删掉。"""
    assert f"'{name}'" in JS or f"\"{name}\"" in JS or f"'{name}'".replace("'", "") in JS
