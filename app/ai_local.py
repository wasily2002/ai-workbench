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

import base64
import glob
import json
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
            # 视觉模型（moondream）的主干不能当对话模型用，页面里要标出来、不能选
            found.append({"path": p, "name": name, "gb": round(size / 1024 ** 3, 2),
                          "vision": "moondream" in name.lower()})
    found.sort(key=lambda m: m["gb"])
    return found


_PREFERRED: str = ""          # R39：页面上手动选过的模型（优先级高于默认的"挑最小"）
_LORA_PIN: str = ""           # R62：选中的 LoRA 适配器（`lora:<名字>`），优先级最高


def _pin_file():
    """R62.1：适配器选择的落盘位置；`AI_LORA_PIN_FILE` 可覆盖（测试用）。"""
    from pathlib import Path as _P
    p = os.environ.get("AI_LORA_PIN_FILE")
    if p:
        return _P(p)
    return _P.home() / ".ai-workbench" / "lora" / "pin.json"


def _adapter_exists(name: str) -> bool | None:
    """适配器还在不在。返回 None 表示"查不了"（库还没起/表还没建），此时不要误清 pin。"""
    try:
        from app import lora_train
        return bool(lora_train.get_adapter(name))
    except Exception:
        return None


def _read_pin() -> str:
    """R62.1：把「当前选的是哪个适配器」落盘，服务重启后不至于悄悄退回 GGUF。

    读到的是一个已经不存在的适配器（被删了、或测试塞进来的假名字）就当作没选，
    否则重启后每条消息都会先去撞一次"适配器不存在"再降级，日志里全是噪声。
    """
    try:
        p = _pin_file()
        if not p.exists():
            return ""
        v = (json.loads(p.read_text(encoding="utf-8")) or {}).get("model") or ""
        v = str(v)
        if not v.startswith("lora:"):
            return ""
        if _adapter_exists(v) is False:
            logger.warning("lora pin %s 指向的适配器已不存在，按未选中处理", v)
            return ""
        return v
    except Exception:
        return ""


def _write_pin(name: str) -> None:
    try:
        p = _pin_file()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"model": name or ""}, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


_LORA_PIN = _read_pin()


def _lora_chat(messages: list[dict], max_tokens: int, temperature: float, model: str) -> str:
    from app import lora_serve
    return lora_serve.chat(model, messages, max_tokens, temperature)


def pick_model() -> dict | None:
    pin = (_PREFERRED or os.getenv("AI_LOCAL_MODEL", "")).strip()
    models = find_models()
    if pin:
        for m in models:
            if pin.lower() in m["path"].lower():
                return m
        return None
    models = [m for m in models if not m.get("vision")]
    if not models:
        return None
    for tag in _like_order:
        for m in models:
            if tag in m["name"].lower():
                return m
    return models[0]


def resolve_model(name: str) -> dict | None:
    """按名字/路径片段找一个**能当对话用**的权重（R51：会话级模型）。"""
    name = (name or "").strip()
    if not name:
        return None
    for m in find_models():
        if m.get("vision"):
            continue
        if name.lower() in m["name"].lower() or name.lower() == m["path"].lower():
            return m
    return None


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
        # R180：换载代价要能单独归因——以前只记整次调用耗时，把生成时间也算成「换载」了
        self.last_load_ms = 0
        self.loads = 0
        self.total_load_ms = 0

    def ensure(self, want: str = ""):
        """want = 会话指定的模型名；空则用全局选择。

        换模型才重载：同一个权重连续调用不该反复吃 2.4 s 的加载时间。
        两份 1.5B-q4 同时驻留会把这台 2 GB 显存 / 有限内存的机器顶爆，所以先放旧的再载新的。
        """
        target = resolve_model(want) if want else None
        self.last_load_ms = 0          # 只有这次真的重新加载，才会被下面赋成非零
        if self.llm is not None and target and (self.model or {}).get("path") != target["path"]:
            self.llm = None
            self.model = None
        if self.llm is not None:
            return self.llm
        if not _enabled():
            self.error = "disabled"
            return None
        m = target or pick_model()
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
            self.last_load_ms = int((time.time() - t0) * 1000)
            self.loads += 1
            self.total_load_ms += self.last_load_ms
            self.error = ""
            logger.info("local model loaded: %s in %.1fs", m["name"], self.loaded_at - t0)
            return self.llm
        except Exception as e:          # 运行时缺失 / 权重损坏 / 内存不足
            self.error = f"load_failed:{type(e).__name__}:{e}"
            logger.warning("local model load failed: %s", e)
            return None

    def chat(self, messages: list[dict], max_tokens: int = 192, temperature: float = 0.3,
             model: str = "") -> str:
        with self.lock:
            llm = self.ensure(model)
            if llm is None:
                raise RuntimeError(self.error or "model_unavailable")
            t0 = time.time()
            out = llm.create_chat_completion(messages=messages, max_tokens=max_tokens,
                                             temperature=temperature)
            self.calls += 1
            self.last_ms = int((time.time() - t0) * 1000)
            return (out["choices"][0]["message"].get("content") or "").strip()

    def chat_stream(self, messages: list[dict], max_tokens: int = 192, temperature: float = 0.3,
                    model: str = ""):
        """逐 token 产出（R24）。锁要一直握到流结束——llama.cpp 的上下文不能并发喂。"""
        with self.lock:
            llm = self.ensure(model)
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


class _VisionRunner:
    """R180：视觉档（moondream2 主干 + mmproj 视觉投影）。

    为什么要独立实例：视觉必须带 `MoondreamChatHandler`，而对话实例不能带；
    在同一个 Llama 对象上反复换 handler 会把正在生成的对话打乱，且换一次要重载 1.7 GB。
    本机实测（CPU 4 线程，1440×900 截图）：加载 0.8 s，单张编码+回答约 23 s。
    所以这里带**空闲释放**：闲过 AI_VISION_IDLE_SEC（默认 180 s）就把权重放掉，不白占内存。
    """

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.llm = None
        self.text_path: str = ""
        self.mmproj: str = ""
        self.model: dict | None = None
        self.loaded_at = 0.0
        self.last_used = 0.0
        self.calls = 0
        self.last_ms = 0
        self.error = ""

    def paths(self) -> tuple[str, str, dict] | tuple[None, None, None]:
        """找一组「视觉主干 + 同目录 mmproj」。缺 mmproj 就视为不可用。"""
        for m in find_models():
            if not m.get("vision"):
                continue
            d = Path(m["path"]).parent
            mm = sorted(d.glob("*mmproj*.gguf"))
            if mm:
                return m["path"], str(mm[0]), m
        return None, None, None

    def ready(self) -> bool:
        text, mm, _ = self.paths()
        return bool(text and mm and _enabled())

    def drop(self) -> None:
        self.llm = None
        self.model = None

    def ensure(self):
        text, mm, meta = self.paths()
        if not (text and mm):
            self.error = "no_vision_model"
            return None
        if not _enabled():
            self.error = "disabled"
            return None
        idle = int(os.getenv("AI_VISION_IDLE_SEC", "180"))
        if self.llm is not None and idle > 0 and self.last_used and (time.time() - self.last_used) > idle:
            logger.info("vision model idled out after %ss", idle)
            self.drop()
        if self.llm is not None and self.text_path == text and self.mmproj == mm:
            return self.llm
        self.drop()
        try:
            from llama_cpp import Llama
            from llama_cpp.llama_chat_format import MoondreamChatHandler
            t0 = time.time()
            n_threads = int(os.getenv("AI_THREADS", "0")) or max(2, (os.cpu_count() or 4) - 2)
            handler = MoondreamChatHandler(clip_model_path=mm, verbose=False)
            self.llm = Llama(model_path=text, chat_handler=handler, n_ctx=1024,
                             n_threads=n_threads, verbose=False)
            self.text_path, self.mmproj = text, mm
            self.model = meta
            self.loaded_at = time.time()
            self.error = ""
            logger.info("vision model loaded: %s + %s in %.1fs", Path(text).name,
                        Path(mm).name, self.loaded_at - t0)
            return self.llm
        except Exception as e:
            self.error = f"load_failed:{type(e).__name__}:{e}"
            logger.warning("vision model load failed: %s", e)
            return None

    def caption(self, image_path: str, question_en: str = "",
                max_tokens: int = 96) -> tuple[str, dict]:
        """看一张图，返回 (英文描述, 元信息)。question_en 必须是英文——moondream 不懂中文提问。"""
        p = Path(image_path)
        if not p.exists():
            raise FileNotFoundError(str(p))
        if p.stat().st_size > 12 * 1024 * 1024:
            raise ValueError("image_too_large")
        with self.lock:
            llm = self.ensure()
            if llm is None:
                raise RuntimeError(self.error or "vision_unavailable")
            t0 = time.time()
            q = (question_en or "Describe this image in one sentence.").strip()
            uri = "data:image/" + (p.suffix.lstrip(".").replace("jpg", "jpeg") or "png") + \
                  ";base64," + base64.b64encode(p.read_bytes()).decode()
            out = llm.create_chat_completion(
                messages=[{"role": "user", "content": [
                    {"type": "text", "text": q},
                    {"type": "image_url", "image_url": {"url": uri}},
                ]}],
                max_tokens=max_tokens, temperature=0.1)
            self.calls += 1
            self.last_ms = int((time.time() - t0) * 1000)
            self.last_used = time.time()
            text = (out["choices"][0]["message"].get("content") or "").strip()
            info = {"model": Path(self.text_path).name, "ms": self.last_ms,
                    "loads": 1 if self.calls == 1 else 0, "gb": (self.model or {}).get("gb")}
            return text, info


_vision = _VisionRunner()


def vision_status() -> dict:
    text, mm, meta = _vision.paths()
    return {"ready": _vision.ready(), "loaded": _vision.llm is not None,
            "text": Path(text).name if text else "", "mmproj": Path(mm).name if mm else "",
            "gb": (meta or {}).get("gb"), "calls": _vision.calls,
            "last_ms": _vision.last_ms, "error": _vision.error,
            "idle_sec": int(os.getenv("AI_VISION_IDLE_SEC", "180"))}


def vision_caption(image_path: str, question_en: str = "", max_tokens: int = 96) -> tuple[str, dict]:
    return _vision.caption(image_path, question_en, max_tokens)



def list_models() -> list[dict]:
    """给页面用的模型清单：标出哪一个是当前生效的。R62 起把训好的 LoRA 适配器也列进来。"""
    cur = (pick_model() or {}).get("path") if not _LORA_PIN else ""
    out = []
    for m in find_models():
        out.append({**m, "current": m["path"] == cur})
    try:
        from app import lora_train
        for a in lora_train.list_adapters():
            out.append({"path": a["dir"], "name": f"lora:{a['name']}", "gb":
                        round(sum(f.stat().st_size for f in Path(a["dir"]).glob("*")
                                  if f.is_file()) / 1024 ** 3, 3) if Path(a["dir"]).exists() else 0,
                        "vision": False, "lora": True, "base": a["base_model"],
                        "current": bool(_LORA_PIN) and _LORA_PIN == f"lora:{a['name']}"})
    except Exception as e:                        # 适配器表还没建 / 读不出来都不该影响模型列表
        logger.debug("lora adapters not listed: %s", e)
    return out


def use_model(name: str) -> dict:
    """换模型：只改选择并丢掉已加载实例，下一条消息才会真的重新加载（不阻塞这个请求）。"""
    global _PREFERRED, _LORA_PIN
    if (name or "").startswith("lora:"):
        from app import lora_train
        a = lora_train.get_adapter(name)
        if not a:
            raise KeyError("model_not_found")
        _PREFERRED = ""
        _LORA_PIN = f"lora:{a['name']}"
        _write_pin(_LORA_PIN)
        _runner.llm = None
        _runner.model = None
        _runner.error = ""
        return {"ok": True, "model": _LORA_PIN, "path": a["dir"], "lora": True}
    models = find_models()
    hit = None
    for m in models:
        if name and (name.lower() in m["name"].lower() or name.lower() == m["path"].lower()):
            hit = m
            break
    if not hit:
        raise KeyError("model_not_found")
    _PREFERRED = hit["name"]
    _LORA_PIN = ""
    _write_pin("")
    _runner.llm = None
    _runner.model = None
    _runner.error = ""
    return {"ok": True, "model": hit["name"], "path": hit["path"], "gb": hit["gb"]}


class _Embedder:
    """R29：同一个 GGUF 的第二种用法——拿句向量。

    为什么要单独一个实例：llama.cpp 的 embedding 模式在创建上下文时就定了 pooling，
    和聊天共用一个 Llama 对象要反复切换，容易把正在生成的对话打乱。
    1.5B-q4 再来一份约 1 GB 内存，换来"向量检索和对话互不影响"，值得。

    本机实测（qwen2.5-1.5b-instruct-q4_k_m，CPU）：
    - mean pooling：1536 维，4 句 543 ms，单句 ~440 ms；
    - 余弦整体偏高（0.84–0.94）且偏"房间/路线"那几类，单用很差；
    - last-token pooling 更差（12 例只对 1 例）；
    所以向量只作为**与字面相似度混合**的一路信号，见 `app/evolve.py`。
    """

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.llm = None
        self.model: dict | None = None
        self.error = ""
        self.dim = 0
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
            from llama_cpp import Llama, LLAMA_POOLING_TYPE_MEAN
            n_threads = int(os.getenv("AI_THREADS", "0")) or max(2, (os.cpu_count() or 4) - 2)
            self.llm = Llama(model_path=m["path"], n_ctx=512, n_batch=512,
                             embedding=True, pooling_type=LLAMA_POOLING_TYPE_MEAN,
                             n_threads=n_threads, verbose=False)
            self.model = m
            self.error = ""
            return self.llm
        except Exception as e:
            self.error = f"load_failed:{type(e).__name__}:{e}"
            logger.warning("embedder load failed: %s", e)
            return None

    def embed(self, texts: list[str]) -> list[list[float]]:
        with self.lock:
            llm = self.ensure()
            if llm is None:
                raise RuntimeError(self.error or "model_unavailable")
            t0 = time.time()
            out = llm.create_embedding([t[:256] for t in texts])
            vecs = []
            for d in out["data"]:
                v = d["embedding"]
                vecs.append(v[-1] if v and isinstance(v[0], list) else v)
            self.calls += 1
            self.last_ms = int((time.time() - t0) * 1000)
            self.dim = len(vecs[0]) if vecs else 0
            return vecs


_embedder = _Embedder()


def status() -> dict:
    m = pick_model()
    return {
        "enabled": _enabled(),
        "runtime": "llama-cpp-python" if _has_runtime() else "missing",
        "model": _LORA_PIN or (m or {}).get("name"),
        "lora": _LORA_PIN,
        "model_gb": 0.013 if _LORA_PIN else (m or {}).get("gb"),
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


def current_model_name() -> str:
    """当前**真正加载着**的权重名（没加载就退回默认选择）。meta 里报的是它，不是「我想用的那个」。"""
    if _LORA_PIN:
        return _LORA_PIN
    return (_runner.model or {}).get("name") or (pick_model() or {}).get("name") or ""


def chat(messages: list[dict], max_tokens: int = 192, temperature: float = 0.3,
         model: str = "") -> tuple[str, dict]:
    """返回 (文本, 运行信息)。任何异常都由调用方接住并降级，绝不把 500 抛给页面。"""
    t0 = time.time()
    want = model or _LORA_PIN
    if (want or "").startswith("lora:"):
        try:
            text = _lora_chat(messages, max_tokens, temperature, want)
            return text, {"ok": True, "model": want, "lora": True,
                          "elapsed_ms": int((time.time() - t0) * 1000), "error": ""}
        except Exception as e:
            return "", {"ok": False, "model": want, "lora": True,
                        "elapsed_ms": int((time.time() - t0) * 1000), "error": str(e)}
    try:
        text = _runner.chat(messages, max_tokens, temperature, model=model)
        return text, {"ok": True, "model": (_runner.model or {}).get("name"),
                      "elapsed_ms": int((time.time() - t0) * 1000), "error": "",
                      "load_ms": _runner.last_load_ms, "loads": _runner.loads}
    except Exception as e:
        return "", {"ok": False, "model": (_runner.model or {}).get("name"),
                    "elapsed_ms": int((time.time() - t0) * 1000), "error": str(e),
                    "load_ms": _runner.last_load_ms, "loads": _runner.loads}


def chat_stream(messages: list[dict], max_tokens: int = 192, temperature: float = 0.3,
                model: str = ""):
    """流式版本：逐段 yield 文本。异常以 RuntimeError 抛出，由调用方转成一条 `error` 事件。"""
    want = model or _LORA_PIN
    if (want or "").startswith("lora:"):
        from app import lora_serve
        try:
            yield from lora_serve.chat_stream(want, messages, max_tokens, temperature)
        except Exception as e:
            raise RuntimeError(f"lora_failed:{e}")
        return
    yield from _runner.chat_stream(messages, max_tokens, temperature, model=model)


def model_state(name: str = "") -> dict:
    """某个模型名在这台机器上的真实处境（页面要能说清「选了但没这个权重」）。"""
    if (name or "").startswith("lora:"):
        from app import lora_serve, lora_train
        a = lora_train.get_adapter(name)
        st = lora_serve.status()
        return {"name": name, "exists": bool(a), "pinned": True, "lora": True,
                "loaded": bool(a) and st.get("loaded")
                and str(st.get("key", "")).endswith(str(a.get("dir", "")))}
    if not name:
        cur = pick_model() or {}
        return {"name": cur.get("name"), "exists": bool(cur), "pinned": False,
                "loaded": _runner.llm is not None}
    m = resolve_model(name)
    return {"name": name, "exists": bool(m), "pinned": True,
            "loaded": bool(m) and _runner.llm is not None
            and (_runner.model or {}).get("path") == m["path"]}


# ---------------- 句向量（R29） ----------------

def embed_status() -> dict:
    return {"enabled": _enabled(), "loaded": _embedder.llm is not None,
            "model": (_embedder.model or {}).get("name"), "dim": _embedder.dim,
            "calls": _embedder.calls, "last_ms": _embedder.last_ms, "error": _embedder.error}


def embed_available() -> bool:
    if not _enabled():
        return False
    if _embedder.llm is not None:
        return True
    return _has_runtime() and pick_model() is not None


def embed(texts: list[str]) -> list[list[float]]:
    """句向量。长度为零时直接返回空表；异常由调用方接住并退回字面匹配。"""
    texts = [t for t in (texts or []) if (t or "").strip()]
    if not texts:
        return []
    return _embedder.embed(texts)
