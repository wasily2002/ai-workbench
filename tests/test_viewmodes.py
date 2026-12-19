"""P3：ViewMode 抽象回归（文件契约 + JS 语法 + 页面接线）。"""
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VM_DIR = os.path.join(ROOT, "hud", "js", "viewmodes")
MODES = ["fps", "third", "topdown", "vr"]
IFACE = ["enter", "update", "exit", "onInput"]


def test_viewmode_files_exist():
    for m in MODES:
        assert os.path.exists(os.path.join(VM_DIR, f"{m}.js")), m
    for f in ("index.js", "input.js"):
        assert os.path.exists(os.path.join(VM_DIR, f)), f


def test_viewmode_interface_declared():
    for m in MODES:
        src = open(os.path.join(VM_DIR, f"{m}.js"), encoding="utf-8").read()
        for name in IFACE:
            assert name in src, f"{m}.js missing {name}"
    idx = open(os.path.join(VM_DIR, "index.js"), encoding="utf-8").read()
    assert "setMode" in idx and "InputState" in idx


def test_no_cdn_dependency():
    for root, _dirs, files in os.walk(os.path.join(ROOT, "hud")):
        for f in files:
            if not f.endswith((".js", ".html")):
                continue
            p = os.path.join(root, f)
            src = open(p, encoding="utf-8", errors="replace").read()
            assert "cdn.jsdelivr.net" not in src and "unpkg.com" not in src, p


def test_planet_wires_viewmodes():
    src = open(os.path.join(ROOT, "hud", "planet.html"), encoding="utf-8").read()
    assert "ViewModeManager" in src
    assert "viewmodes/index.js" in src
    assert "?mode=" in src or "get('mode')" in src


@pytest.mark.skipif(not shutil.which("node"), reason="node 不在 PATH")
@pytest.mark.parametrize("rel", [
    "hud/js/viewmodes/index.js", "hud/js/viewmodes/input.js",
    "hud/js/viewmodes/fps.js", "hud/js/viewmodes/third.js",
    "hud/js/viewmodes/topdown.js", "hud/js/viewmodes/vr.js",
    "hud/js/planet/player.js", "hud/js/planet/scene.js",
    "hud/js/plugin-sandbox.js",
])
def test_js_syntax(rel, tmp_path):
    src = os.path.join(ROOT, rel)
    dst = tmp_path / "m.mjs"
    shutil.copyfile(src, dst)
    r = subprocess.run(["node", "--check", str(dst)], capture_output=True)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")

def test_wasd_axis_wired():
    """WASD 回归：外部输入接管后，planet 必须把 InputState.axis() 传给 updateBody。"""
    planet = open(os.path.join(ROOT, "hud", "planet.html"), encoding="utf-8").read()
    assert "vm.input.axis()" in planet, "planet.html 没有把 axis 传给 updateBody"
    player = open(os.path.join(ROOT, "hud", "js", "planet", "player.js"), encoding="utf-8").read()
    assert "updateBody(dt, buildings, axis)" in player
    assert "ext.x" in player and "ext.y" in player
    inp = open(os.path.join(VM_DIR, "input.js"), encoding="utf-8").read()
    for key in ("KeyW", "KeyA", "KeyS", "KeyD"):
        assert key in inp, key

def test_universe_fly_and_turn():
    """星图回归：可以一边飞一边转弯 —— 视角随机头旋转 + 速度矢量向机头收敛。"""
    src = open(os.path.join(ROOT, "hud", "universe.html"), encoding="utf-8").read()
    assert "cam.rot" in src, "星图相机缺少旋转量"
    assert "Math.cos(cam.rot)" in src, "worldToScreen 没有应用相机旋转"
    assert "angLerp(cam.rot" in src, "相机没有跟随飞船机头"
    assert "angLerp(va, ship.angle" in src, "速度矢量没有向机头收敛（会横滑）"
    assert "ship.angle += turning" in src, "A/D 没有驱动偏航"
