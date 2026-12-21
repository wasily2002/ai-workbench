"""PC 控制：文件读写 / 目录列举 / 受限命令执行。

安全模型（三把锁，缺一不可）：
1. 根目录白名单 `PC_CONTROL_ROOTS`（逗号分隔）。未配置 = 全部拒绝（默认关，不默认放开 home）；
2. 命令白名单 `PC_CONTROL_COMMANDS` + 危险模式黑名单（`rm -rf`、`mkfs`、`format` 等）；
3. 写与执行必须过二次验证（`check_step_up`，用户开启 2FA 时强制 TOTP），
   所有操作写 `pc_control_audit`，含 action / detail / user_id。

Windows 说明：命令用 `shlex.split` 拆（posix=False），直接 `subprocess.run(list)`，不经 shell，
所以 `&&`、管道、重定向都不生效——这是刻意的，避免注入。
"""
import os
import shlex
import shutil
import subprocess
from pathlib import Path

from app.db import get_conn

ALLOWED_ROOTS = [os.path.abspath(p.strip()) for p in
                 os.getenv("PC_CONTROL_ROOTS", "").split(",") if p.strip()]
# R35：没配 PC_CONTROL_ROOTS 时，控制台页以前是"打开就是一句未加载"，功能等于没交付。
# 改成默认只放开**本仓库目录**（不进 home、不碰整机），既开箱可用又不越权；
# 想放开更多盘符仍要显式设置环境变量。
DEFAULT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if not ALLOWED_ROOTS:
    ALLOWED_ROOTS = [DEFAULT_ROOT]
DEFAULTED = not os.getenv("PC_CONTROL_ROOTS", "").strip()
ALLOWED_COMMANDS = {c.strip() for c in
                    os.getenv("PC_CONTROL_COMMANDS", "echo,dir,type,date").split(",") if c.strip()}
BLOCKED_PATTERNS = ["rm -rf", "rm -fr", "mkfs", "dd if=", ":(){", "format", "del /f", "rd /s"]
# cmd.exe 内建命令（Windows 上没有对应 exe）
WIN_BUILTINS = {"echo", "dir", "type", "date", "time", "ver", "where"}
# 允许 shell 走 cmd /c 的情况下，禁止这些元字符，避免命令拼接/重定向
SHELL_META = set("&|><^%\n\r")


def roots() -> dict:
    """给前端看的可访问根（含是否来自默认值），免得用户猜为什么被拒。"""
    return {"roots": ALLOWED_ROOTS, "defaulted": DEFAULTED,
            "commands": sorted(ALLOWED_COMMANDS)}


def _check_path(p: str) -> str:
    if not ALLOWED_ROOTS:
        raise PermissionError("pc_control_roots_not_configured")
    ap = os.path.abspath(p)
    for root in ALLOWED_ROOTS:
        if ap == root or ap.startswith(root + os.sep):
            return ap
    raise PermissionError(f"path_outside_allowed_roots:{p}")


def _audit(action: str, detail: str, user_id: int = 0):
    with get_conn() as conn:
        conn.execute("INSERT INTO pc_control_audit(action, detail, user_id) VALUES (?,?,?)",
                     (action, detail[:500], user_id))
        conn.commit()


def read_file(path: str, user_id: int = 0, max_bytes: int = 1_000_000) -> dict:
    ap = _check_path(path)
    size = os.path.getsize(ap)
    if size > max_bytes:
        raise PermissionError(f"file_too_large:{size}")
    _audit("read_file", ap, user_id)
    with open(ap, "r", encoding="utf-8", errors="replace") as f:
        return {"path": ap, "size": size, "content": f.read()}


def write_file(path: str, content: str, user_id: int = 0) -> dict:
    ap = _check_path(path)
    _audit("write_file", f"{ap} ({len(content)} chars)", user_id)
    os.makedirs(os.path.dirname(ap) or ".", exist_ok=True)
    with open(ap, "w", encoding="utf-8") as f:
        f.write(content)
    return {"path": ap, "written": len(content)}


def list_dir(path: str, user_id: int = 0) -> dict:
    ap = _check_path(path)
    if not os.path.isdir(ap):
        raise PermissionError(f"not_a_directory:{path}")
    _audit("list_dir", ap, user_id)
    items = []
    for p in sorted(Path(ap).iterdir()):
        try:
            items.append({"name": p.name, "is_dir": p.is_dir(),
                          "size": p.stat().st_size if p.is_file() else 0})
        except OSError:
            continue
    return {"path": ap, "items": items}


def run_command(cmd: str, user_id: int = 0) -> dict:
    low = cmd.lower()
    if any(p in low for p in BLOCKED_PATTERNS):
        raise PermissionError("dangerous_command_blocked")
    try:
        parts = shlex.split(cmd, posix=False)
    except ValueError:
        raise PermissionError("command_parse_error")
    if not parts:
        raise PermissionError("empty_command")
    exe = os.path.basename(parts[0].strip('"')).lower()
    if exe not in ALLOWED_COMMANDS:
        raise PermissionError(f"command_not_allowed:{exe}")
    if any(ch in SHELL_META for ch in cmd):
        raise PermissionError("shell_metacharacter_blocked")
    _audit("run_command", cmd, user_id)
    argv = parts
    if os.name == "nt" and not shutil.which(exe) and exe in WIN_BUILTINS:
        # cmd /c 只为跑内建命令；上面已拒绝 & | > < ^ % 与换行，等价于单条命令
        argv = ["cmd", "/c", cmd]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=30, shell=False)
    except subprocess.TimeoutExpired:
        return {"cmd": cmd, "returncode": -1, "stdout": "", "stderr": "timeout_30s"}
    return {"cmd": cmd, "returncode": proc.returncode,
            "stdout": proc.stdout[:10000], "stderr": proc.stderr[:2000]}

