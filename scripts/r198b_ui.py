# -*- coding: utf-8 -*-
"""R198-U：设置页「模型分层」卡的自检（未配置 → 填表 → 试拆成功）。

拆解层用本机起的假 OpenAI 兼容服务，不依赖外网与真实 key。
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


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


PLAN = [{"goal": "列出 PDF 里需要抽取的字段", "tool": "files.read", "expect": "字段清单"},
        {"goal": "把抽到的字段写进 Excel", "tool": "none", "expect": "一张对齐的表"}]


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

# 先回到「未配置」，用一个干净起点
M.save({"planner": {"base_url": "", "model": "", "key": ""}})

with wb_session(width=1440, height=1000) as s:
    pg = s.page
    pg.goto(BASE + "/hud/settings.html", wait_until="domcontentloaded")
    pg.wait_for_timeout(2400)

    say(pg.locator("text=模型分层（拆解 / 执行）").count() >= 1, "设置页有「模型分层」卡")
    say(pg.locator("#mtUrl").count() == 1 and pg.locator("#mtKey").count() == 1, "有地址/模型/key 三个输入")
    say("未配置" in pg.inner_text("#mtPlanner"), "拆解层显示「未配置」", pg.inner_text("#mtPlanner"))
    say("缺拆解层" in pg.inner_text("#mtPill") or "都没就绪" in pg.inner_text("#mtPill"),
        "状态 pill 如实说不齐", pg.inner_text("#mtPill"))
    pg.locator("text=模型分层（拆解 / 执行）").scroll_into_view_if_needed()
    pg.wait_for_timeout(400)
    s.shot("r198-b-tiers-empty")

    # 未配置直接点「试拆」：必须明说没拆，而不是拿小模型顶
    pg.click("#mtTest")
    pg.wait_for_timeout(2500)
    out1 = pg.inner_text("#mtOut")
    OUT.append("empty split: " + out1[:160])
    say("没拆成" in out1 and "拆解层没配地址" in out1, "未配置时点试拆 → 明说没拆")
    say("小模型" in out1 or "没拿本机" in out1, "并说明没有拿本机小模型顶替")

    # 填表 → 保存 → 试拆
    pg.fill("#mtUrl", "http://127.0.0.1:%d" % port)
    pg.fill("#mtModel", "fake-planner")
    pg.fill("#mtKey", "sk-ui-9876")
    pg.click("#mtSave")
    pg.wait_for_timeout(1800)
    say("已保存" in pg.inner_text("#mtOut"), "保存成功", pg.inner_text("#mtOut"))
    pill = pg.inner_text("#mtPill")
    OUT.append("pill after save: " + pill)
    say("两层就绪" in pill or "缺" not in pill, "配齐后状态变成就绪", pill)
    say("key" in pg.inner_text("#mtPlanner") and "9876" in pg.inner_text("#mtPlanner"),
        "回显只给 key 尾号", pg.inner_text("#mtPlanner"))
    say(pg.input_value("#mtKey") == "", "保存后输入框里的明文被清掉")

    pg.click("#mtTest")
    ok = False
    for _ in range(20):
        pg.wait_for_timeout(500)
        t = pg.inner_text("#mtOut")
        if "拆出" in t or "没拆成" in t:
            ok = "拆出" in t
            break
    t = pg.inner_text("#mtOut")
    OUT.append("split: " + t[:200])
    say(ok, "填好之后点试拆 → 真拆出步骤")
    say("列出 PDF" in t, "步骤内容来自拆解层返回值")
    pg.locator("text=模型分层（拆解 / 执行）").scroll_into_view_if_needed()
    pg.wait_for_timeout(400)
    s.shot("r198-c-tiers-ready")

# 清掉测试配置
M.save({"planner": {"base_url": "", "model": "", "key": ""}})
say(M.status()["planner"]["ready"] is False, "测试配置已清空")

OUT.append("")
OUT.append("RESULT " + ("R198U-UI-OK" if ok_all else "R198U-UI-FAIL"))
print("\n".join(OUT))
