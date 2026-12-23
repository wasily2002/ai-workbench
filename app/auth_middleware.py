"""鉴权中间件：局域网 token / Bearer 双通道。

- WORKBENCH_API_TOKEN 为空时视为开发模式，全部放行；
- 白名单：健康检查、登录注册、支付回调、静态资源、文档；
- 携带 X-LAN-Token 或 Authorization: Bearer <token> 命中即放行。
"""
from fastapi import Request
from fastapi.responses import JSONResponse

from app.config import settings

WHITELIST_PREFIXES = (
    "/api/health", "/api/auth/", "/api/payments/callback", "/api/esign/callback",
    "/static", "/docs", "/openapi.json", "/redoc", "/metrics",
    # /node/* 由 app.node_auth.node_guard 自己把关（DID 签名优先，token 兼容），
    # 不能先被共享 token 拦掉，否则节点间无法用密钥互认。
    "/node/",
    # /api/revrelay/* 是机器对机器的撤回中继（R88）：对端没有用户名密码。
    # 它自己的门槛是可选 WORKBENCH_RELAY_TOKEN + 下游 ingest 的验签——
    # 伪造的事件过不了签名，中继最多能多发垃圾，改不了"谁撤回了什么"。
    "/api/revrelay/",
)


def _whitelisted(path: str) -> bool:
    # 注意：不能用 "/" 作前缀——`startswith("/")` 等于全放行。
    # 首页与静态页面单独放行，业务接口仍由 token 把关。
    if path == "/" or path.endswith(".html"):
        return True
    return any(path == p or path.startswith(p) for p in WHITELIST_PREFIXES)


async def token_guard(request: Request, call_next):
    expected = settings.WORKBENCH_API_TOKEN
    if not expected or _whitelisted(request.url.path):
        return await call_next(request)
    lan = request.headers.get("x-lan-token")
    auth = request.headers.get("authorization", "")
    bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    if lan == expected or bearer == expected:
        return await call_next(request)
    detail = "missing_credentials" if not (lan or bearer) else "invalid_token"
    return JSONResponse({"detail": detail}, status_code=401)


def install(app):
    app.middleware("http")(token_guard)
    return app
