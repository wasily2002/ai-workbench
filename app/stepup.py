"""敏感操作二次验证（step-up）。

口径：
- 仅对**已开启 2FA** 的用户生效；未开启的用户保持 MVP 行为（不阻断），
  否则会与"2FA 选配"的产品定位冲突；
- 接受的凭据：`totp`（6 位）或 `backup_code`（一次性）；
- 错误码区分"没给"与"给错"：401 `step_up_required` / 403 `invalid_step_up_code`，
  前端据此决定是"弹二次验证框"还是"提示码错"。
"""
from fastapi import HTTPException

from app import twofa


def check_step_up(user_id, body=None):
    if not twofa.is_enabled(user_id):
        return {"required": False, "ok": True}
    body = body or {}
    totp = (body.get("totp") or "").strip()
    if totp:
        if twofa.verify(user_id, totp).get("ok"):
            return {"required": True, "ok": True, "method": "totp"}
        raise HTTPException(403, "invalid_step_up_code")
    backup = (body.get("backup_code") or "").strip()
    if backup:
        res = twofa.consume_backup_code(user_id, backup)
        if res.get("ok"):
            return {"required": True, "ok": True, "method": "backup_code",
                    "remaining": res.get("remaining")}
        raise HTTPException(403, "invalid_step_up_code")
    raise HTTPException(401, "step_up_required")


def status(user_id):
    enabled = twofa.is_enabled(user_id)
    return {"totp_enabled": enabled,
            "step_up_required": enabled,
            "backup_codes_remaining": twofa.remaining_backup_codes(user_id) if enabled else 0}
