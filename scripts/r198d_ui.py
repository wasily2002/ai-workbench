# -*- coding: utf-8 -*-
"""R198-D 界面自检：设置页说清「执行层默认」，副驾不指定权重时真跑用 qwen1.5b。

拆解层用本机假服务，执行层用本机 qwen1.5b。会话 pin 仍是 lora:wb-sft-v2，
这里要验的是「执行层没被 pin 带跑」。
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
from app import ai_local                  # noqa: E402

BASE = "http://127.0.0.1:8013"
OUT, ok_all = [], True
EXEC = M.DEFAULT_EXEC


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
                    "key": "sk-ui-d-4321", "timeout": 20},
        "executor": {"model": ""}})
OUT.append("会话 pin: " + str(ai_local.status().get("model")))

with wb_session(width=1440, height=1000) as s:
    pg = s.page

    # ---- 1. 设置页：执行层默认说清楚了 ----
    pg.goto(BASE + "/hud/settings.html", wait_until="domcontentloaded")
    pg.wait_for_timeout(2400)
    execLine = pg.inner_text("#mtExec")
    OUT.append("mtExec: " + execLine)
    say("执行层默认 " + EXEC in execLine, "执行层那行标了「执行层默认 qwen1.5b」", execLine[:110])
    first = pg.eval_on_selector("#mtExecModel option", "el => el.textContent")
    OUT.append("first option: " + first)
    say(first.startswith("执行层权重：跟默认") and EXEC in first, "下拉首项写明跟的是 qwen1.5b", first)
    pg.select_option("#mtExecModel", "")
    pg.click("#mtSave")
    pg.wait_for_timeout(1600)
    st = M.status()["executor"]
    say(st["pick"] == "" and st["effective"] == EXEC, "选「跟默认」保存后 pick 空、effective 是 qwen1.5b",
        "%r / %r" % (st["pick"], st["effective"]))
    pg.locator("text=模型分层（拆解 / 执行）").scroll_into_view_if_needed()
    pg.wait_for_timeout(400)
    s.shot("r198-g-exec-default")

    # ---- 2. 副驾：不指定权重，确认后真跑必须是 qwen1.5b ----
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
    say(got, "副驾出确认条")
    if got:
        pg.click(".confirm button")
    done = False
    for _ in range(90):
        pg.wait_for_timeout(800)
        t = pg.inner_text("body")
        if "拆成 2 步" in t or "没有拆" in t or "没跑成" in t:
            done = True
            break
    body2 = pg.inner_text("body")
    ans = " ".join([l for l in body2.split("\n") if "拆成" in l or "没有拆" in l or "没跑成" in l])[:240]
    OUT.append("answer: " + ans)
    say(done, "确认后出了结果")
    say("执行权重 " + EXEC in ans, "回话里的执行权重就是 qwen1.5b", ans[:150])
    say("lora" not in ans.lower(), "回话里没落到会话 pin 的 LoRA", ans[:150])
    s.shot("r198-h-tiers-default-chat")

M.save({"planner": {"base_url": "", "model": "", "key": ""}, "executor": {"model": ""}})
say(M.status()["planner"]["ready"] is False, "测试配置已清空")

OUT.append("")
OUT.append("RESULT " + ("R198D-UI-OK" if ok_all else "R198D-UI-FAIL"))
print("\n".join(OUT))
