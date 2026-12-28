"""R204：未成年人守护的 HTTP 面。路由前缀 `/api/minor`。

权限口径：**本人可读可改自己**；改别人的（运营/客服代操作）要求 `*` 权限（admin 角色）。
支付门禁本身不在这里——它在 `pay.create_topup` 里，接口只做查询、声明与干跑。
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app import minor, minor_pay
from app.auth import current_user
from app.rbac import get_user_permissions

router = APIRouter(prefix="/api/minor", tags=["minor"])


def _is_admin(uid: int) -> bool:
    return "*" in get_user_permissions(uid)


def _target(me: int, user_id: int | None) -> int:
    if not user_id or int(user_id) == int(me):
        return int(me)
    if _is_admin(me):
        return int(user_id)
    raise HTTPException(403, "forbidden:other_user")


class BindBody(BaseModel):
    member_id: int
    user_id: int | None = None


class BirthBody(BaseModel):
    birthdate: str
    user_id: int | None = None


class ConsentBody(BaseModel):
    guardian_name: str
    guardian_id_no: str = ""
    guardian_contact: str = ""
    user_id: int | None = None


class UserBody(BaseModel):
    user_id: int | None = None


class PrecheckBody(BaseModel):
    member_id: int
    cents: int


def _valid_birthdate(s: str) -> str:
    s = (s or "").strip()[:10]
    try:
        d = datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(400, "bad_birthdate")
    today = date.today()
    if d > today:
        raise HTTPException(400, "birthdate_in_future")
    if today.year - d.year > 120:
        raise HTTPException(400, "birthdate_too_old")
    return s


@router.get("/limits")
def get_limits():
    """档位与当前生效值（被 env 覆盖时返回覆盖后的值，前端不要自己写死）。"""
    rows = []
    for lo, hi, per, monthly in minor_pay.tiers():
        rows.append({"tier": f"{lo}_{hi}", "age_from": lo, "age_to": hi,
                     "per_order_cents": per, "monthly_cents": monthly,
                     "label": ("不满 8 周岁（不提供付费服务）" if hi == 8 else f"{lo}–{hi} 周岁")})
    return {"tiers": rows, "adult": {"per_order_cents": None, "monthly_cents": None},
            "strict": minor_pay.strict(), "month": minor_pay._month_key(),
            "source": "default" if minor_pay.tiers() == minor_pay.DEFAULT_TIERS
                      else "env WB_MINOR_LIMITS"}


@router.get("/status")
def get_status(user_id: int | None = None, me: int = Depends(current_user)):
    uid = _target(me, user_id)
    try:
        return minor_pay.status(uid)
    except ValueError:
        raise HTTPException(404, "user_not_found")


@router.post("/bind")
def post_bind(b: BindBody, me: int = Depends(current_user)):
    if b.user_id and int(b.user_id) != int(me) and not _is_admin(me):
        raise HTTPException(403, "forbidden:other_user")
    try:
        return minor_pay.bind_member(b.member_id, int(b.user_id or me))
    except ValueError as e:
        raise HTTPException(404, str(e))


@router.post("/birthdate")
def post_birthdate(b: BirthBody, me: int = Depends(current_user)):
    uid = _target(me, b.user_id)
    bd = _valid_birthdate(b.birthdate)
    return {**minor.set_birthdate(uid, bd), "age": minor.age_of(bd)}


@router.post("/guardian-consent")
def post_guardian_consent(b: ConsentBody, me: int = Depends(current_user)):
    uid = _target(me, b.user_id)
    name = (b.guardian_name or "").strip()
    if len(name) < 2:
        raise HTTPException(400, "guardian_name_required")
    # 身份证**只存哈希**，明文不落库、不回显（合规底线）
    id_hash = hashlib.sha256((b.guardian_id_no or "").strip().encode()).hexdigest() \
        if (b.guardian_id_no or "").strip() else ""
    res = minor.record_guardian_consent(uid, name, id_hash, (b.guardian_contact or "").strip()[:64])
    return {**res, "user_id": uid, "guardian_name": name, "id_stored": "sha256" if id_hash else "none"}


@router.post("/consent/revoke")
def post_revoke(b: UserBody | None = None, me: int = Depends(current_user)):
    uid = _target(me, b.user_id if b else None)
    return minor.revoke_consent(uid)


@router.post("/precheck")
def post_precheck(b: PrecheckBody):
    """干跑：给收银台前一步实时提示用。不落单，但被拒仍会留审计（这是刻意的）。"""
    return minor_pay.precheck(b.member_id, b.cents)


@router.get("/attempts")
def get_attempts(limit: int = 20, user_id: int | None = None, me: int = Depends(current_user)):
    if user_id and int(user_id) != int(me) and not _is_admin(me):
        raise HTTPException(403, "forbidden:other_user")
    return {"items": minor_pay.attempts(limit, user_id or me)}


@router.get("/members")
def get_members(me: int = Depends(current_user)):
    """两个清单：已经绑定到登录账号的成员、以及还没绑定的真人成员（用于点选绑定）。"""
    from app.db import get_conn
    with get_conn() as conn:
        bound = [dict(r) for r in conn.execute(
            """SELECT m.id, m.group_id, m.name, g.name AS group_name FROM chat_members m
               LEFT JOIN chat_groups g ON g.id=m.group_id WHERE m.user_id=? ORDER BY m.id""",
            (me,)).fetchall()]
        unbound = [dict(r) for r in conn.execute(
            """SELECT m.id, m.group_id, m.name, g.name AS group_name FROM chat_members m
               LEFT JOIN chat_groups g ON g.id=m.group_id
               WHERE m.user_id IS NULL AND m.kind='human' ORDER BY m.id DESC LIMIT 50""").fetchall()]
    return {"bound": bound, "unbound": unbound}
