import secrets
from datetime import datetime, timedelta, timezone
from app.db import get_conn

BEIJING = timezone(timedelta(hours=8))


def issue_license_for_order(conn, order_id):
    order = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    if not order: return {"ok": False, "reason": "order_not_found"}
    if order["order_type"] == "effect": return _issue_effect(conn, order)
    if order["order_type"] == "dataset": return _issue_dataset(conn, order)
    return {"ok": True, "kind": "compute"}


def _issue_effect(conn, order):
    pkg = conn.execute("SELECT * FROM effect_packages WHERE effect_id=? ORDER BY id DESC LIMIT 1",
                       (order["ref_id"],)).fetchone()
    if not pkg: return {"ok": False, "reason": "effect_not_found"}
    token = secrets.token_urlsafe(24)
    expires = (datetime.now(BEIJING) + timedelta(days=365)).strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        """INSERT OR REPLACE INTO effect_licenses(order_id, effect_id, version, holder, issuer,
            license_token, status, scope, expires_at) VALUES (?,?,?,?,?,?,'active','use',?)""",
        (order["id"], pkg["effect_id"], pkg["version"], order["buyer"], order["seller"], token, expires))
    return {"ok": True, "kind": "effect", "license_token": token}


def _issue_dataset(conn, order):
    row = conn.execute("SELECT * FROM datasets WHERE id=?", (order["ref_id"],)).fetchone()
    if not row: return {"ok": False, "reason": "dataset_not_found"}
    ds = dict(row)
    if ds.get("registration_status") != "registered":
        return {"ok": False, "reason": "dataset_not_registered"}
    token = secrets.token_urlsafe(24)
    expires = (datetime.now(BEIJING) + timedelta(days=365)).strftime("%Y-%m-%d %H:%M:%S")
    scope = "compute" if ds.get("compute_only") else "compute+read"
    conn.execute(
        """INSERT OR REPLACE INTO dataset_licenses(order_id, dataset_id, holder, issuer,
            license_token, status, scope, expires_at) VALUES (?,?,?,?,?,'active',?,?)""",
        (order["id"], ds["id"], order["buyer"], order["seller"], token, scope, expires))
    return {"ok": True, "kind": "dataset", "license_token": token}
