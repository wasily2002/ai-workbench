# -*- coding: utf-8 -*-
"""R180 探测 2：moondream2 用官方英文问法，看能不能描述出「截图 / 界面 / 有哪些字」。"""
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

t0 = time.time()
llm = Llama(model_path=TEXT,
            chat_handler=MoondreamChatHandler(clip_model_path=MMPROJ, verbose=False),
            n_ctx=1024, n_threads=4, verbose=False)
print("load_ms", int((time.time() - t0) * 1000))

uri = "data:image/png;base64," + base64.b64encode(open(IMG, "rb").read()).decode()

for q in ["Describe this image in one sentence.", "Is this a screenshot of a software interface?"]:
    t1 = time.time()
    r = llm.create_chat_completion(
        messages=[{"role": "user", "content": [
            {"type": "text", "text": q},
            {"type": "image_url", "image_url": {"url": uri}},
        ]}],
        max_tokens=64, temperature=0.1,
    )
    print("Q:", q)
    print("  ms:", int((time.time() - t1) * 1000), "| A:", (r["choices"][0]["message"]["content"] or "").strip()[:240])
print("RESULT VISION-OK")
