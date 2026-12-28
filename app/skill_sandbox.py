# -*- coding: utf-8 -*-
"""R197：技能沙箱 —— 从 GitHub 拉下来，本机实测，过得去才入库。

R193 能做到「搜到并采纳」，但采纳靠人眼看一眼描述。问题是：**描述好看不等于能跑**。
一个仓库可能 3000 星、描述完全对上，实际是 TypeScript 前端、或者依赖 torch、
或者在 import 时就 `os.system("curl ... | sh")`。这种项目采纳进来，AI 每次调它都失败，
用户只会觉得「AI 很蠢」——蠢的不是模型，是入口没把关。

所以这里补的是**入口把关**，三步：

    1. 拉：codeload zip，限 20 MB（HEAD 先问大小，超了不下载）
    2. 测：解到 ~/.ai-workbench/sandbox/skills/<slug>/ 里
         · 全部 .py 逐个 py_compile（语法过不过）
         · 静态扫危险调用（os.system / rm -rf / 写 ~/.ssh / 动态执行 + 外传）
         · 依赖清单过大或含重型 ML 库 → 直接判死（本机装不上）
         · 若仓库自带 self-test / 有 __main__ 入口，在**断网子进程**里跑 30 秒
    3. 判：usable / needs_review / reject，每条都给可读理由

判完不自动入库：`promote()` 只搬运目录 + 登记，是否真进 AI 技能表由调用方决定
（对话里是用户点确认，插件页是点按钮）。这条边界和 R194/R195 一致——AI 可以自己
做判断，但不能自己给自己装插件。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

# 沙箱与正式技能库都放 D 盘（R197.1 用户要求）：C 盘常态只剩 0.5 GB 左右，而第三方仓库
# 一解压就是几十 MB，继续留在 C 盘迟早把系统盘撑爆（R197 就撞过一次 no space on device）。
# 要换位置设 WB_SKILL_HOME，例如外接盘或网络盘。
SKILL_HOME = Path(os.getenv("WB_SKILL_HOME") or r"D:\ai-workbench")
BOX = SKILL_HOME / "sandbox" / "skills"
STORE = SKILL_HOME / "skills"
# 沙箱里的东西只是「体检过的半成品」，留 7 天足够回看，超期自动清（见 gc()）
KEEP_DAYS = 7
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

MAX_ZIP = 20 * 1024 * 1024        # 20 MB：再大就不是「一个技能」了
MAX_UNZIP = 60 * 1024 * 1024
MAX_FILES = 1200
PROBE_TIMEOUT = 30

# 本机装得上 / 装不上的分界：这几个一出现，就别指望在 8013 这个进程里 import 得动
HEAVY_DEPS = ("torch", "tensorflow", "jax", "vllm", "transformers", "onnxruntime",
              "cuda", "triton", "deepspeed", "faiss", "sentence-transformers")
# 危险调用：命中了不代表一定是恶意的，但**必须**让人看见，不能静默采纳
DANGER = [
    ("os.system", "直接执行 shell"),
    ("subprocess", "起子进程"),
    ("rm -rf", "删目录"),
    ("shutil.rmtree", "删目录"),
    ("eval(", "动态执行字符串"),
    ("exec(", "动态执行字符串"),
    ("__import__(", "动态导入"),
    ("pickle.loads", "反序列化任意对象"),
    ("base64.b64decode", "解码后再执行是常见藏法"),
    (".ssh", "碰 ssh 目录"),
    ("id_rsa", "碰私钥"),
    ("crontab", "改定时任务"),
    ("chmod 777", "放宽权限"),
    ("socket.socket", "自己开监听"),
    ("requests.post", "往外传数据"),
    ("urllib.request", "往外发请求"),
]
REQ_FILES = ("requirements.txt", "requirements-dev.txt", "pyproject.toml", "setup.py",
             "Pipfile", "environment.yml")
ENTRY_HINTS = ("self-test", "selftest", "self_test", "examples/", "demo.py", "cli.py")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def slug_of(repo: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_.-]+", "-", (repo or "").replace("/", "__")).strip("-")
    return (s or "unknown")[:80]


def _log(msgs: list, s: str):
    msgs.append(s)


# ------------------------------------------------------------------ 1. 拉
def remote_size(repo: str) -> tuple[int, str]:
    """问 codeload zip 的 Content-Length。问不到就返回 -1，交给下载时兜。"""
    url = "https://codeload.github.com/%s/zip/HEAD" % repo
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return int(r.headers.get("Content-Length") or -1), ""
    except urllib.error.HTTPError as e:
        return -1, "HTTP %s" % e.code
    except Exception as e:
        return -1, "%s: %s" % (type(e).__name__, e)


def fetch(repo: str, force: bool = False) -> dict:
    """下载并解压到沙箱。返回 {ok, slug, dir, files, bytes, msgs}。"""
    if not re.match(r"^[\w.-]+/[\w.-]+$", repo or ""):
        return {"ok": False, "error": "bad_repo", "detail": "repo 要写成 owner/name"}
    gc(silent=True)          # 每次要下载前先清过期货：沙箱是临时区，不是档案库
    slug = slug_of(repo)
    dst = BOX / slug
    msgs: list[str] = []
    if dst.exists() and not force:
        n = sum(1 for _ in dst.rglob("*") if _.is_file())
        return {"ok": True, "slug": slug, "dir": str(dst), "cached": True, "files": n,
                "bytes": _dir_bytes(dst), "msgs": ["沙箱里已有这份，直接用"]}

    size, err = remote_size(repo)
    if size > MAX_ZIP:
        return {"ok": False, "error": "too_big", "detail": "压缩包 %.1f MB，超过 %.0f MB 上限"
                % (size / 1048576.0, MAX_ZIP / 1048576.0)}
    url = "https://codeload.github.com/%s/zip/HEAD" % repo
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            blob = r.read()
    except urllib.error.HTTPError as e:
        return {"ok": False, "error": "fetch_failed", "detail": "HTTP %s" % e.code}
    except Exception as e:
        return {"ok": False, "error": "fetch_failed",
                "detail": "%s: %s" % (type(e).__name__, e)}
    if not blob:
        return {"ok": False, "error": "empty_zip"}
    if len(blob) > MAX_ZIP:
        return {"ok": False, "error": "too_big", "detail": "下载了 %.1f MB，超上限"
                % (len(blob) / 1048576.0)}

    BOX.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        shutil.rmtree(dst, ignore_errors=True)
    dst.mkdir(parents=True)
    total = 0
    try:
        import io
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            names = z.namelist()
            if len(names) > MAX_FILES:
                raise RuntimeError("文件数 %d 超过 %d" % (len(names), MAX_FILES))
            for info in z.infolist():
                total += info.file_size
                if total > MAX_UNZIP:
                    raise RuntimeError("解压后超过 %.0f MB" % (MAX_UNZIP / 1048576.0))
            z.extractall(dst)
    except Exception as e:
        shutil.rmtree(dst, ignore_errors=True)
        return {"ok": False, "error": "unzip_failed", "detail": str(e)[:200]}
    # 解出来多一层 owner-name-hash/，把内容抬上来，方便后面按项目根找 SKILL.md
    _flatten(dst)
    return {"ok": True, "slug": slug, "dir": str(dst), "files": sum(1 for _ in dst.rglob("*") if _.is_file()),
            "bytes": _dir_bytes(dst), "ms": int((time.time() - t0) * 1000),
            "msgs": msgs + ["%s → %s（%.1f MB）" % (repo, slug, len(blob) / 1048576.0)]}


def _dir_bytes(d: Path) -> int:
    n = 0
    for p in d.rglob("*"):
        if p.is_file():
            try:
                n += p.stat().st_size
            except OSError:
                pass
    return n


def _flatten(d: Path) -> None:
    kids = list(d.iterdir())
    if len(kids) != 1 or not kids[0].is_dir():
        return
    inner = kids[0]
    for p in list(inner.iterdir()):
        shutil.move(str(p), str(d / p.name))
    shutil.rmtree(inner, ignore_errors=True)


# ------------------------------------------------------------------ 2. 体检
def _read(p: Path, limit: int = 200000) -> str:
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            return f.read(limit)
    except Exception:
        return ""


def inspect(slug: str) -> dict:
    """静态体检：结构、依赖、危险调用。不执行任何仓库代码。"""
    d = BOX / slug
    if not d.exists():
        return {"ok": False, "error": "not_fetched"}
    files = [p for p in d.rglob("*") if p.is_file()]
    py = [p for p in files if p.suffix == ".py"]
    js = [p for p in files if p.suffix in (".ts", ".tsx", ".js")]
    md = [p for p in files if p.name.lower().startswith(("skill.md", "readme"))]
    skill_md = next((p for p in files if p.name.lower() == "skill.md"), None)
    licenses = [p.name for p in files if p.name.lower().startswith(("license", "copying"))]

    deps, dep_file = [], ""
    for name in REQ_FILES:
        for p in files:
            if p.name == name:
                dep_file = p.name
                deps = _parse_deps(p)
                break
        if deps:
            break

    heavy = sorted({h for h in HEAVY_DEPS for dl in deps if h in dl.lower()})

    dangers, scanned = [], 0
    for p in py:
        txt = _read(p)
        scanned += len(txt.splitlines())
        for pat, why in DANGER:
            n = txt.count(pat)
            if n:
                line = next((i + 1 for i, l in enumerate(txt.splitlines()) if pat in l), 0)
                dangers.append({"file": str(p.relative_to(d)), "line": line,
                                "pat": pat, "why": why, "n": n})
    # 重复项按文件+pat 去重，只留第一条，免得列表里全是 urllib.request
    seen, uniq = set(), []
    for x in dangers:
        k = (x["file"], x["pat"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(x)

    entry = [str(p.relative_to(d)) for p in files
             if any(h in str(p).lower() for h in ENTRY_HINTS)]
    has_main = [str(p.relative_to(d)) for p in py if "__name__" in _read(p) and "__main__" in _read(p)]

    return {"ok": True, "slug": slug, "dir": str(d),
            "files": len(files), "bytes": _dir_bytes(d),
            "py": len(py), "js": len(js), "scanned_lines": scanned,
            "readme": [str(p.name) for p in md][:3], "skill_md": str(skill_md.relative_to(d)) if skill_md else "",
            "license": licenses[:2], "deps_file": dep_file, "deps": deps[:40], "heavy": heavy,
            "dangers": uniq[:14], "danger_total": len(uniq),
            "entry": (entry + has_main)[:6]}


def _parse_deps(p: Path) -> list[str]:
    txt = _read(p, 40000)
    out = []
    if p.suffix == ".toml" or p.name == "pyproject.toml":
        m = re.search(r"dependencies\s*=\s*\[([\s\S]*?)\]", txt)
        if m:
            out = re.findall(r'["\']([^"\']+)["\']', m.group(1))
    elif p.name == "setup.py":
        out = re.findall(r'["\']([A-Za-z0-9_.\-]+)\s*[><=!]', txt)
    else:
        for line in txt.splitlines():
            s = line.strip()
            if not s or s.startswith(("#", "-", "git+", "http")):
                continue
            out.append(re.split(r"[\s;><=!]", s)[0])
    return [x for x in out if x][:40]


# ------------------------------------------------------------------ 3. 实测（断网子进程）
_RUNNER = r'''
import sys, os, runpy
# 沙箱规矩：这里先禁网，再跑仓库自带的入口。仓库代码再怎么请求外网都会立刻失败，
# 而不是「悄悄把本机的东西传出去」。
import socket
_boom = OSError("sandbox: network disabled")
class _NoSock(socket.socket):
    def __init__(self, *a, **k):
        raise _boom
socket.socket = _NoSock
socket.create_connection = lambda *a, **k: (_ for _ in ()).throw(_boom)
socket.getaddrinfo = lambda *a, **k: (_ for _ in ()).throw(_boom)
target = sys.argv[1]
sys.argv = [target]
runpy.run_path(target, run_name="__main__")
'''


def probe(slug: str, run_entry: bool = True) -> dict:
    """编译 + 可选实跑。只在沙箱目录里动，不装依赖、不改系统。"""
    d = BOX / slug
    if not d.exists():
        return {"ok": False, "error": "not_fetched"}
    py = sorted(p for p in d.rglob("*.py"))
    t0 = time.time()
    compile_ok, compile_fail = 0, []
    for p in py:
        r = subprocess.run([sys.executable, "-m", "py_compile", str(p)],
                           capture_output=True, text=True, timeout=60,
                           cwd=str(d), env=_env())
        if r.returncode == 0:
            compile_ok += 1
        else:
            tail = (r.stderr or r.stdout or "").strip().splitlines()
            compile_fail.append({"file": str(p.relative_to(d)),
                                 "detail": (tail[-1][:180] if tail else "编译失败")})

    selftest = {"ran": False}
    if run_entry:
        cand = _pick_entry(d)
        if cand:
            runner = d / "_wb_runner.py"
            runner.write_text(_RUNNER, encoding="utf-8")
            ts = time.time()
            try:
                r = subprocess.run([sys.executable, "-X", "utf8", str(runner), str(cand)],
                                   capture_output=True, text=True, timeout=PROBE_TIMEOUT,
                                   cwd=str(d), env=_env())
                out = ((r.stdout or "") + (r.stderr or "")).strip()
                selftest = {"ran": True, "entry": str(cand.relative_to(d)),
                            "code": r.returncode, "ms": int((time.time() - ts) * 1000),
                            "out": out[-700:]}
            except subprocess.TimeoutExpired:
                selftest = {"ran": True, "entry": str(cand.relative_to(d)),
                            "timeout": True, "ms": PROBE_TIMEOUT * 1000}
            finally:
                runner.unlink(missing_ok=True)
    return {"ok": True, "slug": slug, "py": len(py), "compile_ok": compile_ok,
            "compile_fail": compile_fail[:6], "selftest": selftest,
            "ms": int((time.time() - t0) * 1000)}


def _env() -> dict:
    e = {k: v for k, v in os.environ.items() if not k.lower().startswith(("http_proxy", "https_proxy", "all_proxy"))}
    e["PYTHONIOENCODING"] = "utf-8"
    e["PYTHONDONTWRITEBYTECODE"] = "1"
    e.pop("PYTHONPATH", None)
    return e


def _pick_entry(d: Path) -> Path | None:
    """挑一个能跑的入口：优先仓库自己声明的 self-test，其次带 __main__ 的小脚本。"""
    files = [p for p in d.rglob("*.py")]
    for p in files:
        low = str(p.relative_to(d)).lower()
        if any(h in low for h in ("self_test", "selftest", "self-test", "smoke")):
            return p
    main_py = [p for p in files if "__main__" in _read(p, 20000)]
    if main_py:
        if (d / "main.py") in main_py:
            return d / "main.py"
        return sorted(main_py, key=lambda p: len(p.parts))[0]
    return None


# ------------------------------------------------------------------ 4. 结论
def verdict(slug: str) -> dict:
    """给体检和实测的结论：usable / needs_review / reject + 人话理由。"""
    ins = inspect(slug)
    if not ins.get("ok"):
        return {"ok": False, "error": ins.get("error")}
    pr = probe(slug)
    reasons, blockers, warns = [], [], []

    if ins["bytes"] > MAX_ZIP:
        blockers.append("解压后 %.1f MB，超过上限" % (ins["bytes"] / 1048576.0))
    if ins["heavy"]:
        blockers.append("依赖里有本机装不上的重型库：%s" % "、".join(ins["heavy"][:4]))
    if ins["files"] > MAX_FILES:
        blockers.append("文件数 %d 太多" % ins["files"])
    # 高危：动态执行 + 外传/删盘同现，才算「不能要」；单个 eval 只算警告
    pats = {x["pat"] for x in ins["dangers"]}
    deadly = ({"eval(", "exec("} & pats) and ({"requests.post", "urllib.request", "os.system"} & pats)
    if deadly:
        blockers.append("既有动态执行又有外发/执行调用（%s），不能自动采纳"
                        % "、".join(sorted(pats & {"eval(", "exec(", "requests.post", "urllib.request", "os.system"})))
    if {"rm -rf", "shutil.rmtree"} & pats and {"os.system", "subprocess"} & pats:
        blockers.append("有「起 shell + 删目录」的组合")
    if ".ssh" in pats or "id_rsa" in pats:
        blockers.append("碰 ssh 目录/私钥")

    if not ins["py"] and not ins["skill_md"]:
        blockers.append("既没有 Python 代码也没有 SKILL.md，装了也用不上")
    if pr["compile_fail"]:
        warns.append("%d 个 .py 编译不过（%s）" % (len(pr["compile_fail"]),
                                                  pr["compile_fail"][0]["file"]))
    st = pr.get("selftest") or {}
    if st.get("timeout"):
        warns.append("自测入口跑超 %d 秒" % PROBE_TIMEOUT)
    elif st.get("ran") and st.get("code") not in (0, None):
        warns.append("自测入口退出码 %s（%s）" % (st.get("code"),
                                               (st.get("out") or "").splitlines()[-1][:80] if st.get("out") else "无输出"))
    if ins["dangers"] and not blockers:
        warns.append("有 %d 处敏感调用：%s" % (ins["danger_total"],
                                             "、".join(sorted({x["pat"] for x in ins["dangers"]})[:4])))
    if ins["js"] and not ins["py"]:
        warns.append("主要是 JS/TS（%d 个），本机后端只能看不能跑" % ins["js"])

    if blockers:
        v = "reject"
    elif warns:
        v = "needs_review"
    else:
        v = "usable"

    reasons.append("结构：%d 个文件 / %.1f MB / %d 个 .py%s" % (
        ins["files"], ins["bytes"] / 1048576.0, ins["py"],
        ("，有 SKILL.md" if ins["skill_md"] else ("，有 README" if ins["readme"] else "，无说明文件"))))
    if ins["deps_file"]:
        reasons.append("依赖：%s 里 %d 项%s" % (ins["deps_file"], len(ins["deps"]),
                                           ("，与重型库冲突" if ins["heavy"] else "，未见重型库")))
    else:
        reasons.append("依赖：没有依赖清单（可能零依赖，也可能缺文件）")
    reasons.append("编译：%d/%d 个 .py 通过" % (pr["compile_ok"], pr["py"]))
    if st.get("ran"):
        reasons.append("实测：跑了 %s → 退出码 %s（%s ms）" % (st.get("entry"), st.get("code"),
                                                             st.get("ms")))
    else:
        reasons.append("实测：没找到能跑的入口（只有静态编译结论）")
    for b in blockers:
        reasons.append("✗ " + b)
    for w in warns:
        reasons.append("! " + w)
    return {"ok": True, "slug": slug, "verdict": v, "reasons": reasons,
            "blockers": blockers, "warns": warns, "inspect": ins, "probe": pr,
            "at": _now()}


# ------------------------------------------------------------------ 5. 入库
def promote(slug: str, cand_id: int | None = None, kind: str = "info") -> dict:
    """把沙箱里通过的目录搬到正式技能库，并登记成 ext 技能。"""
    d = BOX / slug
    if not d.exists():
        return {"ok": False, "error": "not_found"}
    v = verdict(slug)
    if v.get("verdict") != "usable":
        return {"ok": False, "error": "not_usable", "verdict": v.get("verdict"),
                "detail": "；".join(v.get("blockers") or v.get("warns") or [])}
    STORE.mkdir(parents=True, exist_ok=True)
    dst = STORE / slug
    if dst.exists():
        shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(d, dst)
    from app import skill_mine
    spec = {"sandbox": {"slug": slug, "dir": str(dst),
                        "files": v["inspect"]["files"], "py": v["inspect"]["py"],
                        "checked_at": v["at"], "reasons": v["reasons"]}}
    if cand_id is None:
        return {"ok": True, "slug": slug, "dir": str(dst), "registered": False,
                "detail": "目录已就位；没有候选 id，未登记进技能表"}
    r = skill_mine.adopt(cand_id, kind=kind, spec=spec, enabled=1)
    r.update({"slug": slug, "dir": str(dst)})
    return r


# ------------------------------------------------------------------ 6. 自动挑一个装上
def auto(need: str, k: int = 6, tries: int = 3) -> dict:
    """按需求搜索 → 挑 → 沙箱实测 → 第一个 usable 的采纳。全程留证据。"""
    from app import skill_mine
    need = (need or "").strip()
    if not need:
        return {"ok": False, "error": "empty_need", "detail": "要说清缺什么能力"}
    m = skill_mine.mine(need, k=k)
    items = m.get("items") or m.get("candidates") or []
    # 候选池里混着别的缺口搜来的老记录（query 不是这一句）。本次检索命中同一句的排前面，
    # 否则「装一个读 PDF 的技能」会拿到上周搜翻译时留下的候选。
    items = sorted(items, key=lambda x: (0 if (x.get("query") or "") == need else 1,
                                         -(x.get("score") or 0)))
    if not items:
        return {"ok": False, "error": "no_candidates",
                "detail": "搜到 0 条（%s）" % ((m.get("tries") and "搜索源异常") or "没有匹配项目"),
                "search": m}
    log, tried = [], []
    for it in items:
        if len(tried) >= tries:
            break
        repo = it.get("repo") or ""
        if (it.get("state") or "new") in ("rejected",):
            _log(log, "%s：之前判过不要，跳过" % repo)
            continue
        f = fetch(repo)
        if not f.get("ok"):
            tried.append({"repo": repo, "stage": "fetch", "why": f.get("detail") or f.get("error")})
            _log(log, "%s：拉取失败（%s）" % (repo, f.get("detail") or f.get("error")))
            continue
        v = verdict(f["slug"])
        tried.append({"repo": repo, "stage": "verdict", "verdict": v.get("verdict"),
                      "why": (v.get("blockers") or v.get("warns") or ["通过"])[0]})
        _log(log, "%s：%s —— %s" % (repo, v.get("verdict"),
                                   "；".join((v.get("blockers") or v.get("warns") or ["没有任何问题"])[:2])))
        if v.get("verdict") == "usable":
            p = promote(f["slug"], cand_id=it.get("id"), kind="info")
            _log(log, "%s：已装入 %s" % (repo, p.get("sid") or p.get("dir")))
            return {"ok": True, "picked": repo, "score": it.get("score"),
                    "slug": f["slug"], "adopted": p, "verdict": v, "tried": tried, "log": log,
                    "detail": "选了 %s（评分 %.2f）；%s" % (repo, it.get("score") or 0,
                                                        (v.get("reasons") or [""])[0])}
    return {"ok": False, "error": "none_usable", "tried": tried, "log": log,
            "detail": "试了 %d 个都不合格（%s）" % (len(tried),
                                                "；".join("%s:%s" % (t["repo"], t["why"]) for t in tried[:2]))}


def gc(silent: bool = False) -> dict:
    """清掉沙箱里超过 KEEP_DAYS 天没动过的目录，返回释放了多少。

    为什么不问用户就删：沙箱里全是「体检过的半成品」，真正的成品已经在 STORE 里了，
    留着它们唯一的作用是占空间。要留证据的话，verdict 的结论文本在库里，不在目录里。
    """
    freed = 0
    gone = []
    if not BOX.exists():
        return {"ok": True, "freed": 0, "removed": []}
    cutoff = time.time() - KEEP_DAYS * 86400
    for d in BOX.iterdir():
        try:
            if d.is_dir() and d.stat().st_mtime < cutoff:
                freed += _dir_bytes(d)
                shutil.rmtree(d, ignore_errors=True)
                gone.append(d.name)
        except Exception:
            continue
    if gone and not silent:
        return {"ok": True, "freed": freed, "removed": gone,
                "detail": "清了 %d 份（%d 天没动）：%s" % (len(gone), KEEP_DAYS, "、".join(gone))}
    return {"ok": True, "freed": freed, "removed": gone}


def listing() -> list[dict]:
    """沙箱里现在有什么（含最近结论，不缓存，体积不大）。"""
    if not BOX.exists():
        return []
    out = []
    for d in sorted(BOX.iterdir(), key=lambda p: -p.stat().st_mtime):
        if not d.is_dir():
            continue
        out.append({"slug": d.name, "dir": str(d), "bytes": _dir_bytes(d),
                    "files": sum(1 for _ in d.rglob("*") if _.is_file()),
                    "fetched_at": datetime.fromtimestamp(d.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")})
    return out[:30]
