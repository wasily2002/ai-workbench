"""插件沙箱（P2）：源码静态校验 + sim 插件独立进程执行（5s 超时）。

约束（docs/PLUGIN_SPEC.md §7）：
- 禁止 eval/exec 用户代码；
- 插件不得 import sqlite3 / app.db 直写数据库，也不得起子进程；
- sim 的 on_tick 在独立 python 进程运行，超时杀进程并写 plugin_events（由调用方落库）；
- 插件只"返回事件"，由平台写 world_events（世界状态权威在服务端）。

实现：subprocess + stdin/stdout JSON 帧（跨平台，避免 Windows spawn 重入 __main__）。
"""
import ast
import json
import logging
import os
import subprocess
import sys
import time

logger = logging.getLogger("workbench.plugin_sandbox")

BANNED_IMPORTS = {"sqlite3", "subprocess", "app.db", "ctypes", "socket"}
BANNED_CALLS = {"eval", "exec", "compile", "__import__"}
TIMEOUT_SEC = 5

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def validate_source(path):
    """静态检查插件入口：返回错误列表（空 = 通过）。"""
    errors = []
    if not os.path.exists(path):
        return ["entry_not_found"]
    try:
        src = open(path, encoding="utf-8", errors="replace").read()
        tree = ast.parse(src, filename=path)
    except SyntaxError as e:
        return [f"syntax_error:{e.lineno}"]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name in BANNED_IMPORTS or a.name.split(".")[0] in {"subprocess", "ctypes"}:
                    errors.append(f"banned_import:{a.name}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod in BANNED_IMPORTS or mod.startswith("app.db"):
                errors.append(f"banned_import:{mod}")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in BANNED_CALLS:
                errors.append(f"banned_call:{node.func.id}")
    seen, out = set(), []
    for e in errors:
        if e not in seen:
            seen.add(e)
            out.append(e)
    return out


def _load_module(entry):
    import importlib.util
    name = "wb_plugin_" + os.path.basename(entry).replace(".py", "")
    spec = importlib.util.spec_from_file_location(name, entry)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def cli_child():
    """子进程入口：stdin 读任务 JSON，stdout 写结果 JSON。"""
    payload = json.loads(sys.stdin.read() or "{}")
    entry = payload.get("entry")
    try:
        errs = validate_source(entry)
        if errs:
            print(json.dumps({"ok": False, "error": "banned_api:" + ",".join(errs)}))
            return
        mod = _load_module(entry)
        fn = getattr(mod, "on_tick", None)
        if not callable(fn):
            print(json.dumps({"ok": False, "error": "missing_on_tick"}))
            return
        ctx = {"tick_no": payload.get("tick_no") or 1,
               "root": _ROOT, "plugin_dir": os.path.dirname(entry)}
        try:
            res = fn(payload.get("world_id"), payload.get("now"),
                     payload.get("config") or {}, ctx)
        except TypeError:
            res = fn(payload.get("world_id"), payload.get("now"), payload.get("config") or {})
        print(json.dumps({"ok": True, "result": res}, ensure_ascii=False, default=str))
    except BaseException as e:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {str(e)[:300]}"}))


def run_on_tick(entry, world_id, now, config=None, tick_no=1, timeout=TIMEOUT_SEC,
                allowed_net=False):
    """独立进程跑一次 on_tick，返回 {ok, events, result, error, timed_out, elapsed_ms}。"""
    entry = os.path.abspath(entry)
    errs = validate_source(entry)
    if errs:
        return {"ok": False, "events": [], "error": "banned_api:" + ",".join(errs),
                "timed_out": False, "elapsed_ms": 0}
    cfg = config or {}
    if cfg.get("net_outbound") and not allowed_net:
        return {"ok": False, "events": [], "error": "permission_required:net:outbound",
                "timed_out": False, "elapsed_ms": 0}

    task = json.dumps({"entry": entry, "world_id": world_id, "now": now,
                       "config": cfg, "tick_no": tick_no}, ensure_ascii=False)
    env = dict(os.environ)
    env["PYTHONPATH"] = _ROOT + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    cmd = [sys.executable, "-I", "-c",
           "import sys; sys.path.insert(0, r'%s'); from app.plugin_sandbox import cli_child; cli_child()"
           % _ROOT]
    t0 = time.time()
    try:
        proc = subprocess.run(cmd, input=task.encode("utf-8"), capture_output=True,
                              timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return {"ok": False, "events": [], "error": "timeout", "timed_out": True,
                "elapsed_ms": int((time.time() - t0) * 1000), "timeout_sec": timeout}
    elapsed = int((time.time() - t0) * 1000)
    out = (proc.stdout or b"").decode("utf-8", "replace").strip()
    line = out.splitlines()[-1] if out else ""
    try:
        data = json.loads(line) if line else {"ok": False, "error": "no_output"}
    except json.JSONDecodeError:
        data = {"ok": False, "error": "bad_output:" + line[:200]}
    if not data.get("ok"):
        return {"ok": False, "events": [], "error": data.get("error", "failed"),
                "timed_out": False, "elapsed_ms": elapsed}
    res = data.get("result") or {}
    events = res.pop("events", []) if isinstance(res, dict) else []
    return {"ok": True, "events": events if isinstance(events, list) else [],
            "result": res if isinstance(res, dict) else {},
            "error": "", "timed_out": False, "elapsed_ms": elapsed}


def describe(entry):
    return {"entry": entry, "errors": validate_source(entry), "timeout_sec": TIMEOUT_SEC,
            "banned_imports": sorted(BANNED_IMPORTS)}
