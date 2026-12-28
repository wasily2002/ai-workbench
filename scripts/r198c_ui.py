# -*- coding: utf-8 -*-
"""R198-C 界面自检：执行层权重下拉 + 副驾里「拆开做」出确认卡并真跑。

拆解层用本机假服务（不依赖外网与真 key），执行层用本机 qwen1.5b。
"""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
from wb_shot import wb_session            # noqa: E402
from app import model_tiers as M          # noqa: E402

BASE = "http://127.0.0.1:8013"
OUT, ok_all = [], True
EXEC = "qwen2.5-1.5b-instruct-q4_k_m.gguf"


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


PLAN = [{"goal": "说明表格里有哪些列", "tool": "none", "expect": "列出列名"},
        {"goal": "把这些列写成一行样例", "tool": "none", "expect": "一行样例"}]


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n)
        raw = json.dumps({"choices": [{"message": {
            "content": json.dumps(PLAN, ensure_ascii=False)}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


srv = HTTPServer(("127.0.0.1", 0), H)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()

M.save({"planner": {"base_url": "http://127.0.0.1:%d" % port, "model": "fake-planner",
                    "key": "sk-ui-4321", "timeout": 20},
        "executor": {"model": ""}})

with wb_session(width=1440, height=1000) as s:
    pg = s.page

    # ---- 1. 设置页：执行层权重下拉 ----
    pg.goto(BASE + "/hud/settings.html", wait_until="domcontentloaded")
    pg.wait_for_timeout(2400)
    opts = pg.locator("#mtExecModel option").count()
    say(opts >= 2, "执行层有权重下拉（含「跟默认」+ 本机权重）", "%s 项" % opts)
    names = pg.eval_on_selector_all("#mtExecModel option", "els => els.map(e => e.value)")
    OUT.append("exec options: " + " | ".join(names[:6]))
    say(any(EXEC == x for x in names), "下拉里真列了本机 qwen1.5b", EXEC)
    pg.select_option("#mtExecModel", EXEC)
    pg.click("#mtSave")
    pg.wait_for_timeout(1600)
    say(M.status()["executor"]["pick"] == EXEC, "选中后保存进配置", M.status()["executor"]["pick"])
    pg.locator("text=模型分层（拆解 / 执行）").scroll_into_view_if_needed()
    pg.wait_for_timeout(400)
    s.shot("r198-d-exec-pick")

    # ---- 2. 副驾：说「拆开做」应出确认条，确认后才真跑 ----
    pg.goto(BASE + "/hud/copilot.html", wait_until="domcontentloaded")
    pg.wait_for_timeout(2200)
    pg.fill("#input", "帮我拆开做：把这份 PDF 里的表格整理成 Excel")
    pg.click("#send")
    got = False
    for _ in range(40):
        pg.wait_for_timeout(700)
        if pg.locator(".confirm").count():
            got = True
            break
    say(got, "副驾里出了「等待确认」条（不是当成闲聊，也不是直接干）")
    if got:
        OUT.append("confirm bar: " + pg.inner_text(".confirm").replace("\n", " ")[:120])
        say("tiers.do" in pg.inner_text(".confirm"), "确认条里写明要执行的是 tiers.do")
        s.shot("r198-e-confirm")
        pg.click(".confirm button")
    done = False
    for _ in range(90):
        pg.wait_for_timeout(800)
        t = pg.inner_text("body")
        if "拆成 2 步" in t or "没有拆" in t or "没跑成" in t:
            done = True
            break
    body2 = pg.inner_text("body")
    OUT.append("answer: " + " ".join([l for l in body2.split("\n")
                                      if "拆成" in l or "没有拆" in l or "没跑成" in l])[:240])
    say(done, "确认后回话里出现「拆成 2 步」（失败也必须明说原因）")
    say("执行权重" in body2, "回话里报了执行权重")
    s.shot("r198-f-tiers-in-chat")

# 收尾
M.save({"planner": {"base_url": "", "model": "", "key": ""}, "executor": {"model": ""}})
say(M.status()["planner"]["ready"] is False, "测试配置已清空")

OUT.append("")
OUT.append("RESULT " + ("R198C-UI-OK" if ok_all else "R198C-UI-FAIL"))
print("\n".join(OUT))
