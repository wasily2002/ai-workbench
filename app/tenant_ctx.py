"""统一「这条请求属于哪个租户」的解析（R200）。

以前两套：`files_api` 上传只认 `X-Tenant-Id` 头（没头就落 `default`），
而 `viewer_api` 的预览会**先从 Bearer 解析用户租户**、再退化到 `default`。
于是同一个用户在页面里上传的文件落在 `default`，点开预览却按自己的租户查 → 404
（R200 界面自检就撞上了：上传 200，`/raw` 报 `file_not_found`）。

现在统一成：显式 `X-Tenant-Id` 头 > Bearer 解析出的用户租户 > `default`。
上传、列表、预览、AI 整理都走这一个函数，写和读永远同一口径。
"""
from __future__ import annotations


def tenant_of(request, header: str | None = None) -> str:
    if header:
        return header
    try:
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            from app.auth import resolve_user
            from app.tenant import resolve_tenant
            uid = resolve_user(auth.split(" ", 1)[1].strip())
            if uid:
                return resolve_tenant(uid).get("tenant_id") or "default"
    except Exception:
        pass
    return "default"
