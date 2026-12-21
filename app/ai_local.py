"""本机 GGUF 模型运行时（R23）：把「电脑里已经下载的模型」接成工作台的 AI。
为什么不用 transformers
----------------------
本机 `D:/wasily_models` 里放的是 GGUF 量化权重（qwen2.5-1.5b-q4_k_m / 3b / moondream2）。
GGUF 要用 llama.cpp 的运行时；`llama-cpp-python` 的 CPU 轮子在本机实测可用：
加载 1.5B-q4 约 2.4 s，一句 12 token 约 1.5 s。这台机器只有 2 GB 显存，走 CPU 更稳。

设计约束
--------
- **懒加载**：服务启动不加载模型（否则每次重启 +几秒、+1 GB 内存），第一次真要用时才加载；
- **可选**：找不到模型 / 没装运行时 / `AI_LOCAL_ENABLED=0` 时全部接口照常工作，
  只是 `deep` 模式退化为「规则回答」，并在 meta 里标 `degraded`；
- **单线程排队**：llama.cpp 上下文不是线程安全的，用一把锁串行化，避免并发把内存打爆。
"""

from __future__ import annotations

import glob
import logging
import os
import threading
import time
from pathlib import Path

logger = logging.getLogger("workbench.ai_local")

DEFAULT_DIRS = [r"D:\wasily_models", str(Path.home() / ".ai-workbench" / "models")]
_like_order = ["1.5b", "3b", "7b", "0.5b"]     # 优先小模型：2 GB 显存的机器上，小模型才跑得动


def _enabled() -> bool:
    return os.getenv("AI_LOCAL_ENABLED", "1") not in ("0", "false", "False", "")


def _dirs() -> list[str]:
    raw = os.getenv("AI_MODEL_DIR", "")
    out = [d for d in (raw.split(os.pathsep) if raw else []) if d]
    return out + DEFAULT_DIRS


def find_models() -> list[dict]:
    """列出本机可用的 GGUF 权重（含大小），不加载。"""
    found: list[dict] = []
    for d in _dirs():
        if not d or not Path(d).exists():
            continue
        for p in glob.glob(os.path.join(d, "**", "*.gguf"), recursive=True):
            try:
                size = os.path.getsize(p)
            except OSError:
                continue
            name = os.path.basename(p)
            # 多模态模型的 mmproj 只是视觉投影层，不能单独当语言模型用
            if "mmproj" in name.lower():
                continue
            found.append({"path": p, "name": name, "gb": round(size / 1024 ** 3, 2)})
    found.sort(key=lambda m: m["gb"])
    return found


def pick_model() -> dict | None:
    pin = os.getenv("AI_LOCAL_MODEL", "").strip()
    models = find_models()
    if pin:
        for m in models:
            if pin.lower() in m["path"].lower():
                return m
        return None
    if not models:
        return None
    for tag in _like_order:
        for m in models:
            if tag in m["name"].lower():
                return m
    return models[0]


class _Runner:
    """真正的推理进程内单例。"""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.llm = None
        self.model: dict | None = None
        self.error = ""
        self.loaded_at = 0.0
        self.calls = 0
        self.last_ms = 0

    def ensure(self):
        if self.llm is not None:
            return self.llm
        if not _enabled():
            self.error = "disabled"
            return None
        m = pick_model()
        if not m:
            self.error = "no_model"
            return None
        try:
            from llama_cpp import Llama
            t0 = time.time()
            n_threads = int(os.getenv("AI_THREADS", "0")) or max(2, (os.cpu_count() or 4) - 2)
            self.llm = Llama(model_path=m["path"], n_ctx=int(os.getenv("AI_CTX", "2048")),
                             n_threads=n_threads, verbose=False)
            self.model = m
            self.loaded_at = time.time()
            self.error = ""
            logger.info("local model loaded: %s in %.1fs", m["name"], self.loaded_at - t0)
            return self.llm
        except Exception as e:          # 运行时缺失 / 权重损坏 / 内存不足
            self.error = f"load_failed:{type(e).__name__}:{e}"
            logger.warning("local model load failed: %s", e)
            return None

    def chat(self, messages: list[dict], max_tokens: int = 192, temperature: float = 0.3) -> str:
        with self.lock:
            llm = self.ensure()
            if llm is None:
                raise RuntimeError(self.error or "model_unavailable")
            t0 = time.time()
            out = llm.create_chat_completion(messages=messages, max_tokens=max_tokens,
                                             temperature=temperature)
            self.calls += 1
            self.last_ms = int((time.time() - t0) * 1000)
            return (out["choices"][0]["message"].get("content") or "").strip()

    def chat_stream(self, messages: list[dict], max_tokens: int = 192, temperature: float = 0.3):
        """逐 token 产出（R24）。锁要一直握到流结束——llama.cpp 的上下文不能并发喂。"""
        with self.lock:
            llm = self.ensure()
            if llm is None:
                raise RuntimeError(self.error or "model_unavailable")
            t0 = time.time()
            for part in llm.create_chat_completion(messages=messages, max_tokens=max_tokens,
                                                   temperature=temperature, stream=True):
                piece = ((part.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
                if piece:
                    yield piece
            self.calls += 1
            self.last_ms = int((time.time() - t0) * 1000)


_runner = _Runner()


def status() -> dict:
    m = pick_model()
    return {
        "enabled": _enabled(),
        "runtime": "llama-cpp-python" if _has_runtime() else "missing",
        "model": (m or {}).get("name"),
        "model_gb": (m or {}).get("gb"),
        "dirs": [d for d in _dirs() if d],
        "loaded": _runner.llm is not None,
        "loaded_at": _runner.loaded_at,
        "calls": _runner.calls,
        "last_ms": _runner.last_ms,
        "error": _runner.error,
    }


def _has_runtime() -> bool:
    try:
        import llama_cpp  # noqa: F401
        return True
    except Exception:
        return False


def chat(messages: list[dict], max_tokens: int = 192, temperature: float = 0.3) -> tuple[str, dict]:
    """返回 (文本, 运行信息)。任何异常都由调用方接住并降级，绝不把 500 抛给页面。"""
    t0 = time.time()
    try:
        text = _runner.chat(messages, max_tokens, temperature)
        return text, {"ok": True, "model": (_runner.model or {}).get("name"),
                      "elapsed_ms": int((time.time() - t0) * 1000), "error": ""}
    except Exception as e:
        return "", {"ok": False, "model": (_runner.model or {}).get("name"),
                    "elapsed_ms": int((time.time() - t0) * 1000), "error": str(e)}


def chat_stream(messages: list[dict], max_tokens: int = 192, temperature: float = 0.3):
    """流式版本：逐段 yield 文本。异常以 RuntimeError 抛出，由调用方转成一条 `error` 事件。"""
    yield from _runner.chat_stream(messages, max_tokens, temperature)
