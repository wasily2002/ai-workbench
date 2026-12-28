# -*- coding: utf-8 -*-
"""清掉 R194 自检写进去的测试数据，并把 router 版本恢复成自检前的状态。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.db import get_conn          # noqa: E402
from app import ai_kernel            # noqa: E402

with get_conn() as c:
    rows = c.execute("SELECT id,kind,status FROM self_upgrade").fetchall()
    print("self_upgrade before:", [dict(r) for r in rows])
    c.execute("DELETE FROM self_upgrade")
    c.execute("DELETE FROM settings WHERE key LIKE 'selfup.%'")
    vers = c.execute("SELECT id,active,note FROM ai_kernel_versions WHERE kind='router' ORDER BY id").fetchall()
    print("versions:", [dict(v) for v in vers])
    # 自检新建的版本 note 以「自升级 #」开头；全部删掉，只留自检前那版 active
    c.execute("DELETE FROM ai_kernel_versions WHERE kind='router' AND note LIKE '自升级 #%'")
    left = c.execute("SELECT id,active,note FROM ai_kernel_versions WHERE kind='router' ORDER BY id").fetchall()
    print("versions after:", [dict(v) for v in left])
    c.commit()

ai_kernel._HINT_CACHE.update({"at": 0.0, "map": {}})
print("hints:", ai_kernel.kw_hints())
print("RESULT R194-CLEAN-OK")
