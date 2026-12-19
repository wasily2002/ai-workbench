"""桌面启动器回归：窗口可缩放 + 几何记忆。"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")


def _read(name):
    with open(os.path.join(SCRIPTS, name), encoding="utf-8-sig") as f:
        return f.read()


def test_window_geometry_script_present():
    src = _read("window_geometry.ps1")
    # 可拖边缩放、可最大化
    assert "0x00040000" in src, "缺少 WS_THICKFRAME"
    assert "0x00010000" in src, "缺少 WS_MAXIMIZEBOX"
    assert "SetWindowPos" in src
    # 位置/大小记忆
    assert "window.json" in src
    assert "IsZoomed" in src


def test_launcher_uses_geometry_watcher():
    src = _read("launch.ps1")
    assert "window_geometry.ps1" in src, "启动器没有拉起几何守护"
    assert "window.json" in src, "启动器没有读取上次窗口几何"
    assert "--window-position" in src, "应把记住的位置交给 Chrome"
    # 尺寸不能写死：--window-size 必须是变量
    assert "--window-size=$w,$h" in src, "窗口尺寸不能硬编码"
    assert "--kiosk" not in src
