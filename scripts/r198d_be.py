# -*- coding: utf-8 -*-
"""R198-D 自检：执行层默认权重钉在基础 instruct 权重（不跟会话 pin 的 LoRA）。

要点：
1. default_executor() 挑到 qwen2.5-1.5b，不是 lora:*
2. 配置里没写 executor.model 时，status().executor.effective 就是 qwen2.5-1.5b
3. 不指定权重真跑一步，报出来的 model 是 qwen2.5-1.5b（而不是会话 pin 的 lora:wb-sft-v2）
4. 用户明确指定 LoRA 时要尊重（不能偷偷改成 qwen）
5. 指定不存在的权重 → 退回默认到 qwen2.5-1.5b，且 warn 里写清退到哪个
"""
import json
import sys
import time

sys.path.insert(0, r"D:\wasily-work\ai-workbench")
from app import model_tiers as M     # noqa: E402
from app import ai_local             # noqa: E402

OUT, ok_all = [], True


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


PLAN = [{"n": 1, "goal": "用一句话说清这一步做什么", "expect": "一句说明"}]

# ---------- 0. 本机上到底有哪些权重 ----------
models = ai_local.list_models()
names = [m.get("name") for m in models]
OUT.append("models: " + json.dumps(names, ensure_ascii=False))
OUT.append("会话 pin: " + str(ai_local.status().get("model")))

# ---------- 1. 默认挑谁是它自己算的，不跟 pin ----------
d = M.default_executor()
say(d == M.DEFAULT_EXEC, "默认执行权重 = 钉死的那只", d)
say(not d.startswith("lora:"), "默认不是 LoRA", d)

# ---------- 2. 配置空时 status 给出 effective ----------
M.save({"executor": {"model": ""}})
st = M.status()
ex = st["executor"]
say(ex.get("effective") == M.DEFAULT_EXEC, "status 报 effective = 默认权重", ex.get("effective"))
say(ex.get("pick") == "", "没指定时 pick 为空（表示「跟默认」）", ex.get("pick"))
OUT.append("加载=%s / 默认执行=%s" % (ex.get("model"), ex.get("effective")))

# ---------- 3. 不指定权重真跑一步 ----------
t0 = time.time()
rp = M.run_plan(PLAN, "把表格里有哪些列说清楚", max_tokens=48)
dt = time.time() - t0
OUT.append("run: " + json.dumps({k: rp.get(k) for k in ("ok", "model", "asked", "warn", "ms")},
                                ensure_ascii=False))
say(rp.get("ok") is True, "一步真跑成功")
say(rp.get("model") == M.DEFAULT_EXEC, "报的模型是 qwen2.5-1.5b（不是会话 pin 的 LoRA）", rp.get("model"))
say(rp.get("asked") == "", "asked 为空：这一轮没指定权重", rp.get("asked"))
OUT.append("cost %.1fs" % dt)

# ---------- 4. 明确指定 LoRA 要尊重 ----------
M.save({"executor": {"model": "lora:wb-sft-v2"}})
rp2 = M.run_plan(PLAN, "同样一句话", max_tokens=24)
say((rp2.get("warn") or "") == "", "用户明确指定 LoRA 时不给「退回默认」的警告", rp2.get("warn"))
say((rp2.get("asked") or "") == "lora:wb-sft-v2", "asked 记下了用户指定", rp2.get("asked"))
OUT.append("lora run model: %s / %s ms" % (rp2.get("model"), rp2.get("ms")))

# ---------- 5. 指定不存在的权重 → 退回钉死的默认，并写清退到哪 ----------
M.save({"executor": {"model": "不存在的权重.gguf"}})
rp3 = M.run_plan(PLAN, "测试", max_tokens=24)
w = rp3.get("warn") or ""
say("不在本机清单里" in w, "不存在的权重会退回", w)
say("不在本机清单里" in w and "退回默认权重 不存在的权重" not in w, "warn 里写清了退到哪个权重", w)
say(rp3.get("model") == M.DEFAULT_EXEC, "退回后真跑的就是 qwen1.5b", rp3.get("model"))

# ---------- 6. 收尾 ----------
M.save({"planner": {"base_url": "", "model": "", "key": ""}, "executor": {"model": ""}})
say(M.status()["executor"]["pick"] == "", "测试配置已清空")

OUT.append("")
OUT.append("RESULT " + ("R198D-BE-OK" if ok_all else "R198D-BE-FAIL"))
print("\n".join(OUT))
