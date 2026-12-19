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
    assert "--window-position" not in src, "不要再写死窗口位置（会把窗口放回屏幕外）"
    assert "--kiosk" not in src
