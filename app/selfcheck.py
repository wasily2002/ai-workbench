"""R93：降级信号的统一出口。

R92 把「库落后于代码」这一件降级从"界面上一块空白"改成了 `/api/health` 里的
`schema_pending`。但剩下四类降级仍然各说各话：

| 降级 | 以前怎么发现 | 为什么不够 |
|---|---|---|
| 中继没配 / 表没建 | 打开意识体页看一眼 | 页面不报错，只是数字是 0 |
| 本机模型没权重 | 副驾右上角徽标 | 别的页面看不到 |
| 语料索引没建 | 检索突然变慢 | 慢是唯一信号 |
| 后台任务死了 | `/api/health` 的 `tasks_running` | 只有数字，没有"哪个" |

`/api/selfcheck` 把这五类摊成同一张表：每项 `ok / level / detail`，任何脚本、
面板、验收矩阵都只读一处。**只读、不触发**——自检绝不允许因为"要检查"而把
索引建起来、把模型加载进来（那会让体检本身变成一次昂贵的副作用）。
"""
from __future__ import annotations

import os
from typing import Any

LEVEL_ORDER = {"ok": 0, "warn": 1, "bad": 2}


def _item(name: str, label: str, level: str, detail: str, **extra: Any) -> dict:
    return {"name": name, "label": label, "level": level, "ok": level == "ok",
            "detail": detail, **extra}


# ---------------------------------------------------------------- schema
def _schema() -> dict:
    try:
        from app import schema_guard
        st = schema_guard.status()
    except Exception as e:
        return _item("schema", "数据库结构", "bad", f"检查失败：{e}")
    if st.get("error"):
        return _item("schema", "数据库结构", "bad", f"库不可读：{st['error']}")
    if st["pending"]:
        return _item("schema", "数据库结构", "bad",
                     f"落后 {st['lag']} 个迁移（待应用 {','.join(st['pending'])}）",
                     version=st["version"], pending=st["pending"])
    return _item("schema", "数据库结构", "ok",
                 f"v{st['version']}（已应用 {st['applied_count']}/{st['expected']}）",
                 version=st["version"], pending=[])


# ---------------------------------------------------------------- relay
def _relay() -> dict:
    try:
        from app import revrelay
        from app.db import get_conn
        with get_conn() as conn:
            st = revrelay.stats(conn)
            jobs = {}
            try:
                for row in conn.execute("SELECT status, COUNT(*) AS n FROM push_jobs GROUP BY status"):
                    jobs[row["status"]] = int(row["n"])
            except Exception:
                jobs = {}
        url = revrelay.relay_callback() or ""
    except Exception as e:
        return _item("relay", "撤回中继", "warn", f"检查失败：{e}")
    if not st.get("ready"):
        return _item("relay", "撤回中继", "warn", st.get("reason") or "中继表不存在",
                     role="off", queue=jobs)
    dead = jobs.get("dead", 0)
    pending = jobs.get("pending", 0)
    role = "relay+client" if (st["events"] and url) else ("client" if url else
                                                          "relay" if st["events"] else "off")
    # 判死只在**中继真在用**时算故障；单机没配 RELAY_URL 时留着的死信是历史实验残渣，
    # 报 bad 只会让人天天看到一条红条，久了就学会无视它（这才是最贵的降级）。
    if dead and role != "off":
        level = "bad"
    elif pending or dead:
        level = "warn"
    else:
        level = "ok"
    return _item("relay", "撤回中继", level,
                 f"{role} · 事件 {st['events']} · 待投 {pending} · 判死 {dead}"
                 + ("" if url else " · 未配置 RELAY_URL"),
                 role=role, queue=jobs, events=st["events"])


# ---------------------------------------------------------------- model
def _model() -> dict:
    try:
        from app import ai_local
        st = ai_local.status()
    except Exception as e:
        return _item("model", "本机模型", "warn", f"检查失败：{e}")
    if st.get("runtime") == "missing":
        return _item("model", "本机模型", "warn", "llama-cpp 未安装，深度思考不可用")
    if not st.get("model"):
        return _item("model", "本机模型", "warn", "没找到权重（.gguf），只用工具不生成文本")
    if st.get("error"):
        return _item("model", "本机模型", "bad", f"加载失败：{st['error']}", model=st["model"])
    return _item("model", "本机模型", "ok",
                 f"{st['model']} · {'已加载' if st.get('loaded') else '待加载'} · 调用 {st.get('calls', 0)} 次",
                 model=st["model"], loaded=bool(st.get("loaded")))


# ---------------------------------------------------------------- corpus
def _corpus() -> dict:
    """只读：看索引建没建、有多少段，**绝不触发构建**。"""
    try:
        from app import cognition as cog
        built = bool(cog._DOC_INDEX.get("sections"))
        n = len(cog._DOC_INDEX.get("sections") or [])
        cache = {}
        try:
            cache = cog.lex_cache_info()
        except Exception:
            cache = {}
    except Exception as e:
        return _item("corpus", "检索语料", "warn", f"检查失败：{e}")
    if built:
        return _item("corpus", "检索语料", "ok", f"内存索引 {n} 段", sections=n, built=True,
                     cache=cache)
    if cache.get("sections"):
        return _item("corpus", "检索语料", "ok",
                     f"磁盘索引 {cache['sections']} 段（首次查询时载入）",
                     sections=cache["sections"], built=False, cache=cache)
    return _item("corpus", "检索语料", "warn", "尚未建索引（首次检索时会建，约 10 s）",
                 sections=0, built=False, cache=cache)


# ---------------------------------------------------------------- tasks
def _tasks() -> dict:
    try:
        from app.tasks_boot import TASKS, _tasks
    except Exception as e:
        return _item("tasks", "后台任务", "warn", f"检查失败：{e}")
    if not _tasks:
        return _item("tasks", "后台任务", "warn", "调度器未启动（非 ASGI 启动或尚未就绪）",
                     running=0, expected=len(TASKS))
    alive = sum(1 for t in _tasks if not t.done())
    names = [t.get_name() for t in _tasks if t.done()]
    lvl = "ok" if alive == len(_tasks) else "bad"
    return _item("tasks", "后台任务", lvl,
                 f"{alive}/{len(_tasks)} 在跑" + (f" · 已停 {','.join(names)}" if names else ""),
                 running=alive, expected=len(TASKS), stopped=names)


PROBES = (_schema, _relay, _model, _corpus, _tasks)


def run() -> dict:
    items = [p() for p in PROBES]
    worst = max((LEVEL_ORDER[i["level"]] for i in items), default=0)
    level = {0: "ok", 1: "warn", 2: "bad"}[worst]
    return {
        "ok": level == "ok",
        "level": level,
        "degraded": [i["name"] for i in items if i["level"] != "ok"],
        "bad": [i["name"] for i in items if i["level"] == "bad"],
        "items": items,
        "env": {
            "autorigrate": os.getenv("WORKBENCH_AUTOMIGRATE", "1"),
            "relay_url": os.getenv("RELAY_URL", ""),
            "cognition_web": os.getenv("COGNITION_WEB", ""),
        },
    }
