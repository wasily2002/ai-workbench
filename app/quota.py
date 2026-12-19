# Proprietary module - see LICENSE-PROPRIETARY.md (NOT Apache-2.0).
"""配额：按套餐 `quota_json` 校验与累计用量。

指标枚举（D2）：`ask` / `storage_gb` / `compute_units` / `tokens`。
用量写 `usage_records`（明细）+ `usage_daily`（按日汇总），达到 80% / 100% 时落 `quota_alerts`。
"""
import json

from fastapi import HTTPException

from app.db import get_conn

METRICS = ("ask", "storage_gb", "compute_units", "tokens")


def get_plan_quota(tenant_id: str) -> dict:
    with get_conn() as conn:
        row = conn.execute(
            """SELECT p.quota_json FROM subscriptions s
               JOIN plans p ON p.id=s.plan_id
               WHERE s.tenant_id=? AND s.status IN ('active','trial')
               ORDER BY s.id DESC LIMIT 1""",
            (tenant_id,)).fetchone()
    if not row:
        return {}
    try:
        return json.loads(row["quota_json"] or "{}")
    except Exception:
        return {}


def current_usage(tenant_id: str, metric: str, period: str = "month") -> float:
    with get_conn() as conn:
        if period == "month":
            row = conn.execute(
                """SELECT COALESCE(SUM(quantity), 0) AS s FROM usage_records
                   WHERE tenant_id=? AND metric=? AND ts >= datetime('now','start of month')""",
                (tenant_id, metric)).fetchone()
        else:
            row = conn.execute(
                "SELECT COALESCE(SUM(quantity), 0) AS s FROM usage_records "
                "WHERE tenant_id=? AND metric=? AND ts >= datetime('now','start of day')",
                (tenant_id, metric)).fetchone()
    return float(row["s"] or 0)


def check_quota(tenant_id: str, metric: str, need: float = 1):
    quota = get_plan_quota(tenant_id).get(metric)
    if quota is None:
        return
    if current_usage(tenant_id, metric) + need > quota:
        raise HTTPException(429, f"quota_exceeded:{metric}")


def consume(tenant_id: str, metric: str, quantity: float, source: str = "api", ref_id: str = ""):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO usage_records(tenant_id, metric, quantity, source, ref_id) VALUES (?,?,?,?,?)",
            (tenant_id, metric, quantity, source, ref_id))
        conn.execute(
            """INSERT INTO usage_daily(tenant_id, date, metric, total)
               VALUES (?, date('now'), ?, ?)
               ON CONFLICT(tenant_id, date, metric) DO UPDATE SET
                 total = total + excluded.total,
                 updated_at = datetime('now')""",
            (tenant_id, metric, quantity))
        quota = get_plan_quota(tenant_id).get(metric)
        if quota:
            used = current_usage(tenant_id, metric)
            for pct in (80, 100):
                if used >= quota * pct / 100:
                    conn.execute(
                        "INSERT OR IGNORE INTO quota_alerts(tenant_id, metric, threshold_pct, alert_date) "
                        "VALUES (?,?,?, date('now'))",
                        (tenant_id, metric, pct))
        conn.commit()


def active_alerts(hours: int = 24) -> int:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM quota_alerts WHERE notified_at > datetime('now', ?)",
            (f"-{hours} hours",)).fetchone()
    return int(row["c"] or 0)
