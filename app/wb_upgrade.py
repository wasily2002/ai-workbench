# -*- coding: utf-8 -*-
"""R194：工作台升级（版本 / 查更新 / 应用更新）。

三条原则：
1. **只读的「查」可以随时做**（git fetch + 比较），不改任何文件；
2. **「升」必须显式确认**，并且工作区有未提交改动时**拒绝升级** —— 那是用户自己的活，
   不能被一次 pull 冲掉或搞出冲突；
3. 只用 `--ff-only`：能快进就快进，不能就停下来说明原因，绝不自动 merge / rebase / stash。
   升级后需要重启服务才加载新代码，这里只提示，不替你重启（重启会中断正在跑的东西）。
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GIT = shutil.which("git") or r"C:\Program Files\Git\cmd\git.exe"


def _git(*args: str, timeout: int = 45) -> tuple[int, str]:
    try:
        p = subprocess.run([GIT, *args], cwd=str(ROOT), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except FileNotFoundError:
        return 127, "找不到 git 可执行文件"
    except subprocess.TimeoutExpired:
        return 124, "git 超时（%ss）" % timeout
    except Exception as e:
        return 1, f"{type(e).__name__}: {e}"


def _latest_doc_round() -> str:
    """docs/R*.md 里最新的轮次号，用来给人看「这台机器现在是哪一轮」。"""
    try:
        best = 0
        for p in (ROOT / "docs").glob("R*_REPORT.md"):
            num = "".join(ch for ch in p.name[1:].split("_")[0] if ch.isdigit())
            if num.isdigit():
                best = max(best, int(num))
        return "R%d" % best if best else ""
    except Exception:
        return ""


def dirty_count() -> int:
    code, out = _git("status", "--porcelain")
    if code != 0:
        return -1
    return len([ln for ln in out.splitlines() if ln.strip()])


def version_info() -> dict:
    _, commit = _git("rev-parse", "HEAD")
    _, short = _git("rev-parse", "--short", "HEAD")
    _, date = _git("log", "-1", "--format=%cI")
    _, subject = _git("log", "-1", "--format=%s")
    _, branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    return {"ok": True, "round": _latest_doc_round(),
            "commit": commit.strip()[:40], "short": short.strip(),
            "date": date.strip(), "subject": subject.strip(),
            "branch": branch.strip(), "dirty": dirty_count(),
            "remote": "ssh://git@ssh.github.com:443/wasily2002/ai-workbench.git",
            "restart_hint": "升级只改磁盘文件；要让新代码生效需要重启 8013 服务。"}


def check() -> dict:
    """查有没有新版本。只 fetch，不动工作区。"""
    code, out = _git("fetch", "--quiet", "origin", "main", timeout=60)
    if code != 0:
        return {"ok": False, "error": "fetch_failed", "detail": out.strip()[:300],
                "hint": "网络或 SSH 不通时查不了更新；离线也能照常用工作台。"}
    _, local = _git("rev-parse", "HEAD")
    _, remote = _git("rev-parse", "origin/main")
    behind = ahead = 0
    c2, cnt = _git("rev-list", "--left-right", "--count", "HEAD...origin/main")
    if c2 == 0 and cnt.strip():
        parts = cnt.split()
        if len(parts) == 2:
            ahead, behind = int(parts[0]), int(parts[1])
    _, log = _git("log", "HEAD..origin/main", "--format=%h %s", "-8")
    return {"ok": True, "local": local.strip()[:40], "remote": remote.strip()[:40],
            "behind": behind, "ahead": ahead,
            "updates": [ln for ln in log.splitlines() if ln.strip()],
            "dirty": dirty_count(),
            "can_apply": behind > 0 and dirty_count() == 0}


def apply(confirm: bool = False) -> dict:
    """应用更新（快进合并）。必须 confirm=true；工作区脏就拒绝。"""
    if not confirm:
        return {"ok": False, "error": "need_confirm",
                "detail": "升级会改磁盘上的代码，要你点确认才动"}
    d = dirty_count()
    if d != 0:
        return {"ok": False, "error": "dirty_workspace", "dirty": d,
                "detail": "工作区有 %d 处未提交改动，先提交或撤掉再升级——否则会和更新的文件冲突。" % d}
    c0, _ = _git("fetch", "--quiet", "origin", "main", timeout=60)
    if c0 != 0:
        return {"ok": False, "error": "fetch_failed"}
    code, out = _git("pull", "--ff-only", "origin", "main", timeout=120)
    if code != 0:
        return {"ok": False, "error": "pull_failed", "detail": out.strip()[:400],
                "hint": "不是快进历史（本地有别的提交）时不会硬合；需要人工处理分支。"}
    info = version_info()
    return {"ok": True, "pulled": True, "log": out.strip()[:400],
            "commit": info["short"], "restart_required": True,
            "detail": "代码已更新到 %s。重启 8013 服务后新代码才生效。" % info["short"]}
