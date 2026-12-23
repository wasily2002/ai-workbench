"""R92：启动即自检「数据库有没有落后于代码」。

为什么需要它：工作台是本地优先的（一台机器一个 `metadata.db`），升级期最常见的
事故不是业务代码写错，而是**代码已经到 103、库还停在 102**。这时接口不会报
「迁移没跑」，而是抛 `no such table: relay_events` → 500；前端看到的是「某块面板
空了 / 某个数字不见了」，没人会往迁移上想。本地单用户也没有 DBA 会记得先手动
migrate。

所以把三件事写进产品本身：

* `status()`  —— 只读：已应用集合、待应用集合、是否落后。任何时刻可调。
* `ensure()`  —— 启动时把待应用的迁移补上（本地单用户、幂等、失败不抛）。
* `health_fields()` —— 摊成 `/api/health` 的字段，让面板和脚本都能看见滞后。

`WORKBENCH_AUTOMIGRATE=0` 可关掉自动补迁移（给「要求库保持原样」的测试/排障用），
关掉之后 `status()` 仍然会如实报 `pending`，不会静默。
"""
from __future__ import annotations

import logging
import os

from app import db as dbm

log = logging.getLogger(__name__)

_TRUE = {"1", "true", "yes", "on"}


def _expected() -> list[str]:
    return [v for v, _ in dbm._list_migration_files()]


def status() -> dict:
    """只读状态。db 自身异常也吞掉，返回 `error` 而不是把健康检查打挂。"""
    try:
        st = dbm.migration_status()
    except Exception as e:  # 库文件被占用/损坏
        return {"ok": False, "error": str(e), "pending": [], "applied": [],
                "expected": len(_expected()), "lag": 0}
    applied = st.get("applied", [])
    pending = st.get("pending", [])
    return {
        "ok": not pending,
        "applied": applied,
        "pending": pending,
        "expected": len(_expected()),
        "applied_count": len(applied),
        "version": (applied[-1] if applied else None),
        "lag": len(pending),
        "db": st.get("db"),
    }


def ensure(verbose: bool = False) -> dict:
    """把待应用的迁移补上。返回补了哪些；失败列出失败项但不抛。"""
    st = status()
    if st.get("error"):
        return {"ok": False, "error": st["error"], "applied": [], "failed": []}
    if not st["pending"]:
        return {"ok": True, "applied": [], "failed": [], "version": st["version"]}
    if os.getenv("WORKBENCH_AUTOMIGRATE", "1").strip().lower() not in _TRUE:
        log.warning("schema 落后 %s 个迁移（%s），WORKBENCH_AUTOMIGRATE=0 不自动补",
                    st["lag"], ",".join(st["pending"]))
        return {"ok": False, "skipped": True, "pending": st["pending"],
                "applied": [], "failed": []}
    log.warning("schema 落后 %s 个迁移（%s），启动时自动补",
                st["lag"], ",".join(st["pending"]))
    res = dbm.apply_migrations(verbose=verbose)
    after = status()
    return {"ok": not after.get("pending") and not res.get("failed"),
            "applied": res.get("applied", []), "failed": res.get("failed", []),
            "version": after.get("version"), "pending": after.get("pending", [])}


def health_fields() -> dict:
    """给 /api/health 用：字段名直白，不要求调用方懂迁移内部。"""
    st = status()
    if st.get("error"):
        return {"schema_ok": False, "schema_version": None, "schema_expected": 0,
                "schema_pending": [], "schema_error": st["error"]}
    return {
        "schema_ok": st["ok"],
        "schema_version": st["version"],
        "schema_applied": st["applied_count"],
        "schema_expected": st["expected"],
        "schema_pending": st["pending"],
    }
