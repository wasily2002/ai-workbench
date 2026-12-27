# -*- coding: utf-8 -*-
"""R180 探测：moondream2 + mmproj 能不能在本机真看图，多慢。"""
import base64
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from llama_cpp import Llama  # noqa: E402
from llama_cpp.llama_chat_format import MoondreamChatHandler  # noqa: E402

TEXT = r"D:\wasily_models\moondream2\moondream2-text-model-q4_k_m.gguf"
MMPROJ = r"D:\wasily_models\moondream2\moondream2-mmproj-f16.gguf"
IMG = sys.argv[1] if len(sys.argv) > 1 else r"D:\wasily-work\ai-workbench\docs\screenshots\r179-b-panel.png"

print("img exists", os.path.exists(IMG), os.path.getsize(IMG) if os.path.exists(IMG) else 0)
t0 = time.time()
handler = MoondreamChatHandler(clip_model_path=MMPROJ, verbose=False)
llm = Llama(model_path=TEXT, chat_handler=handler, n_ctx=1024, n_threads=4, verbose=False)
print("load_ms", int((time.time() - t0) * 1000))

uri = "data:image/png;base64," + base64.b64encode(open(IMG, "rb").read()).decode()

for q in ["这张截图里有什么？用一句中文说。", "画面里有哪些按钮或标签？"]:
    t1 = time.time()
    r = llm.create_chat_completion(
        messages=[{"role": "user", "content": [
            {"type": "text", "text": q},
            {"type": "image_url", "image_url": {"url": uri}},
        ]}],
        max_tokens=96, temperature=0.1,
    )
    print("q:", q)
    print("  ms:", int((time.time() - t1) * 1000))
    print("  a:", (r["choices"][0]["message"]["content"] or "").strip()[:300])
print("RESULT VISION-OK")
