"""群里的编码代理（R53）：让 AI 员工能像 Codex 那样在本机仓库里读、改、跑。

用户要复刻的那个视频，本质是「把编程代理拉进群，@ 它就把活干完」。
这里把它落到本机仓库上，四条底线：

1. **改文件前必须备份**，并且回一份 diff —— 群里说「改好了」但看不出改了什么的，不算交付；
2. **命令只跑白名单**（git / python / node / npm / pytest），带管道重定向的一律拒绝；
   群聊是个聊天框，不是终端，一句 `@AI 跑个 rm -rf` 不该把项目删了；
3. **超时与截断**：60 s 上限、输出留 4 KB —— 卡住的命令会把整个群聊堵死；
4. **一切落在仓库根内**（`WORKBENCH_REPO`，默认 `D:\\wasily-work\\ai-workbench`），
   路径校验复用 `fs_edit` 的授权根，不另开一条能绕出去的通道。
"""

from __future__ import annotations

import difflib
import os
import re
import shlex
import subprocess
from pathlib import Path

from app import fs_edit

MAX_OUT = 4000
TIMEOUT = 60

# 允许的命令（按第一个词判断）。刻意不含 del/rm/powershell/cmd/format 这类
ALLOWED = {"git", "python", "python3", "py", "node", "npm", "npx", "pytest", "dir", "type"}
# 任何一处出现这些字符就不跑：管道、重定向、串联、子命令、通配破坏
FORBIDDEN = re.compile(r"[|&;<>`$\n\r]|\$\(|\.\./\.\.")

_ENV_REPO = "WORKBENCH_REPO"


def repo_root() -> Path:
    raw = os.getenv(_ENV_REPO, "").strip()
    p = Path(raw) if raw else Path(r"D:\wasily-work\ai-workbench")
    try:
        return p.resolve()
    except OSError:
        return p


def _inside(p: Path) -> Path:
    """把路径钉在仓库根内。给的是相对路径就按仓库根解析——群里没人会打全路径。"""
    root = repo_root()
    q = Path(p)
    if not q.is_absolute():
        q = root / q
    try:
        q = q.resolve()
    except OSError:
        pass
    if not (q == root or root in q.parents):
        raise fs_edit.FsError("outside_repo", f"只能改仓库里的文件：{q}")
    return q


def _rel(p: Path) -> str:
    try:
        return str(p.resolve().relative_to(repo_root())).replace("\\", "/")
    except Exception:
        return str(p)


def _diff(before: str, after: str, name: str) -> tuple[str, int, int]:
    a = before.splitlines(keepends=True)
    b = after.splitlines(keepends=True)
    lines = list(difflib.unified_diff(a, b, fromfile=f"a/{name}", tofile=f"b/{name}", n=2))
    added = sum(1 for l in lines if l.startswith("+") and not l.startswith("+++"))
    removed = sum(1 for l in lines if l.startswith("-") and not l.startswith("---"))
    return "".join(lines), added, removed


def read(path: str, start: int = 1, lines: int = 120) -> dict:
    p = _inside(path)
    if not p.exists():
        raise fs_edit.FsError("not_found", f"仓库里没有这个文件：{_rel(p)}")
    if p.is_dir():
        items = sorted(x.name + ("/" if x.is_dir() else "") for x in p.iterdir())[:80]
        return {"path": _rel(p), "dir": True, "items": items,
                "text": f"{_rel(p)}/ 下有 {len(items)} 项：\n" + "\n".join(items)}
    raw = p.read_text(encoding="utf-8", errors="replace").splitlines()
    sl = raw[max(0, start - 1): max(0, start - 1) + max(1, lines)]
    body = "\n".join(f"{start + i:>4}  {t}" for i, t in enumerate(sl))
    return {"path": _rel(p), "dir": False, "total": len(raw),
            "text": f"{_rel(p)}（共 {len(raw)} 行，下面是第 {start}–{start + len(sl) - 1} 行）\n{body}"}


def edit(path: str, find: str = "", replace: str = "", content: str | None = None) -> dict:
    """改文件：给了 content 就整篇覆盖，否则按 find→replace 换第一次出现的那一段。

    先备份（fs_edit 的 write_text 自带），再回 diff —— 群里至少要能看见「改了 3 行、删了 1 行」。
    """
    p = _inside(path)
    if not p.exists():
        raise fs_edit.FsError("not_found", f"仓库里没有这个文件：{_rel(p)}")
    before = p.read_text(encoding="utf-8", errors="replace")
    if content is not None:
        after = content
    else:
        if not find:
            raise fs_edit.FsError("find_required", "要改文件得告诉我改哪一段（find / replace）")
        if find not in before:
            raise fs_edit.FsError("find_not_found", f"在 {_rel(p)} 里没找到这段文字：{find[:60]}")
        after = before.replace(find, replace, 1)
    if after == before:
        return {"path": _rel(p), "changed": False, "diff": "", "added": 0, "removed": 0,
                "text": f"{_rel(p)} 没有变化（要替换的内容和原来一样）"}
    fs_edit.write_text(str(p), after, actor="group-ai")
    d, added, removed = _diff(before, after, _rel(p))
    return {"path": _rel(p), "changed": True, "diff": d[:6000], "added": added, "removed": removed,
            "text": f"已改 {_rel(p)}：+{added} / -{removed} 行（原文件已备份，可在「文件 → 历史」里回滚）"}


def run(cmd: str, timeout: int = TIMEOUT) -> dict:
    """跑一条白名单命令。拒绝管道/重定向/串联，超时与输出都有上限。"""
    cmd = (cmd or "").strip()
    if not cmd:
        raise fs_edit.FsError("cmd_required", "要跑什么命令？")
    if FORBIDDEN.search(cmd):
        raise fs_edit.FsError("forbidden_chars",
                              "群里不跑带管道、重定向或串联的命令（| & ; > < ` $ 换行）")
    try:
        parts = shlex.split(cmd, posix=False)
    except ValueError as e:
        raise fs_edit.FsError("bad_cmd", f"命令解析不了：{e}")
    if not parts:
        raise fs_edit.FsError("cmd_required", "要跑什么命令？")
    head = parts[0].strip('"').lower()
    head = re.split(r"[\\/]", head)[-1]
    if head not in ALLOWED:
        raise fs_edit.FsError("not_allowed",
                              f"只允许 {'/'.join(sorted(ALLOWED))}，不跑：{parts[0]}")
    # pytest 走仓库自己的虚拟环境，否则跑的是系统 python，依赖全缺
    if head in ("pytest",) and os.name == "nt":
        py = repo_root() / ".venv" / "Scripts" / "python.exe"
        if py.exists():
            parts = [str(py), "-m", "pytest"] + parts[1:]
    try:
        r = subprocess.run(parts, cwd=str(repo_root()), capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return {"ok": False, "cmd": cmd, "code": None, "out": "",
                "text": f"`{cmd}` 超过 {timeout}s 还没结束，已中止"}
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    cut = len(out) > MAX_OUT
    out = out[:MAX_OUT] + ("\n…（输出截断）" if cut else "")
    ok = r.returncode == 0
    return {"ok": ok, "cmd": cmd, "code": r.returncode, "out": out,
            "text": f"`{cmd}` → 退出码 {r.returncode}\n{out or '（没有输出）'}"}


def git_status() -> dict:
    """仓库现在什么状态：改了哪些文件。群里说「你改了什么」时就靠这个回答。"""
    r = subprocess.run(["git", "status", "--porcelain=v1", "-b"], cwd=str(repo_root()),
                       capture_output=True, text=True, timeout=TIMEOUT,
                       encoding="utf-8", errors="replace")
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    if not out:
        return {"text": "仓库是干净的，没有未提交的改动", "branch": None, "files": []}
    lines = [l for l in out.splitlines() if l.strip()]
    branch = lines[0][3:] if lines and lines[0].startswith("##") else None
    files = [l for l in lines if not l.startswith("##")]
    return {"branch": branch, "files": files,
            "text": (f"仓库 {branch or ''} 有 {len(files)} 个文件待提交：\n" + "\n".join(files[:20])).strip()}
