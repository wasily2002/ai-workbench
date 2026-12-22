"""R62：把训好的 LoRA 适配器真的跑起来（transformers + peft），并接进 ai_local 的模型名路由。

为什么不转 GGUF
---------------
llama.cpp 能挂 LoRA，但要先把 PEFT 适配器转成 GGUF —— 那需要 llama.cpp 仓库里的
`convert_lora_to_gguf.py`，本机 `.venv` 里的 `llama-cpp-python` 轮子不带这个脚本，
而为了一个 0.5B 的小适配器去拉整个仓库 + 编译，代价远大于收益。
所以这里走另一条**同样真**的路：transformers 直接加载「基座 + 适配器」推理，
在模型下拉里以 `lora:<名字>` 出现；选中它就真的走 LoRA 权重，没训过就根本没有这个名字。

代价与取舍
----------
- CPU fp32 推理 0.5B：首字约 1–3 s，约 6–12 token/s，短回答够用；1.5B 以上不建议在 CPU 上跑。
- 同一时刻只驻留一个（一台机器就一份内存），换适配器要重载，所以 `_Runner` 里带锁 + 记当前 key。
"""

from __future__ import annotations

import threading
import time

from app import lora_train

_LOCK = threading.Lock()


class _Runner:
    def __init__(self) -> None:
        self.tok = None
        self.model = None
        self.key = ""            # base|adapter
        self.error = ""
        self.calls = 0
        self.last_ms = 0
        self.loaded_at = 0.0

    def ensure(self, name: str) -> bool:
        a = lora_train.get_adapter(name)
        if not a:
            self.error = "adapter_not_found"
            return False
        key = f"{a['base_model']}|{a['dir']}"
        if self.model is not None and self.key == key:
            return True
        import torch
        from peft import PeftModel
        from transformers import AutoModelForCausalLM, AutoTokenizer

        base = a["base_model"]
        self.tok = AutoTokenizer.from_pretrained(a["dir"], trust_remote_code=True) \
            if _has_tokenizer(a["dir"]) else AutoTokenizer.from_pretrained(base, trust_remote_code=True)
        try:
            m = AutoModelForCausalLM.from_pretrained(
                base, dtype=torch.float32, low_cpu_mem_usage=True, trust_remote_code=True)
        except TypeError:
            m = AutoModelForCausalLM.from_pretrained(
                base, torch_dtype=torch.float32, low_cpu_mem_usage=True, trust_remote_code=True)
        self.model = PeftModel.from_pretrained(m, a["dir"])
        self.model.eval()
        self.key = key
        self.loaded_at = time.time()
        self.error = ""
        return True

    def chat(self, name: str, messages: list[dict], max_tokens: int, temperature: float) -> str:
        import torch
        with _LOCK:
            if not self.ensure(name):
                raise RuntimeError(self.error or "adapter_unavailable")
            t0 = time.time()
            prompt = self.tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
            ids = self.tok(prompt, return_tensors="pt").input_ids
            with torch.no_grad():
                out = self.model.generate(ids, max_new_tokens=max_tokens, do_sample=temperature > 0,
                                          temperature=max(0.01, temperature), top_p=0.9,
                                          repetition_penalty=1.05,
                                          pad_token_id=self.tok.eos_token_id)
            text = self.tok.decode(out[0][ids.shape[1]:], skip_special_tokens=True).strip()
            self.calls += 1
            self.last_ms = int((time.time() - t0) * 1000)
            return text


def _has_tokenizer(d: str) -> bool:
    from pathlib import Path
    p = Path(d)
    return (p / "tokenizer_config.json").exists() or (p / "tokenizer.json").exists()


_runner = _Runner()


def is_lora(model: str) -> bool:
    return (model or "").startswith("lora:")


def chat(model: str, messages: list[dict], max_tokens: int = 160, temperature: float = 0.3) -> str:
    return _runner.chat(model.replace("lora:", ""), messages, max_tokens, temperature)


def chat_stream(model: str, messages: list[dict], max_tokens: int = 160, temperature: float = 0.3):
    """没有真流式的便宜实现：整段算完再按小块吐，页面行为一致（段落式出现）。"""
    text = chat(model, messages, max_tokens, temperature)
    step = 12
    for i in range(0, len(text), step):
        yield text[i:i + step]


def status() -> dict:
    return {"loaded": _runner.model is not None, "key": _runner.key, "calls": _runner.calls,
            "last_ms": _runner.last_ms, "loaded_at": _runner.loaded_at, "error": _runner.error}
