"""WebRTC 串流（可选依赖 aiortc）。未安装时降级为 WebSocket 状态中继（ws_world）。"""
from fastapi import APIRouter

from app.config import settings
from app.db import get_conn

router = APIRouter()


def _have_aiortc():
    try:
        import aiortc  # noqa: F401
        return True
    except Exception:
        return False


@router.get("/api/stream/webrtc/capability")
def capability():
    available = _have_aiortc()
    return {"mode": settings.STREAM_MODE, "webrtc_available": available,
            "fallback": None if available else "websocket_relay", "ice_servers": []}


@router.post("/api/stream/webrtc/offer")
def offer(body: dict):
    token = body.get("token")
    with get_conn() as conn:
        row = conn.execute("SELECT world_id, expires_at, closed_at FROM world_sessions WHERE token=?",
                           (token,)).fetchone()
    if not row:
        return {"ok": False, "reason": "session_not_found"}
    if row["closed_at"]:
        return {"ok": False, "reason": "session_closed"}
    if not _have_aiortc():
        return {"ok": False, "reason": "webrtc_unavailable",
                "fallback": f"/ws/world/{row['world_id']}"}
    # aiortc 已安装时由运行期接管；此处仅返回协商入口，避免在 API 层阻塞
    return {"ok": True, "mode": "webrtc", "answer_pending": True,
            "session_endpoint": "/ws/world/" + row["world_id"]}
