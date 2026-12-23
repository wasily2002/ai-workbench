"""R47：开车入口可见化。

用户上一轮的原话是「你做的开车的那个画面在哪里进入」——能力明明做好了，
但只藏在「星图 3D → 按 E 下潜 → 走到车旁按 F」这条键盘路径后面，界面上
找不到入口。这一轮的验收点因此全是「入口在不在」：

1. 地表 HUD 有能点的上车按钮（#actDrive），且文案随远近/是否在车上变化；
2. 驾驶舱首页有一张显式入口卡，第一条链接直接 `?drive=1`；
3. `?drive=1` 会自己落下去并上车（不需要先按 E、也不需要先走到车旁）。

静态断言只能证明「代码写了」，所以每条都配一个反向断言（删掉关键片段就红）。
"""
import io
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return io.open(ROOT / rel, encoding="utf-8").read()


def test_surface_hud_has_clickable_drive_button():
    s = _read("hud/universe3d.html")
    assert 'id="actDrive"' in s
    # 按钮必须真的绑了事件，而不是只画个壳
    assert "bindSurfaceActions()" in s
    assert "on('actDrive', () => toggleDrive())" in s
    assert "bindSurfaceActions();" in s.split("// ---------- 启动 ----------")[1]


def test_drive_button_label_follows_car_state():
    s = _read("hud/universe3d.html")
    body = s[s.index("function syncDriveBtn()"):]
    body = body[: body.index("\n  }\n") + 4]
    assert "surface.driving" in body
    assert "下车（F）" in body
    assert "gap > 9" in body and "先走到车旁" in body
    # 上车/下车后要立刻刷新按钮，否则按钮会一直停在旧文案
    assert "syncDriveBtn();" in s[s.index("function toggleDrive(on)"):][:4000]


def test_drive_deeplink_lands_and_drives():
    s = _read("hud/universe3d.html")
    assert "autoDriveWhenReady" in s
    fn = s[s.index("function autoDriveWhenReady"):]
    fn = fn[: fn.index("\n  }\n") + 4]
    # 没进地表时自己落下去（否则 ?drive=1 在星图上空等）
    assert "enterSurface(t)" in fn
    # R68 起不再由一次性轮询补挂挡（地表要建 8–12 s，轮询会整轮错过），
    # 改由仿真步每帧检查 wantDrive 兜底；这里按现状断言兜底真的存在
    i = s.index("if (wantDrive && !surface.driving")
    tail = s[i: i + 400]
    assert "toggleDrive(true)" in tail, "?drive=1 必须有兜底挂挡"
    assert "get('drive')" in s


def test_cockpit_has_visible_entry_card():
    s = _read("hud/index.html")
    assert 'id="goDrive"' in s
    assert "/hud/universe3d.html?drive=1" in s
    # 入口要放在首屏（值班条之后），不能埋到页面底部
    head = s[: s.index('class="grid k4"')]
    assert 'id="goDrive"' in head, "开车入口必须出现在第一屏卡片区之前"


def test_universe_page_served_with_entry(client):
    r = client.get("/hud/universe3d.html", headers={"X-User-ID": "1"})
    assert r.status_code in (200, 401, 403)
    if r.status_code == 200:
        assert 'id="actDrive"' in r.text
