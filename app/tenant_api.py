"""租户与计费 API：切租户、看用量、套餐列表、订阅与绑卡（D3）。"""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException

from app.auth import current_user
from app.db import get_conn
from app.quota import METRICS, current_usage, get_plan_quota
from app.tenant import current_tenant

router = APIRouter()


@router.get("/api/tenants")
def list_my_tenants(user_id: int = Depends(current_user)):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT t.id, t.name, t.slug, t.plan_id, t.status, t.data_residency,
                      tm.role, tm.joined_at
               FROM tenant_members tm JOIN tenants t ON t.id=tm.tenant_id
               WHERE tm.user_id=? ORDER BY tm.joined_at""",
            (user_id,)).fetchall()]


@router.post("/api/tenants/switch/{tenant_id}")
def switch_tenant(tenant_id: str, user_id: int = Depends(current_user)):
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM tenant_members WHERE tenant_id=? AND user_id=?",
                            (tenant_id, user_id)).fetchone():
            raise HTTPException(403, "not_a_member")
        conn.execute(
            """INSERT INTO user_tenant_context(user_id, current_tenant_id) VALUES (?,?)
               ON CONFLICT(user_id) DO UPDATE SET current_tenant_id=excluded.current_tenant_id""",
            (user_id, tenant_id))
        conn.commit()
    return {"tenant_id": tenant_id, "switched": True}


@router.get("/api/usage")
def my_usage(ctx: dict = Depends(current_tenant)):
    tenant_id = ctx["tenant_id"]
    quota = get_plan_quota(tenant_id)
    return {
        "tenant_id": tenant_id,
        "role": ctx["role"],
        "metrics": {m: {"used": current_usage(tenant_id, m), "quota": quota.get(m)} for m in METRICS},
    }


@router.get("/api/plans")
def list_plans():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM plans WHERE active=1 ORDER BY sort_order").fetchall()]


@router.get("/api/subscription")
def my_subscription(ctx: dict = Depends(current_tenant)):
    with get_conn() as conn:
        row = conn.execute(
            """SELECT s.*, p.name AS plan_name, p.monthly_price_cents
               FROM subscriptions s LEFT JOIN plans p ON p.id=s.plan_id
               WHERE s.tenant_id=? ORDER BY s.id DESC LIMIT 1""",
            (ctx["tenant_id"],)).fetchone()
    return dict(row) if row else {}


@router.post("/api/payment-methods")
def add_payment_method(body: dict, ctx: dict = Depends(current_tenant)):
    """绑卡（D3）。本期只存掩码，不做真实扣款；provider 为 mock。"""
    card = (body.get("card_no") or "").replace(" ", "")
    if len(card) < 4:
        raise HTTPException(400, "card_no_required")
    pm_id = f"pm_{uuid.uuid4().hex[:10]}"
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO payment_methods(id, tenant_id, provider, masked, is_default) VALUES (?,?,?,?,1)",
            (pm_id, ctx["tenant_id"], body.get("provider", "mock"), "**** **** **** " + card[-4:]))
        conn.commit()
    return {"id": pm_id, "tenant_id": ctx["tenant_id"], "masked": "**** **** **** " + card[-4:]}


@router.post("/api/subscription/upgrade")
def upgrade_plan(body: dict, ctx: dict = Depends(current_tenant)):
    """升级套餐：免费版直接生效；付费版必须有支付方式（绑卡）。"""
    plan_id = body.get("plan_id")
    with get_conn() as conn:
        plan = conn.execute("SELECT * FROM plans WHERE id=? AND active=1", (plan_id,)).fetchone()
        if not plan:
            raise HTTPException(404, "plan_not_found")
        pm_id = body.get("payment_method_id")
        if plan["monthly_price_cents"] > 0:
            if not pm_id:
                raise HTTPException(402, "payment_method_required")
            if not conn.execute("SELECT id FROM payment_methods WHERE id=? AND tenant_id=?",
                                (pm_id, ctx["tenant_id"])).fetchone():
                raise HTTPException(404, "payment_method_not_found")
        start = datetime.now(timezone.utc)
        end = start + timedelta(days=30)
        conn.execute("UPDATE subscriptions SET status='replaced' WHERE tenant_id=? AND status='active'",
                     (ctx["tenant_id"],))
        cur = conn.execute(
            """INSERT INTO subscriptions(tenant_id, plan_id, status, period_start, period_end, payment_method_id)
               VALUES (?,?, 'active', ?, ?, ?)""",
            (ctx["tenant_id"], plan_id, start.isoformat(timespec="seconds"),
             end.isoformat(timespec="seconds"), pm_id))
        conn.execute("UPDATE tenants SET plan_id=?, updated_at=datetime('now') WHERE id=?",
                     (plan_id, ctx["tenant_id"]))
        conn.commit()
    try:
        from app import metrics
        metrics.ORDER_SUCCESS.labels(kind="subscription_upgrade").inc()
    except Exception:
        pass
    return {"subscription_id": cur.lastrowid, "tenant_id": ctx["tenant_id"],
            "plan_id": plan_id, "period_end": end.isoformat(timespec="seconds")}
