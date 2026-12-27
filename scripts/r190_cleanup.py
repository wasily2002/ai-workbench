# -*- coding: utf-8 -*-
"""R190 清理：把取证时放进世界的测试模型拆掉。

为什么必须清：这批取证是用**真实登录态**在**真实世界**里跑的，模型件会跟着
SP.delta 一起推到服务端（/api/worlds/{id}/delta），留在用户的世界里就是垃圾。
只拆 shape='model' 的那些，且只在它正好是最后一件时动手（spDel('item') 是"删最后一件"）。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wb_shot import login, wb_session  # noqa: E402


def main() -> int:
    tok = login()
    with wb_session(width=1280, height=800, tag="r190-clean") as s:
        s.goto_world(tier="high", token=tok)
        s.wait("() => typeof window.__wbSpirit === 'object'", timeout_ms=90000)
        total = 0
        for _ in range(8):
            n = s.js("() => (window.__wbSpirit.items() || []).filter(i => i && i.shape === 'model').length")
            if not int(n or 0):
                break
            last_is_model = s.js("""() => { const a = window.__wbSpirit.items() || [];
              return !!(a.length && a[a.length - 1] && a[a.length - 1].shape === 'model'); }""")
            if not last_is_model:
                print("模型件不在末尾，无法用「拆掉」安全移除，停下（剩 %s 件）" % n)
                break
            s.js("() => window.__wbSpirit.handle('拆掉')")
            time.sleep(1.2)
            total += 1
        left = s.js("() => (window.__wbSpirit.items() || []).filter(i => i && i.shape === 'model').length")
        print("拆掉 %d 件，剩余模型件 %s" % (total, left))
        s.page.wait_for_timeout(2500)   # 等增量推到服务端
        print("RESULT R190-CLEAN-OK" if int(left or 0) == 0 else "RESULT R190-CLEAN-LEFT")
        return 0 if int(left or 0) == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
