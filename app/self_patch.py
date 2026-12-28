# -*- coding: utf-8 -*-
"""R195：AI 改自己代码的**补丁闸门**（self-patch gate）。

为什么 R194 没做、这轮才做：让 AI 自动写代码改自己，缺的不是「让它写」，是**闸门**。
没有闸门的自动改代码，等于把仓库交给一个不认错的人。这轮把闸门补齐，规则如下：

    一句指令 / 一段 edits
      → 校验（路径在允许范围内、原文片段**唯一**命中、片段不太短）
      → 在副本上验证（.py 编译；.html/.js/.css 结构检查）  ← 不碰正式文件
      → 用户点「确认应用」
      → 备份原文件 → 落盘 → 真文件再编译一遍 → 不过就自动回滚
      → 任何时刻可一键回滚到备份

为什么「原文片段必须唯一命中」是最硬的一条：find/replace 最危险的不是语法错，
而是**改错了地方**——同一段文字在文件里出现三次，AI 以为改的是第二处，实际改的是第一处，
这种错误编译器永远查不出来，只能靠「唯一命中」这条在入口挡掉。

范围：只允许 app/ hud/ scripts/ 三个目录里的文本文件；数据库迁移、密钥、打包产物一律拒绝。
"""
from __future__ import annotations

import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from app.db import get_conn

ROOT = Path(__file__).resolve().parent.parent
STORE = Path.home() / ".ai-workbench" / "patches"

ALLOW_ROOTS = ("app/", "hud/", "scripts/")
ALLOW_EXT = (".py", ".js", ".html", ".css", ".json", ".md", ".txt", ".sql")
# 这些即使落在允许目录里也不许自动改：库结构、密钥、打包中间产物
DENY_PARTS = ("/migrations/", "/_pkg/", "/.git/", "/node_modules/", ".env", ".pem", ".key",
              "secret", "credential")
MIN_FIND = 6          # 太短的片段（"x"、"\n"）会在多处命中，必须拒绝


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _check_path(rel: str) -> tuple[bool, str]:
    p = (rel or "").replace("\\", "/").strip()
    if not p:
        return False, "没给文件路径"
    if p.startswith("/") or re.match(r"^[A-Za-z]:", p):
        return False, "只接受仓库内的相对路径（如 app/web_search.py）"
    if ".." in p.split("/"):
        return False, "路径里不能有 .."
    if not any(p.startswith(r) for r in ALLOW_ROOTS):
        return False, "只允许改 %s 里的文件" % "、".join(r.rstrip("/") for r in ALLOW_ROOTS)
    if not p.endswith(ALLOW_EXT):
        return False, "只改文本文件（%s）" % " ".join(ALLOW_EXT)
    low = "/" + p.lower()
    for bad in DENY_PARTS:
        if bad in low:
            return False, "含「%s」的路径不走自动补丁（库结构/密钥/打包产物要人工改）" % bad.strip("/")
    if not (ROOT / p).exists():
        return False, "文件不存在：%s" % p
    return True, ""


def _read_raw(path: Path) -> str:
    with open(path, "r", encoding="utf-8", newline="") as f:
        return f.read()


def _write_raw(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def _norm_edits(edits) -> tuple[list[dict], list[str]]:
    out, errs = [], []
    if not isinstance(edits, (list, tuple)):
        return [], ["edits 必须是一个数组"]
    for i, e in enumerate(edits, 1):
        if not isinstance(e, dict):
            errs.append("第 %d 项不是对象" % i)
            continue
        rel = str(e.get("path") or "").strip()
        find = e.get("find")
        repl = e.get("replace")
        if find is None or repl is None:
            errs.append("第 %d 项缺少 find / replace" % i)
            continue
        ok, why = _check_path(rel)
        if not ok:
            errs.append("第 %d 项：%s" % (i, why))
            continue
        if len(str(find)) < MIN_FIND:
            errs.append("第 %d 项：原文片段太短（至少 %d 字），容易改错地方" % (i, MIN_FIND))
            continue
        out.append({"path": rel.replace("\\", "/"), "find": str(find), "replace": str(repl)})
    return out, errs


def _stat(rel: str, find: str) -> tuple[int, str]:
    """原文片段在文件里出现几次。0 或 >1 都必须拒绝。"""
    try:
        txt = _read_raw(ROOT / rel)
    except Exception as e:
        return -1, "%s: %s" % (type(e).__name__, e)
    n = txt.count(find)
    return n, ""


# ------------------------------------------------------------------ 提案
def propose(edits, why: str = "", session_id: int | None = None,
            source_text: str = "") -> dict:
    ok_edits, errs = _norm_edits(edits)
    if not ok_edits:
        return {"ok": False, "error": "bad_edits", "detail": "；".join(errs[:4])}
    for e in ok_edits:
        n, err = _stat(e["path"], e["find"])
        if err:
            return {"ok": False, "error": "read_failed", "detail": err}
        if n == 0:
            return {"ok": False, "error": "find_not_found",
                    "detail": "「%s」里找不到要替换的原文（一字不差地贴过来，包括缩进）" % e["path"]}
        if n > 1:
            return {"ok": False, "error": "find_not_unique", "n": n,
                    "detail": "「%s」里这段原文出现 %d 次，改哪一处都可能是错的。"
                              "把范围放大一点（多带一行上下文）再来。" % (e["path"], n)}
    with get_conn() as c:
        cur = c.execute(
            "INSERT INTO self_patch(why, edits_json, status, session_id, source_text, created_at) "
            "VALUES (?,?,'proposed',?,?,?)",
            (why, json.dumps(ok_edits, ensure_ascii=False), session_id, source_text, _now()))
        c.commit()
        pid = cur.lastrowid
    return {"ok": True, "patch": get(pid), "warnings": errs}


def _row(r) -> dict:
    return {"id": r["id"], "why": r["why"], "status": r["status"],
            "edits": json.loads(r["edits_json"] or "[]"),
            "verify": json.loads(r["verify_json"] or "null"),
            "backup_dir": r["backup_dir"], "session_id": r["session_id"],
            "source_text": r["source_text"], "created_at": r["created_at"],
            "applied_at": r["applied_at"], "rolled_back_at": r["rolled_back_at"]}


def get(pid: int) -> dict | None:
    with get_conn() as c:
        r = c.execute("SELECT * FROM self_patch WHERE id=?", (pid,)).fetchone()
    return _row(r) if r else None


def listing(status: str = "", limit: int = 20) -> list[dict]:
    with get_conn() as c:
        if status:
            rows = c.execute("SELECT * FROM self_patch WHERE status=? ORDER BY id DESC LIMIT ?",
                             (status, limit)).fetchall()
        else:
            rows = c.execute("SELECT * FROM self_patch ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [_row(r) for r in rows]


# ------------------------------------------------------------------ 验证（在副本上，不碰正式文件）
def _balanced(text: str) -> tuple[bool, str]:
    """粗查括号/引号平衡。不是真语法检查，但能挡掉一大半手抖。"""
    pairs = {"(": ")", "[": "]", "{": "}"}
    stack, in_s, q = [], False, ""
    esc = False
    for ch in text:
        if in_s:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == q:
                in_s = False
            continue
        if ch in "'\"`":
            in_s, q = True, ch
            continue
        if ch in pairs:
            stack.append(ch)
        elif ch in pairs.values():
            if not stack or pairs[stack.pop()] != ch:
                return False, "括号不配对（多了一个 %s）" % ch
    if stack:
        return False, "括号没闭合（%s）" % "".join(stack[-3:])
    return True, ""


def verify(pid: int) -> dict:
    """把改动**先在临时副本里展开放一遍**，语法/结构过了才允许落盘。"""
    it = get(pid)
    if not it:
        return {"ok": False, "error": "not_found"}
    rep = []
    allok = True
    with tempfile.TemporaryDirectory(prefix="wbpatch_") as td:
        for i, e in enumerate(it["edits"], 1):
            rel = e["path"]
            n, err = _stat(rel, e["find"])
            item = {"i": i, "path": rel, "hits": n, "pass": False, "detail": ""}
            if err:
                item["detail"] = err
                allok = False
                rep.append(item)
                continue
            if n != 1:
                item["detail"] = "原文命中 %d 次（必须恰好 1 次）" % n
                allok = False
                rep.append(item)
                continue
            src = _read_raw(ROOT / rel)
            new = src.replace(e["find"], e["replace"])     # count=1 已由唯一命中保证
            tmp = Path(td) / ("f%d%s" % (i, Path(rel).suffix))
            _write_raw(tmp, new)
            ok, why = True, ""
            if rel.endswith(".py"):
                try:
                    py_compile.compile(str(tmp), doraise=True, cfile=str(tmp) + ".pyc")
                except py_compile.PyCompileError as ex:
                    tail = [x.strip() for x in str(ex).split("\n") if x.strip()]
                    ok, why = False, "语法错误：" + (tail[-1][:180] if tail else "编译失败")
                except Exception as ex:
                    ok, why = False, "%s: %s" % (type(ex).__name__, ex)
            elif rel.endswith((".js", ".html", ".css")):
                ok, why = _balanced(new)
            item["pass"], item["detail"] = ok, why
            if not ok:
                allok = False
            rep.append(item)
    with get_conn() as c:
        c.execute("UPDATE self_patch SET verify_json=?, status=? WHERE id=?",
                  (json.dumps({"ok": allok, "items": rep, "at": _now()}, ensure_ascii=False),
                   "verified" if allok else "proposed", pid))
        c.commit()
    return {"ok": allok, "patch_id": pid, "items": rep}


# ------------------------------------------------------------------ 落盘（备份 → 写 → 再编译 → 失败自动回滚）
def _backup(pid: int, it: dict) -> Path:
    d = STORE / str(pid)
    d.mkdir(parents=True, exist_ok=True)
    for e in it["edits"]:
        rel = e["path"]
        dst = d / rel.replace("/", "__")
        shutil.copy2(str(ROOT / rel), str(dst))
    (d / "edits.json").write_text(json.dumps(it["edits"], ensure_ascii=False, indent=1),
                                 encoding="utf-8")
    return d


def apply(pid: int, confirm: bool = False) -> dict:
    """确认落盘。必须先 verify 通过；落盘后再编译一遍，不过就自动回滚。"""
    if not confirm:
        return {"ok": False, "error": "need_confirm",
                "detail": "改的是工作台自己的代码，要你点确认才动"}
    it = get(pid)
    if not it:
        return {"ok": False, "error": "not_found"}
    if it["status"] == "applied":
        return {"ok": False, "error": "already_applied"}
    if it["status"] != "verified":
        v = verify(pid)
        if not v.get("ok"):
            return {"ok": False, "error": "verify_failed", "items": v.get("items")}

    bdir = _backup(pid, it)
    written, post = [], []
    try:
        for e in it["edits"]:
            p = ROOT / e["path"]
            src = _read_raw(p)
            if src.count(e["find"]) != 1:
                raise RuntimeError("%s 在备份后又被改过（原文已不唯一），停下" % e["path"])
            _write_raw(p, src.replace(e["find"], e["replace"]))
            written.append(e["path"])
        # 落盘后再校一遍：用的是**真实文件**，不是副本
        for rel in written:
            if not rel.endswith(".py"):
                continue
            try:
                py_compile.compile(str(ROOT / rel), doraise=True,
                                   cfile=str(Path(tempfile.gettempdir()) / "wbcheck.pyc"))
                post.append({"path": rel, "pass": True})
            except py_compile.PyCompileError as ex:
                tail = [x.strip() for x in str(ex).split("\n") if x.strip()]
                post.append({"path": rel, "pass": False,
                             "detail": (tail[-1][:200] if tail else "编译失败")})
        if any(not x["pass"] for x in post):
            raise RuntimeError("落盘后编译不过")
    except Exception as ex:
        for rel in written:               # 自动回滚：从备份逐个还原
            try:
                shutil.copy2(str(bdir / rel.replace("/", "__")), str(ROOT / rel))
            except Exception:
                pass
        with get_conn() as c:
            c.execute("UPDATE self_patch SET status='failed', backup_dir=? WHERE id=?",
                      (str(bdir), pid))
            c.commit()
        return {"ok": False, "error": "apply_failed", "detail": str(ex)[:300],
                "rolled_back": written, "post": post}

    with get_conn() as c:
        c.execute("UPDATE self_patch SET status='applied', backup_dir=?, applied_at=? WHERE id=?",
                  (str(bdir), _now(), pid))
        c.commit()
    return {"ok": True, "patch_id": pid, "files": written, "post": post,
            "backup_dir": str(bdir), "restart_required": True,
            "detail": "已写入 %d 个文件并编译通过。重启 8013 后生效；不满意可一键回滚。" % len(written)}


def rollback(pid: int) -> dict:
    it = get(pid)
    if not it:
        return {"ok": False, "error": "not_found"}
    if it["status"] != "applied":
        return {"ok": False, "error": "not_applied"}
    bdir = Path(it["backup_dir"] or "")
    if not bdir.exists():
        return {"ok": False, "error": "backup_missing"}
    done = []
    for e in it["edits"]:
        rel = e["path"]
        src = bdir / rel.replace("/", "__")
        if not src.exists():
            return {"ok": False, "error": "backup_incomplete", "path": rel}
        shutil.copy2(str(src), str(ROOT / rel))
        done.append(rel)
    with get_conn() as c:
        c.execute("UPDATE self_patch SET status='rolled_back', rolled_back_at=? WHERE id=?",
                  (_now(), pid))
        c.commit()
    return {"ok": True, "patch_id": pid, "files": done,
            "detail": "已从备份恢复 %d 个文件，重启后回到改动前。" % len(done)}


def reject(pid: int) -> dict:
    with get_conn() as c:
        c.execute("UPDATE self_patch SET status='rejected' WHERE id=? AND status IN ('proposed','verified')",
                  (pid,))
        c.commit()
    return {"ok": True, "patch_id": pid, "status": "rejected"}


# ------------------------------------------------------------------ 对话入口：从一句话里认出「改代码」
# 只认**显式的**改写句式。宁可漏，也不能把「以后我说出货就是报表」这种话当补丁。
RE_PATCH = re.compile(
    r"(?:改代码|改一下代码|打个补丁|补丁|patch)\s*[:：]?\s*([^\n]+)", re.I)


def try_parse(text: str) -> dict | None:
    """「打个补丁：app/x.py 把 `A` 换成 `B`」→ 一条提案（不落库）。

    只支持一段 find/replace：多段要么走 API 的 edits 数组，要么说两次。
    这样它就不是「自由写代码」，而是「按你给的定位替换」——能被唯一命中规则验住。
    """
    m = RE_PATCH.search(text or "")
    if not m:
        return None
    body = m.group(1).strip()
    pm = re.search(r"([A-Za-z0-9_.\-/]+\.(?:py|js|html|css|json|md|sql))", body)
    if not pm:
        return {"ok": False, "error": "need_path",
                "detail": "告诉我改哪个文件（例如 app/ai_copilot.py）。"}
    path = pm.group(1)
    fm = re.search(r"把\s*[「\"'“`]{1}([\s\S]+?)[」\"'”`]{1}\s*(?:换成|改为|替换成|改成)\s*"
                   r"[「\"'“`]{1}([\s\S]+?)[」\"'”`]{1}", body)
    if not fm:
        return {"ok": False, "error": "need_quotes",
                "detail": "用引号把原文和新文夹起来我才敢动：把「原文」换成「新文」。"}
    return {"kind": "patch", "path": path, "find": fm.group(1), "replace": fm.group(2),
            "why": body[:120]}


def propose_from_text(text: str, session_id: int | None = None) -> dict:
    p = try_parse(text)
    if not p or p.get("error"):
        return {"ok": False, **(p or {"error": "not_a_patch"})}
    return propose([{"path": p["path"], "find": p["find"], "replace": p["replace"]}],
                   why=p["why"], session_id=session_id, source_text=text)


def summary() -> dict:
    with get_conn() as c:
        rows = c.execute("SELECT status, COUNT(*) n FROM self_patch GROUP BY status").fetchall()
    by = {r["status"]: r["n"] for r in rows}
    return {"proposed": by.get("proposed", 0), "verified": by.get("verified", 0),
            "applied": by.get("applied", 0), "failed": by.get("failed", 0),
            "rolled_back": by.get("rolled_back", 0), "rejected": by.get("rejected", 0)}
