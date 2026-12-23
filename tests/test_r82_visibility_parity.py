"""R82：前后端几何门的口径一致性守卫。

前端 `hud/visibility.js` 是 `app/visibility.py` 的镜像（渲染循环不能每帧问后端）。
两边靠 `eval/fixtures/visibility_golden.json` 对齐：本文件保证「向量 == 当前后端输出」，
`tests/js/visibility.test.mjs` 保证「前端 JS == 向量」。任一侧改数学都会红。
"""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from app import visibility as v  # noqa: E402
import r82_visibility_golden as gen  # noqa: E402

FIXTURE = os.path.join(ROOT, "eval", "fixtures", "visibility_golden.json")
JS = os.path.join(ROOT, "hud", "visibility.js")


def _load():
    with open(FIXTURE, encoding="utf-8") as f:
        return json.load(f)


def test_fixture_exists():
    assert os.path.exists(FIXTURE), "缺少金标准向量，跑 scripts/r82_visibility_golden.py --write"
    assert os.path.exists(JS), "缺少前端镜像 hud/visibility.js"


def test_fixture_matches_python_now():
    rows = _load()
    live = gen.build()
    assert [r["name"] for r in rows] == [r["name"] for r in live]
    for got, want in zip(rows, live):
        assert got["expect"]["visible"] == want["expect"]["visible"], got["name"]
        assert got["expect"]["reason"] == want["expect"]["reason"], got["name"]
        if want["expect"]["distance"] is None:
            assert got["expect"]["distance"] is None, got["name"]
        else:
            assert abs(got["expect"]["distance"] - want["expect"]["distance"]) < 1e-6, got["name"]


def test_fixture_covers_all_reasons():
    reasons = {r["expect"]["reason"] for r in _load()}
    # 四种拒绝原因至少各有一条，否则镜像可能悄悄退化
    for need in ("in_view", "out_of_frustum", "too_far", "occluded", "no_pose"):
        assert need in reasons, f"向量里缺 {need}"


def test_js_mirror_declares_same_codes():
    with open(JS, encoding="utf-8") as f:
        src = f.read()
    for code in ("in_view", "out_of_frustum", "occluded", "too_far", "no_pose", "no_camera"):
        assert code in src, f"前端镜像缺原因码 {code}"
    assert "DEFAULT_FAR = 5000" in src
    assert "DEFAULT_NEAR = 0.5" in src


def test_box_center_is_bottom_center():
    b = v.box_from({"pose": {"x": 1, "y": 2, "z": 3}, "size": {"w": 2, "h": 4, "d": 6}})
    assert (b.cx, b.cy, b.cz) == (1.0, 4.0, 3.0)


def test_no_camera_is_passthrough():
    r = v.check(None, {"pose": {"x": 0, "y": 0, "z": -10}}, [])
    assert r["visible"] is True and r["reason"] == "no_camera"
