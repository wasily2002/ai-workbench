# Proprietary module - see LICENSE-PROPRIETARY.md (NOT Apache-2.0).
"""跨境数据流控：默认境内处理，境外 endpoint 一律拦截。

规则：
- ALLOW_OVERSEAS=false（默认）时，任何非境内 endpoint 被拒绝；
- ALLOWED_ENDPOINT_DOMAINS 白名单优先（命中的域名视为已备案可出境）；
- endpoint 为空视为本地处理，放行。
"""
from urllib.parse import urlparse

from app.config import settings
from app.db import get_conn

OVERSEAS_MARKERS = (".com", ".io", ".ai", ".net", ".co", ".org", ".dev", ".app", ".cloud")
DOMESTIC_MARKERS = (".cn", ".com.cn", ".net.cn", ".local", "127.0.0.1", "localhost")


def classify_endpoint(endpoint):
    """返回 domestic / overseas / unknown。"""
    if not endpoint:
        return "domestic"
    host = urlparse(endpoint if "://" in endpoint else "http://" + endpoint).hostname or ""
    host = host.lower()
    if not host:
        return "unknown"
    if any(host == m or host.endswith(m) for m in DOMESTIC_MARKERS):
        return "domestic"
    if any(host.endswith(m) for m in OVERSEAS_MARKERS):
        return "overseas"
    return "unknown"


def is_allowed(endpoint):
    kind = classify_endpoint(endpoint)
    if kind == "domestic":
        return True, "domestic"
    host = (urlparse(endpoint if "://" in endpoint else "http://" + endpoint).hostname or "").lower()
    for d in settings.ALLOWED_ENDPOINT_DOMAINS:
        if host == d.lower() or host.endswith("." + d.lower()):
            return True, "allowlisted"
    if settings.ALLOW_OVERSEAS:
        return True, "overseas_allowed_by_config"
    return False, "cross_border_blocked"


def guard_endpoint(endpoint):
    """不合规时抛 403 cross_border_blocked。"""
    from fastapi import HTTPException
    ok, reason = is_allowed(endpoint)
    if not ok:
        raise HTTPException(403, "cross_border_blocked")
    return reason


def log_transfer(dataset_id, endpoint, direction="outbound", detail=""):
    ok, reason = is_allowed(endpoint)
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO dataset_access_log(dataset_id, actor, action) VALUES (?,?,?)",
            (dataset_id, f"cross_border:{direction}:{endpoint or 'local'}", reason))
        conn.commit()
    return {"allowed": ok, "reason": reason, "dataset_id": dataset_id}
