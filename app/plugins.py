"""L3 插件运行时：manifest 校验 / 安装 / 启用 / 权限 / 审计 / sim tick。

原则（见 docs/PLUGIN_SPEC.md）：
- 服务端是世界状态权威：sim 插件只在服务端 tick，结果写 world_events；
- view/asset/tool 插件不改世界状态，服务端只做声明与权限登记；
- 权限默认最小：read:files 安装即授予，其余必须用户显式授权；
- 不 eval 用户代码：内置插件是仓库内模块，外部插件在 P2 由沙箱进程加载。
"""
import hashlib
import json
import logging
import re
from datetime import datetime, timezone

from app.builtin_plugins import BUILTINS, SIM_HANDLERS
from app.db import get_conn

logger = logging.getLogger("workbench.plugins")

PLUGIN_TYPES = ("sim", "view", "asset", "tool")
KNOWN_PERMISSIONS = ("read:files", "write:files", "net:outbound", "pc:control", "world:events")
DEFAULT_PERMISSIONS = ("read:files",)
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{1,63}$")
VER_RE = re.compile(r"^\d+\.\d+\.\d+([.\-+][0-9A-Za-z.\-]+)?$")


class PermissionRequired(Exception):
    def __init__(self, missing):
        self.missing = list(missing)
        super().__init__("permission_required:" + ",".join(self.missing))


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- manifest

def canonical_hash(manifest: dict) -> str:
    body = {k: v for k, v in manifest.items() if k != "content_hash"}
    raw = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def validate_manifest(m: dict):
    """返回错误列表，空表示通过。"""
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
    perms = m.get("permissions", [])
    if not isinstance(perms, list) or any(p not in KNOWN_PERMISSIONS for p in perms):
        errors.append("bad_permissions")
    mv = m.get("min_wb_version", "0.2")
    if not isinstance(mv, str):
        errors.append("bad_min_wb_version")
    if m.get("type") == "sim" and not isinstance(m.get("api", {}).get("tick"), str):
        errors.append("sim_requires_tick")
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
    """把 app/builtin_plugins 的 manifest 幂等写进 plugins 表。"""
    for mod in BUILTINS:
        try:
            register_manifest(conn, mod.MANIFEST, source="builtin")
        except Exception as e:
            logger.warning("builtin plugin register failed %s: %s", mod.__name__, e)


def _plugin_row(conn, plugin_id, version=None):
    if version:
        return conn.execute("SELECT * FROM plugins WHERE plugin_id=? AND version=?",
                            (plugin_id, version)).fetchone()
    return conn.execute("SELECT * FROM plugins WHERE plugin_id=? ORDER BY id DESC LIMIT 1",
                        (plugin_id,)).fetchone()


def _manifest(row):
    try:
        return json.loads(row["manifest_json"])
    except Exception:
        return {}


# ---------------------------------------------------------------- permissions

def granted_permissions(conn, plugin_id, tenant_id=""):
    return {r["permission"] for r in conn.execute(
        "SELECT permission FROM plugin_permissions WHERE plugin_id=? AND tenant_id=?",
        (plugin_id, tenant_id or ""))}


def grant_permission(conn, plugin_id, permission, user_id=None, tenant_id=""):
    if permission not in KNOWN_PERMISSIONS:
        raise ValueError("unknown_permission")
    conn.execute(
        """INSERT INTO plugin_permissions(plugin_id, tenant_id, permission, granted_by)
           VALUES (?,?,?,?) ON CONFLICT(plugin_id, tenant_id, permission) DO NOTHING""",
        (plugin_id, tenant_id or "", permission, user_id))


def missing_permissions(conn, plugin_id, manifest, tenant_id=""):
    required = set(manifest.get("permissions") or [])
    return sorted(required - granted_permissions(conn, plugin_id, tenant_id))


# ---------------------------------------------------------------- audit

def audit(conn, plugin_id, event_type, tenant_id=None, world_id=None, payload=None):
    conn.execute(
        """INSERT INTO plugin_events(plugin_id, world_id, tenant_id, event_type, payload_json)
           VALUES (?,?,?,?,?)""",
        (plugin_id, world_id, tenant_id, event_type,
         json.dumps(payload or {}, ensure_ascii=False)))


# ---------------------------------------------------------------- install/enable

def install(conn, tenant_id, plugin_id, version=None, manifest=None, source="builtin", user_id=None):
    """安装到租户（不自动启用）。manifest 为空时取 plugins 表里已注册版本。"""
    if manifest:
        h, errs = register_manifest(conn, manifest, source=source, user_id=user_id)
        if errs:
            return {"ok": False, "errors": errs}
        row = _plugin_row(conn, manifest["plugin_id"], manifest["version"])
    else:
        row = _plugin_row(conn, plugin_id, version)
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
    inst = conn.execute("SELECT * FROM plugin_installs WHERE tenant_id=? AND plugin_id=?",
                        (tenant_id, plugin_id)).fetchone()
    if not inst:
        return {"ok": False, "errors": ["not_installed"]}
    row = _plugin_row(conn, plugin_id, inst["version"])
    if not row:
        return {"ok": False, "errors": ["plugin_not_registered"]}
    mf = _manifest(row)
    for p in (grant or []):
        if p in (mf.get("permissions") or []):
            grant_permission(conn, plugin_id, p, user_id, tenant_id)
            audit(conn, plugin_id, "permission_grant", tenant_id=tenant_id,
                  world_id=world_id, payload={"permission": p, "via": "enable"})
    missing = missing_permissions(conn, plugin_id, mf, tenant_id)
    if missing:
        audit(conn, plugin_id, "enable_denied", tenant_id=tenant_id,
              world_id=world_id, payload={"missing": missing})
        raise PermissionRequired(missing)
    if mf.get("type") == "sim":
        if not world_id:
            world_id = conn.execute(
                """SELECT world_id FROM world_library_settings
                   WHERE tenant_id=? AND is_default_library=1 LIMIT 1""",
                (tenant_id,)).fetchone()
            world_id = world_id["world_id"] if world_id else None
        if not world_id:
            return {"ok": False, "errors": ["world_required"]}
    if world_id and not _owned_world(conn, tenant_id, world_id):
        return {"ok": False, "errors": ["world_not_in_tenant"]}
    cfg = dict(config or {})
    if mf.get("type") == "sim" and not cfg.get("epoch"):
        cfg["epoch"] = _now()
    conn.execute(
        """UPDATE plugin_installs SET enabled=1, world_id=?, config_json=?, updated_at=datetime('now')
           WHERE tenant_id=? AND plugin_id=?""",
        (world_id, json.dumps(cfg, ensure_ascii=False), tenant_id, plugin_id))
    audit(conn, plugin_id, "enable", tenant_id=tenant_id, world_id=world_id,
          payload={"version": row["version"], "config": cfg})
    return {"ok": True, "plugin_id": plugin_id, "enabled": True, "world_id": world_id,
            "config": cfg}


def disable(conn, tenant_id, plugin_id, user_id=None):
    r = conn.execute("SELECT * FROM plugin_installs WHERE tenant_id=? AND plugin_id=?",
                     (tenant_id, plugin_id)).fetchone()
    if not r:
        return {"ok": False, "errors": ["not_installed"]}
    conn.execute("""UPDATE plugin_installs SET enabled=0, updated_at=datetime('now')
                    WHERE tenant_id=? AND plugin_id=?""", (tenant_id, plugin_id))
    audit(conn, plugin_id, "disable", tenant_id=tenant_id, world_id=r["world_id"])
    return {"ok": True, "plugin_id": plugin_id, "enabled": False}


def uninstall(conn, tenant_id, plugin_id, user_id=None):
    r = conn.execute("SELECT * FROM plugin_installs WHERE tenant_id=? AND plugin_id=?",
                     (tenant_id, plugin_id)).fetchone()
    if not r:
        return {"ok": False, "errors": ["not_installed"]}
    conn.execute("DELETE FROM plugin_installs WHERE tenant_id=? AND plugin_id=?",
                 (tenant_id, plugin_id))
    audit(conn, plugin_id, "uninstall", tenant_id=tenant_id, world_id=r["world_id"])
    return {"ok": True, "plugin_id": plugin_id}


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


# ---------------------------------------------------------------- sim tick

def _due_installs(conn):
    rows = conn.execute(
        """SELECT i.*, p.type, p.manifest_json FROM plugin_installs i
           JOIN plugins p ON p.plugin_id=i.plugin_id AND p.version=i.version
           WHERE i.enabled=1 AND p.type='sim'""").fetchall()
    due = []
    now = datetime.now(timezone.utc)
    for r in rows:
        try:
            cfg = json.loads(r["config_json"] or "{}")
        except Exception:
            cfg = {}
        interval = max(5, int(cfg.get("interval_sec") or 30))
        last = conn.execute(
            """SELECT ts FROM plugin_events WHERE plugin_id=? AND tenant_id=?
               AND event_type='tick' ORDER BY id DESC LIMIT 1""",
            (r["plugin_id"], r["tenant_id"])).fetchone()
        ok = True
        if last and last["ts"]:
            try:
                ts = datetime.fromisoformat(last["ts"])
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                ok = (now - ts).total_seconds() >= interval
            except ValueError:
                ok = True
        if ok:
            due.append((r, cfg))
    return due


def run_due_sims(conn=None):
    """执行到期的 sim 插件；返回执行条数。供 tick_loop / 测试调用。"""
    own = conn is None
    if own:
        conn = get_conn()
    count = 0
    try:
        from app.worlds_api import _emit_event
        for r, cfg in _due_installs(conn):
            handler = SIM_HANDLERS.get(r["plugin_id"])
            if not handler:
                continue
            ctx = {"world_id": r["world_id"], "tenant_id": r["tenant_id"],
                   "config": cfg, "now": _now()}
            try:
                events = handler(conn, ctx) or []
            except Exception as e:
                logger.exception("sim plugin %s tick failed: %s", r["plugin_id"], e)
                audit(conn, r["plugin_id"], "tick_error", tenant_id=r["tenant_id"],
                      world_id=r["world_id"], payload={"error": str(e)[:300]})
                continue
            for ev in events:
                if r["world_id"]:
                    _emit_event(conn, r["world_id"], ev["event_type"], ev["payload"], None)
            audit(conn, r["plugin_id"], "tick", tenant_id=r["tenant_id"],
                  world_id=r["world_id"], payload={"events": len(events)})
            count += 1
        if own:
            conn.commit()
    finally:
        if own:
            conn.close()
    return count


async def tick_loop(interval=5):
    """常驻协程：每 5s 选一次到期 sim 插件。"""
    import asyncio
    while True:
        try:
            n = await asyncio.to_thread(run_due_sims)
            if n:
                logger.info("sim tick ran %s plugin(s)", n)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("sim tick loop error: %s", e)
        await asyncio.sleep(interval)
