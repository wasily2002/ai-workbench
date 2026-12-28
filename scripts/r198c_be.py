# -*- coding: utf-8 -*-
"""R198-C 自检：分层拆解接进副驾对话（plan 命中 + 技能真跑 + 执行权重可选可校验）。

拆解层用本机假服务，执行层用真的本机权重。
"""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, r"D:\wasily-work\ai-workbench")
from app import model_tiers as M     # noqa: E402
import app.ai_copilot as A           # noqa: E402

OUT, ok_all = [], True


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


PLAN = [{"goal": "说明这一步要做什么", "tool": "none", "expect": "一句可执行的说明"},
        {"goal": "把结果写成一行总结", "tool": "none", "expect": "一行总结"}]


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
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]

# ---------- 1. plan 能认出「拆开做」并抽出需求 ----------
calls = A.plan("帮我拆开做：把 PDF 里的表格整理成 Excel")
OUT.append("plan: " + json.dumps(calls, ensure_ascii=False)[:220])
say(bool(calls) and calls[0].get("tool") == "tiers.do", "「拆开做」命中分层拆解技能")
say("拆开做" not in (calls[0].get("args", {}).get("need") or ""), "需求里剥掉了动作词",
    calls[0].get("args", {}).get("need"))
c2 = A.plan("能不能一步一步来做这件事：把发票号码汇总")
say(bool(c2) and c2[0].get("tool") == "tiers.do", "「一步一步来做」也命中")
c3 = A.plan("今天几号")
say(not c3 or c3[0].get("tool") != "tiers.do", "别的意图不会误判成拆解")

# ---------- 2. 未配置时技能明说没拆 ----------
M.save({"planner": {"base_url": "", "model": "", "key": ""}})
r = A.s_tiers_do({"need": "把 PDF 里的表格整理成 Excel"})
say("没有硬做" in r["text"] or "没有拆" in r["text"], "未配置时明确回「没有拆」", r["text"][:90].replace("\n", " "))

# ---------- 3. 配上之后真跑一条链 ----------
M.save({"planner": {"base_url": "http://127.0.0.1:%d" % port, "model": "fake-planner",
                    "key": "sk-x-1234", "timeout": 20},
        "executor": {"model": "qwen2.5-1.5b-instruct-q4_k_m.gguf"}})
t0 = time.time()
r2 = A.s_tiers_do({"need": "把这份 PDF 里的表格整理成 Excel"})
dt = time.time() - t0
say("拆成 2 步" in r2["text"], "技能输出里带步骤数", r2["text"][:80].replace("\n", " "))
say("执行权重" in r2["text"], "报告用的是哪个执行权重")
# 真切成指定权重：输出里必须是 qwen2.5-1.5b，且不能出现「退回默认」这句
say("qwen2.5-1.5b" in r2["text"] and "退回默认权重" not in r2["text"],
    "确实切到了指定权重", r2["text"][:120].replace("\n", " "))
OUT.append("cost %.1fs" % dt)
say(bool(r2.get("card")), "给了摘要卡")

# ---------- 4. 指定了一个本机没有的权重 → 退回默认并说明 ----------
M.save({"executor": {"model": "不存在的模型"}})
rp = M.run_plan(PLAN[:1], "测试", max_tokens=32)
say("不在本机清单里" in (rp.get("warn") or ""), "不存在的权重会退回默认并说明", rp.get("warn"))

# ---------- 5. 收尾 ----------
M.save({"planner": {"base_url": "", "model": "", "key": ""}, "executor": {"model": ""}})
say(M.status()["planner"]["ready"] is False, "测试配置已清空")

OUT.append("")
OUT.append("RESULT " + ("R198C-BE-OK" if ok_all else "R198C-BE-FAIL"))
print("\n".join(OUT))
