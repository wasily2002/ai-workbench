"""L3 插件运行时（v5.0 P1 对齐）：manifest / 安装 / 启用 / 权限 / 审计 / 世界 tick。

原则：
- 服务端是世界状态权威：sim 插件只在服务端 tick，结果写 world_events；
- view/asset/tool 插件不改世界状态，服务端只做声明与权限登记；
- 权限默认最小：read:world + emit:events 安装即授予；写类/外网/控机必须显式授权；
- 不 eval 用户代码：内置插件是仓库内模块，外部插件在 P2 由沙箱进程加载。
"""
import hashlib
import json
import logging
import re
from datetime import datetime, timezone

from app.builtin_plugins import BUILTINS
from app.db import get_conn
from app.plugin_sandbox import run_on_tick

logger = logging.getLogger("workbench.plugins")

PLUGIN_TYPES = ("sim", "view", "asset", "tool")
ALLOWED_PERMISSIONS = {
    "read:files", "write:files", "read:world", "write:world",
    "emit:events", "net:outbound", "pc:control", "ui:mount", "storage",
}
DEFAULT_PERMISSIONS = ("read:world", "emit:events")
DANGEROUS_PERMISSIONS = {"write:files", "write:world", "net:outbound", "pc:control"}
# 旧 id → v5.0 命名空间 id（保持 P1 早期安装/页面可用）
ALIASES = {"sim_clock": "sim.clock", "view_fps": "view.fps", "sim.time": "sim.clock"}

ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{1,63}$")
VER_RE = re.compile(r"^\d+\.\d+\.\d+([.\-+][0-9A-Za-z.\-]+)?$")


class PermissionRequired(Exception):
    def __init__(self, missing):
        self.missing = list(missing)
        super().__init__("permission_required:" + ",".join(self.missing))


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def resolve_id(plugin_id):
    pid = (plugin_id or "").strip()
    return ALIASES.get(pid, pid)


# ---------------------------------------------------------------- manifest

def canonical_hash(manifest: dict) -> str:
    body = {k: v for k, v in manifest.items() if k != "content_hash"}
    raw = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def validate_manifest(m: dict):
    """返回错误列表，空表示通过（v5.0：client_entry 对 view/asset 必填）。"""
    errors = []
    if not isinstance(m, dict):
        return ["manifest_not_object"]
    pid = m.get("plugin_id")
    if not isinstance(pid, str) or not ID_RE.match(pid):
        errors.append("bad_plugin_id")
    if not isinstance(m.get("version"), str) or not VER_RE.match(m["version"]):
        errors.append("bad_version")
    if m.get("type") not in PLUGIN_TYPES:
        errors.append("bad_type")
    if not m.get("name"):
        errors.append("missing_name")
    if not m.get("entry"):
        errors.append("missing_entry")
    perms = m.get("permissions", [])
    if not isinstance(perms, list) or any(p not in ALLOWED_PERMISSIONS for p in perms):
        errors.append("bad_permissions")
    if m.get("type") in ("view", "asset") and not m.get("client_entry"):
        errors.append("client_entry_required")
    if m.get("type") == "sim" and not isinstance(m.get("api", {}).get("tick"), str):
        errors.append("sim_requires_tick")
    if m.get("min_wb_version") is not None and not isinstance(m["min_wb_version"], str):
        errors.append("bad_min_wb_version")
    return errors


# ---------------------------------------------------------------- registry

def register_manifest(conn, manifest, source="local", user_id=None):
    errs = validate_manifest(manifest)
    if errs:
        return None, errs
    h = canonical_hash(manifest)
    conn.execute(
        """INSERT INTO plugins(plugin_id, version, type, name, manifest_json, content_hash,
                               source, installed_by, status)
           VALUES (?,?,?,?,?,?,?,?, 'available')
           ON CONFLICT(plugin_id, version) DO UPDATE SET
             type=excluded.type, name=excluded.name, manifest_json=excluded.manifest_json,
             content_hash=excluded.content_hash, source=excluded.source""",
        (manifest["plugin_id"], manifest["version"], manifest["type"], manifest.get("name", ""),
         json.dumps(manifest, ensure_ascii=False), h, source, user_id))
    return h, []


def ensure_builtins(conn):
    for mod in BUILTINS:
        try:
            register_manifest(conn, mod.MANIFEST, source="builtin")
        except Exception as e:
            logger.warning("builtin plugin register failed %s: %s", mod.__name__, e)
    # 查看器插件（view.pdf / view.image / ...）：点开文件时按需安装
    try:
        from app.viewer import ensure_viewer_plugins
        ensure_viewer_plugins(conn)
        conn.commit()
    except Exception as e:
        logger.warning("viewer plugin register failed: %s", e)


def _plugin_row(conn, plugin_id, version=None):
    pid = resolve_id(plugin_id)
    if version:
        return conn.execute("SELECT * FROM plugins WHERE plugin_id=? AND version=?",
                            (pid, version)).fetchone()
    return conn.execute("SELECT * FROM plugins WHERE plugin_id=? ORDER BY id DESC LIMIT 1",
                        (pid,)).fetchone()


def _manifest(row):
    try:
        return json.loads(row["manifest_json"])
    except Exception:
        return {}


# ---------------------------------------------------------------- permissions

def granted_permissions(conn, plugin_id, tenant_id=""):
    return {r["permission"] for r in conn.execute(
        "SELECT permission FROM plugin_permissions WHERE plugin_id=? AND tenant_id=?",
        (resolve_id(plugin_id), tenant_id or ""))}


def grant_permission(conn, plugin_id, permission, user_id=None, tenant_id=""):
    if permission not in ALLOWED_PERMISSIONS:
        raise ValueError("unknown_permission")
    conn.execute(
        """INSERT INTO plugin_permissions(plugin_id, tenant_id, permission, granted_by)
           VALUES (?,?,?,?) ON CONFLICT(plugin_id, tenant_id, permission) DO NOTHING""",
        (resolve_id(plugin_id), tenant_id or "", permission, user_id))


def missing_permissions(conn, plugin_id, manifest, tenant_id=""):
    required = set(manifest.get("permissions") or [])
    return sorted(required - granted_permissions(conn, plugin_id, tenant_id))


# ---------------------------------------------------------------- audit

def audit(conn, plugin_id, event_type, tenant_id=None, world_id=None, payload=None):
    conn.execute(
        """INSERT INTO plugin_events(plugin_id, world_id, tenant_id, event_type, payload_json)
           VALUES (?,?,?,?,?)""",
        (resolve_id(plugin_id), world_id, tenant_id, event_type,
         json.dumps(payload or {}, ensure_ascii=False)))


def log_event(plugin_id, world_id, event_type, payload, tenant_id=None):
    """v5.0 兼容签名：独立事务写审计。"""
    with get_conn() as conn:
        audit(conn, plugin_id, event_type, tenant_id=tenant_id,
              world_id=world_id, payload=payload or {})
        conn.commit()


# ---------------------------------------------------------------- install/enable

def install(conn, tenant_id, plugin_id, version=None, manifest=None, source="builtin", user_id=None):
    pid = resolve_id(plugin_id)
    if manifest:
        manifest = dict(manifest)
        manifest["plugin_id"] = resolve_id(manifest.get("plugin_id"))
        h, errs = register_manifest(conn, manifest, source=source, user_id=user_id)
        if errs:
            return {"ok": False, "errors": errs}
        row = _plugin_row(conn, manifest["plugin_id"], manifest["version"])
    else:
        row = _plugin_row(conn, pid, version)
    if not row:
        return {"ok": False, "errors": ["plugin_not_found"]}
    mf = _manifest(row)
    for p in DEFAULT_PERMISSIONS:
        if p in (mf.get("permissions") or []):
            grant_permission(conn, row["plugin_id"], p, user_id, tenant_id)
    conn.execute(
        """INSERT INTO plugin_installs(tenant_id, plugin_id, version, enabled, installed_by)
           VALUES (?,?,?,0,?)
           ON CONFLICT(tenant_id, plugin_id) DO UPDATE SET
             version=excluded.version, updated_at=datetime('now')""",
        (tenant_id, row["plugin_id"], row["version"], user_id))
    audit(conn, row["plugin_id"], "install", tenant_id=tenant_id,
          payload={"version": row["version"], "source": row["source"]})
    return {"ok": True, "plugin_id": row["plugin_id"], "version": row["version"],
            "missing_permissions": missing_permissions(conn, row["plugin_id"], mf, tenant_id)}


def _owned_world(conn, tenant_id, world_id):
    return conn.execute(
        "SELECT world_id, tenant_id, name FROM worlds WHERE world_id=? AND tenant_id=?",
        (world_id, tenant_id)).fetchone()


def enable(conn, tenant_id, plugin_id, world_id=None, config=None, grant=None, user_id=None):
    pid = resolve_id(plugin_id)
    inst = conn.execute("SELECT * FROM plugin_installs WHERE tenant_id=? AND plugin_id=?",
                        (tenant_id, pid)).fetchone()
    if not inst:
        return {"ok": False, "errors": ["not_installed"]}
    row = _plugin_row(conn, pid, inst["version"])
    if not row:
        return {"ok": False, "errors": ["plugin_not_registered"]}
    mf = _manifest(row)
    for p in (grant or []):
        if p in (mf.get("permissions") or []):
            grant_permission(conn, pid, p, user_id, tenant_id)
            audit(conn, pid, "permission_grant", tenant_id=tenant_id,
                  world_id=world_id, payload={"permission": p, "via": "enable"})
    missing = missing_permissions(conn, pid, mf, tenant_id)
    if missing:
        audit(conn, pid, "enable_denied", tenant_id=tenant_id,
              world_id=world_id, payload={"missing": missing})
        raise PermissionRequired(missing)
    if mf.get("type") == "sim":
        if not world_id:
            r = conn.execute(
                """SELECT world_id FROM world_library_settings
                   WHERE tenant_id=? AND is_default_library=1 LIMIT 1""",
                (tenant_id,)).fetchone()
            world_id = r["world_id"] if r else None
        if not world_id:
            return {"ok": False, "errors": ["world_required"]}
    if world_id and not _owned_world(conn, tenant_id, world_id):
        return {"ok": False, "errors": ["world_not_in_tenant"]}
    cfg = dict(config or {})
    conn.execute(
        """UPDATE plugin_installs SET enabled=1, world_id=?, config_json=?, updated_at=datetime('now')
           WHERE tenant_id=? AND plugin_id=?""",
        (world_id, json.dumps(cfg, ensure_ascii=False), tenant_id, pid))
    audit(conn, pid, "enable", tenant_id=tenant_id, world_id=world_id,
          payload={"version": row["version"], "config": cfg})
    return {"ok": True, "plugin_id": pid, "enabled": True, "world_id": world_id, "config": cfg}


def disable(conn, tenant_id, plugin_id, world_id=None, user_id=None):
    pid = resolve_id(plugin_id)
    r = conn.execute("SELECT * FROM plugin_installs WHERE tenant_id=? AND plugin_id=?",
                     (tenant_id, pid)).fetchone()
    if not r:
        return {"ok": False, "errors": ["not_installed"]}
    conn.execute("""UPDATE plugin_installs SET enabled=0, updated_at=datetime('now')
                    WHERE tenant_id=? AND plugin_id=?""", (tenant_id, pid))
    audit(conn, pid, "disable", tenant_id=tenant_id, world_id=r["world_id"])
    return {"ok": True, "plugin_id": pid, "enabled": False}


def uninstall(conn, tenant_id, plugin_id, user_id=None):
    pid = resolve_id(plugin_id)
    r = conn.execute("SELECT * FROM plugin_installs WHERE tenant_id=? AND plugin_id=?",
                     (tenant_id, pid)).fetchone()
    if not r:
        return {"ok": False, "errors": ["not_installed"]}
    conn.execute("DELETE FROM plugin_installs WHERE tenant_id=? AND plugin_id=?",
                 (tenant_id, pid))
    audit(conn, pid, "uninstall", tenant_id=tenant_id, world_id=r["world_id"])
    return {"ok": True, "plugin_id": pid}


def list_installed(conn, tenant_id, world_id=None):
    rows = conn.execute(
        """SELECT i.*, p.type, p.name, p.manifest_json, p.content_hash, p.source
           FROM plugin_installs i JOIN plugins p
             ON p.plugin_id=i.plugin_id AND p.version=i.version
           WHERE i.tenant_id=? ORDER BY i.id""", (tenant_id,)).fetchall()
    out = []
    for r in rows:
        mf = _manifest(r)
        try:
            cfg = json.loads(r["config_json"] or "{}")
        except Exception:
            cfg = {}
        if world_id and r["world_id"] and r["world_id"] != world_id:
            continue
        out.append({
            "plugin_id": r["plugin_id"], "version": r["version"], "type": r["type"],
            "name": r["name"], "enabled": bool(r["enabled"]), "world_id": r["world_id"],
            "config": cfg, "source": r["source"], "content_hash": r["content_hash"],
            "manifest": mf, "permissions": sorted(granted_permissions(conn, r["plugin_id"], tenant_id)),
            "missing_permissions": missing_permissions(conn, r["plugin_id"], mf, tenant_id),
            "installed_at": r["installed_at"], "updated_at": r["updated_at"],
        })
    return out


def list_catalog(conn):
    rows = conn.execute(
        "SELECT plugin_id, version, type, name, source, manifest_json FROM plugins "
        "ORDER BY plugin_id, id").fetchall()
    seen, out = set(), []
    for r in rows:
        if r["plugin_id"] in seen:
            continue
        seen.add(r["plugin_id"])
        mf = _manifest(r)
        out.append({"plugin_id": r["plugin_id"], "version": r["version"], "type": r["type"],
                    "name": r["name"], "source": r["source"],
                    "permissions": mf.get("permissions") or [],
                    "description": mf.get("description", "")})
    return out


# ---------------------------------------------------------------- world tick

def _entry_path(manifest):
    """manifest.entry → 绝对路径（相对仓库根）。"""
    entry = (manifest or {}).get("entry") or ""
    if not entry:
        return None
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = entry if os.path.isabs(entry) else os.path.join(root, entry)
    return p if os.path.exists(p) else None


def _emit_event(conn, world_id, event_type, payload, actor):
    from app.worlds_api import _emit_event as emit
    return emit(conn, world_id, event_type, payload, actor)


def enabled_world_plugins(conn, world_id):
    rows = conn.execute(
        """SELECT i.plugin_id, i.version, i.config_json, i.tenant_id, p.manifest_json, p.type
           FROM plugin_installs i JOIN plugins p
             ON p.plugin_id=i.plugin_id AND p.version=i.version
           WHERE i.world_id=? AND i.enabled=1""", (world_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["manifest"] = _manifest(r)
        try:
            d["config"] = json.loads(d.pop("config_json") or "{}")
        except Exception:
            d["config"] = {}
        out.append(d)
    return out


def _tick_due(conn, world_id, tick_seconds):
    row = conn.execute("SELECT last_tick_at FROM world_tick_state WHERE world_id=?",
                       (world_id,)).fetchone()
    if not row or not row["last_tick_at"]:
        return True
    try:
        last = datetime.fromisoformat(row["last_tick_at"])
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - last).total_seconds() >= max(5, tick_seconds)
    except ValueError:
        return True


def tick_world(world_id, now=None, force=True):
    """对某世界跑一次 sim tick：sim 插件 on_tick → world_events；更新 world_tick_state。"""
    now = now or _now()
    fired, skipped = [], []
    conn = get_conn()
    try:
        st = conn.execute("SELECT tick_count FROM world_tick_state WHERE world_id=?",
                          (world_id,)).fetchone()
        tick_no = (st["tick_count"] if st else 0) + 1
        for p in enabled_world_plugins(conn, world_id):
            if p["type"] != "sim":
                continue
            interval = int(p["config"].get("tick_seconds")
                           or p["config"].get("interval_sec") or 60)
            if not force and not _tick_due(conn, world_id, interval):
                skipped.append(p["plugin_id"])
                continue
            entry = _entry_path(p["manifest"])
            if not entry:
                audit(conn, p["plugin_id"], "tick_error", tenant_id=p["tenant_id"],
                      world_id=world_id, payload={"error": "entry_not_found"})
                continue
            allowed_net = "net:outbound" in granted_permissions(conn, p["plugin_id"],
                                                                p["tenant_id"])
            res = run_on_tick(entry, world_id, now, p["config"], tick_no=tick_no,
                              allowed_net=allowed_net)
            if not res.get("ok"):
                audit(conn, p["plugin_id"], "tick_timeout" if res.get("timed_out") else "tick_error",
                      tenant_id=p["tenant_id"], world_id=world_id,
                      payload={"error": res.get("error", "")[:300],
                               "elapsed_ms": res.get("elapsed_ms", 0)})
                continue
            for ev in res.get("events") or []:
                if not isinstance(ev, dict) or not ev.get("event_type"):
                    continue
                _emit_event(conn, world_id, ev["event_type"], ev.get("payload") or {}, None)
            fired.append({"plugin_id": p["plugin_id"], **res.get("result", {}),
                          "elapsed_ms": res.get("elapsed_ms", 0)})
            audit(conn, p["plugin_id"], "tick", tenant_id=p["tenant_id"],
                  world_id=world_id,
                  payload={"result": res.get("result", {}), "events": len(res.get("events") or []),
                           "elapsed_ms": res.get("elapsed_ms", 0)})
        if fired:
            conn.execute(
                """INSERT INTO world_tick_state(world_id, last_tick_at, tick_count)
                   VALUES (?,?,1)
                   ON CONFLICT(world_id) DO UPDATE SET
                     last_tick_at=excluded.last_tick_at, tick_count=tick_count+1""",
                (world_id, now))
        conn.commit()
    finally:
        conn.close()
    return {"world_id": world_id, "ts": now, "fired": fired, "skipped": skipped}


def run_due_sims(conn=None):
    """调度入口：对每个有启用 sim 插件的世界跑 tick（按 world_tick_state 节流）。"""
    own = conn is None
    if own:
        conn = get_conn()
    try:
        rows = conn.execute(
            """SELECT DISTINCT i.world_id FROM plugin_installs i
               JOIN plugins p ON p.plugin_id=i.plugin_id AND p.version=i.version
               WHERE i.enabled=1 AND i.world_id IS NOT NULL AND p.type='sim'""").fetchall()
    finally:
        if own:
            conn.close()
    n = 0
    for r in rows:
        try:
            res = tick_world(r["world_id"], force=False)
            if res["fired"]:
                n += 1
        except Exception as e:
            logger.warning("tick_world %s failed: %s", r["world_id"], e)
    return n


async def tick_loop(interval=5):
    import asyncio
    while True:
        try:
            n = await asyncio.to_thread(run_due_sims)
            if n:
                logger.info("sim tick ran %s world(s)", n)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("sim tick loop error: %s", e)
        await asyncio.sleep(interval)
