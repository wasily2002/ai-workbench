# -*- coding: utf-8 -*-
"""R197.1 补图：沙箱搬到 D 盘后，插件页的干净状态（沙箱空 + 位置行）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
from wb_shot import wb_session       # noqa: E402
from app import skill_sandbox as S  # noqa: E402
import shutil                        # noqa: E402

for p in list(S.BOX.glob("*")) if S.BOX.exists() else []:
    shutil.rmtree(p, ignore_errors=True)

with wb_session(width=1440, height=1000) as s:
    pg = s.page
    pg.goto("http://127.0.0.1:8013/hud/plugins.html", wait_until="domcontentloaded")
    pg.wait_for_timeout(2200)
    pg.locator("#mineCard").scroll_into_view_if_needed()
    pg.wait_for_timeout(600)
    s.shot("r197-d-box-on-d")
    print("box text:", (pg.inner_text("#boxList") or "").replace("\n", " | ")[:200])
