# -*- coding: utf-8 -*-
"""R174c：工作台主页默认指向新建的 /hud/site.html（对外主页）。

原来的 /static/app.html 需要登录，预览里是一张登录表单 —— 当作「别人访问看到的页面」
并不合适。site.html 是真正的着陆页：品牌、能力、入口、只读节点状态。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.db import get_conn  # noqa: E402

URL = "/hud/site.html"

with get_conn() as c:
    c.execute("UPDATE wb_site_home SET mode='local', url=?, updated_at=datetime('now') WHERE id=1", (URL,))
    c.commit()
    print(dict(c.execute("SELECT mode, url, updated_at FROM wb_site_home WHERE id=1").fetchone()))
