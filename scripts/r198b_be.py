# -*- coding: utf-8 -*-
"""R198-B 后端自检：模型分层（拆解层 = 大模型 / 执行层 = 本机小模型）。

不依赖外部 API：在本机起一个 **假的 OpenAI 兼容服务**，让拆解层真的发一次 HTTP 请求，
再从里面拿回 JSON 计划；执行层用真的本机 qwen 跑。这样链路是真通，而不是"代码里写了"。
"""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, r"D:\wasily-work\ai-workbench")
from app import model_tiers as M  # noqa: E402

OUT, ok_all = [], True


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


# ---------- 假拆解层 ----------
PLAN = [{"goal": "列出 PDF 里需要抽取的字段", "tool": "files.read", "expect": "一份字段清单"},
        {"goal": "把抽到的字段写进一张表", "tool": "none", "expect": "一行行对齐的表"}]
HITS = {"n": 0, "auth": ""}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        HITS["n"] += 1
        HITS["auth"] = self.headers.get("Authorization", "")
        if self.path != "/v1/chat/completions":
            self.send_error(404, "bad path")
            return
        if not HITS["auth"].startswith("Bearer sk-test"):
            self.send_error(401, "bad key")
            return
        content = "```json\n" + json.dumps(PLAN, ensure_ascii=False) + "\n```"
        out = {"choices": [{"message": {"role": "assistant", "content": content}}],
               "usage": {"prompt_tokens": 88, "completion_tokens": 61},
               "model": body.get("model")}
        raw = json.dumps(out, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


srv = HTTPServer(("127.0.0.1", 0), H)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()

# ---------- 1. 没配置时必须明确说没拆 ----------
M.save({"planner": {"base_url": "", "model": "", "key": ""}, "executor": {}})
r = M.split("把 PDF 里的表格抽成 Excel")
say(r.get("ok") is False and r.get("error") == "planner_not_configured", "没配拆解层时明确报未配置", r.get("detail"))
say("没有拆解" in (r.get("note") or ""), "并且说清没拿小模型顶替")

# ---------- 2. 配上（指向假服务）后真发一次请求 ----------
M.save({"planner": {"base_url": "http://127.0.0.1:%d" % port, "model": "fake-planner",
                    "key": "sk-test-1234", "timeout": 20}})
st = M.status()
say(st["planner"]["ready"] is True, "配置齐全后状态显示可拆解")
say(st["planner"]["has_key"] is True and not st["planner"].get("key"), "状态里不回明文 key",
    st["planner"].get("key_tail"))
r2 = M.split("把 PDF 里的表格抽成 Excel")
say(r2.get("ok") is True, "拆解层真被调用并解析出步骤", "%s 步 / %s ms" % (len(r2.get("steps") or []), r2.get("ms")))
say(HITS["n"] >= 1, "假服务确实收到请求", "请求 %s 次" % HITS["n"])
say(HITS["auth"] == "Bearer sk-test-1234", "带上了 Bearer key")
say([s["goal"] for s in r2["steps"]] == [p["goal"] for p in PLAN], "步骤与原计划一致")
say(r2.get("usage", {}).get("completion_tokens") == 61, "把 usage 也带回来了")

# ---------- 3. key 错了要如实报 HTTP 错误 ----------
M.save({"planner": {"key": "wrong-key"}})
r3 = M.split("随便一句")
say(r3.get("ok") is False and "planner_http_401" == r3.get("error"), "key 不对时报 401，不重试不糊弄", r3.get("error"))

# ---------- 4. 返回不是 JSON 时把原文尾部交出来 ----------
class H2(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n)
        raw = json.dumps({"choices": [{"message": {"content": "我觉得应该先看看文件再说"}}]},
                         ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


srv2 = HTTPServer(("127.0.0.1", 0), H2)
threading.Thread(target=srv2.serve_forever, daemon=True).start()
M.save({"planner": {"base_url": "http://127.0.0.1:%d" % srv2.server_address[1],
                    "model": "x", "key": "sk-test-1234"}})
r4 = M.split("把 PDF 里的表格抽成 Excel")
say(r4.get("ok") is False and r4.get("error") == "planner_not_json", "回了非 JSON 时明确报错", r4.get("error"))
say("先看看文件" in (r4.get("detail") or ""), "并且把原文尾部带出来")

# ---------- 5. 执行层真跑（本机 qwen）----------
M.save({"planner": {"base_url": "http://127.0.0.1:%d" % port, "model": "fake-planner",
                    "key": "sk-test-1234"}})
t0 = time.time()
rp = M.run_plan(PLAN, "把 PDF 里的表格抽成 Excel", max_tokens=96)
say(rp.get("total") == len(PLAN), "每步都过了一遍执行层", "%s/%s 成功 / %.1fs"
    % (rp.get("done"), rp.get("total"), time.time() - t0))
say(bool((rp.get("steps") or [{}])[0].get("out")), "执行层真的产出了文字",
    ((rp["steps"][0].get("out") or "")[:60] + "…") if rp.get("steps") else "")
OUT.append("executor model: %s" % rp.get("model"))

# ---------- 6. 端到端 do() ----------
d = M.do("把 PDF 里的表格抽成 Excel")
say(d.get("stage") == "run", "拆→执行 一条链走通", d.get("stage"))
say(len(d.get("plan") or []) == len(PLAN), "链路里带着拆解结果")

# ---------- 收尾：清掉测试配置 ----------
M.save({"planner": {"base_url": "", "model": "", "key": ""}})
st2 = M.status()
say(st2["planner"]["ready"] is False, "测试配置已清空（回到未配置状态）")

OUT.append("")
OUT.append("RESULT " + ("R198B-BE-OK" if ok_all else "R198B-BE-FAIL"))
print("\n".join(OUT))
