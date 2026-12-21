"""PC 控制 API：读 / 写 / 列目录 / 执行受限命令 / 审计。

写与执行要求二次验证（用户开启 2FA 时 `check_step_up` 会强制 TOTP）。
根目录/命令白名单由环境变量控制，未配置时一律拒绝（见 app/pc_control.py）。
"""
from fastapi import APIRouter, Depends, HTTPException

from app import pc_control
from app.auth import current_user
from app.db import get_conn
from app.stepup import check_step_up

router = APIRouter()


def _guard(fn, *args):
    try:
        return fn(*args)
    except PermissionError as e:
        raise HTTPException(403, str(e))


@router.post("/api/pc/read")
def api_read(body: dict, user_id: int = Depends(current_user)):
    return _guard(pc_control.read_file, body.get("path", ""), user_id)


@router.post("/api/pc/write")
def api_write(body: dict, user_id: int = Depends(current_user)):
    check_step_up(user_id, body)
    return _guard(pc_control.write_file, body.get("path", ""), body.get("content", ""), user_id)


@router.post("/api/pc/ls")
def api_ls(body: dict, user_id: int = Depends(current_user)):
    return _guard(pc_control.list_dir, body.get("path", ""), user_id)


@router.post("/api/pc/run")
def api_run(body: dict, user_id: int = Depends(current_user)):
    check_step_up(user_id, body)
    return _guard(pc_control.run_command, body.get("cmd", ""), user_id)


@router.get("/api/pc/roots")
def api_roots(user_id: int = Depends(current_user)):
    """可访问根 / 允许的命令（页面用它填默认路径并解释拒绝原因）。"""
    return pc_control.roots()


@router.get("/api/pc/audit")
def api_audit(limit: int = 100, user_id: int = Depends(current_user)):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM pc_control_audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]
