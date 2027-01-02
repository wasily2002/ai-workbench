"""R249 截图：文件管理器四屏（列表 / 多选右键 / 图标 / AI 计划 / 预览）。

用法：WB_BASE=http://127.0.0.1:8063 python scripts/r249_shot.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.wb_shot import BASE, wb_session  # noqa: E402

TAG = os.getenv("WB_TAG", "r249")


def main():
    # 本机开发实例不强制登录（与 R248 的页面取证一致），不造 login 依赖
    with wb_session(width=1500, height=1000, tag=TAG, gpu=False) as s:
        s.page.goto(BASE + "/hud/files.html", wait_until="domcontentloaded")
        s.wait("() => !!window.__fm && window.__fm.state().entries > 0", timeout_ms=30000)
        s.page.wait_for_timeout(400)
        s.shot("a-list")

        # 多选 3 行 + 右键菜单
        sel = s.js("""() => [...document.querySelectorAll('#view tr.row')].slice(0, 3).map(r => r.dataset.p)""")
        if sel:
            s.page.evaluate("""(rows) => {
              const S = rows; 
              rows.forEach(p => { const el = document.querySelector(`#view [data-p="${CSS.escape(p)}"]`);
                                  el && el.dispatchEvent(new MouseEvent('click', {bubbles:true, ctrlKey:true})); });
            }""", sel)
            s.page.wait_for_timeout(150)
            s.page.evaluate("""() => {
              const rows = [...document.querySelectorAll('#view tr.row.sel')];
              const el = rows[rows.length - 1]; if (!el) return;
              const r = el.getBoundingClientRect();
              el.dispatchEvent(new MouseEvent('contextmenu',
                {bubbles:true, clientX: r.left + r.width * 0.4, clientY: r.top + 12}));
            }""")
            s.page.wait_for_timeout(250)
            s.shot("b-multi-ctx")
            s.page.keyboard.press("Escape")

        # 图标视图
        s.js("() => { window.__fm.clearSel(); window.__fm.setView('grid'); }")
        s.page.wait_for_timeout(350)
        s.shot("c-grid")
        s.js("() => window.__fm.setView('list')")

        # AI 计划（不执行）
        s.page.fill("#aiInput", "把 下载 按类型整理")
        s.page.click("#btnAiPlan")
        s.wait("() => { const b = document.getElementById('planBox'); return b && !b.hidden }", timeout_ms=15000)
        s.page.wait_for_timeout(300)
        s.shot("d-ai-plan")
        s.page.click("#aiCancel")

        # 预览：双击一个文本文件
        s.page.evaluate("""() => {
          const rows = [...document.querySelectorAll('#view tr.row')];
          const t = rows.find(r => /客户清单\\.csv$/.test(r.dataset.p)) || rows.find(r => /\\.md$/.test(r.dataset.p));
          if (t) t.dispatchEvent(new MouseEvent('dblclick', {bubbles:true}));
        }""")
        s.wait("() => document.getElementById('modal').classList.contains('on')", timeout_ms=15000)
        s.page.wait_for_timeout(500)
        s.shot("e-preview")
        s.js("() => document.getElementById('modal').classList.remove('on')")

        # 添加服务器弹窗
        s.page.click("#btnAddConn")
        s.page.wait_for_timeout(300)
        s.shot("f-add-conn")
        s.js("() => document.getElementById('modal').classList.remove('on')")

        # 远程位置（真跑一个本机 FTP，见 r249_ftpd.py）——列远程目录 + 勾选待导入
        import subprocess
        ftpd = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(__file__), "r249_ftpd.py")],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            import time
            import urllib.request
            import json
            for _ in range(40):
                try:
                    api = urllib.request.urlopen(BASE + "/api/fm/conns", timeout=3)
                    api.read()
                    break
                except Exception:
                    time.sleep(0.25)
            body = json.dumps({"name": "老服务器 FTP", "proto": "ftp", "host": "127.0.0.1", "port": 2121,
                               "username": "wb", "secret": "wb-pass", "root_path": "/pub",
                               "passive": True}, ensure_ascii=False).encode()
            existing = json.loads(urllib.request.urlopen(BASE + "/api/fm/conns", timeout=5).read())
            if not any(c["host"] == "127.0.0.1" and int(c["port"]) == 2121 for c in existing["items"]):
                req = urllib.request.Request(BASE + "/api/fm/conns", data=body, method="POST",
                                             headers={"Content-Type": "application/json"})
                urllib.request.urlopen(req, timeout=10).read()
            s.page.reload(wait_until="domcontentloaded")
            s.wait("() => !!window.__fm", timeout_ms=20000)
            s.wait("() => document.querySelectorAll('#connBox [data-conn]').length > 0", timeout_ms=20000)
            s.page.click("#connBox [data-conn]")
            s.wait("() => document.querySelectorAll('#rList .ritem').length > 0", timeout_ms=25000)
            s.page.evaluate("""() => {
                const items = [...document.querySelectorAll('#rList .ritem')]
                    .filter(el => !/文件夹/.test(el.textContent));
                items.slice(0, 2).forEach(el => el.click());
            }""")
            s.page.wait_for_timeout(400)
            s.shot("g-remote")
        finally:
            ftpd.terminate()

        # 回收站：删掉一个种子文件，进回收站看「还原」
        s.page.evaluate("""async () => {
            const d = await fetch('/api/fm/delete', {method:'POST',
                headers:{'Content-Type':'application/json'},
                body: JSON.stringify({paths: [ document.querySelector('#view tr.row')?.dataset.p ].filter(Boolean)})});
            return d.status; }""")
        s.js("() => window.__fm.loadTrash()")
        s.wait("() => document.querySelectorAll('#view [data-restore]').length > 0", timeout_ms=15000)
        s.page.wait_for_timeout(300)
        s.shot("h-trash")


if __name__ == "__main__":
    main()
    print("RESULT SHOTS-OK")
