"""群聊的 HTTP 面（R52）：群、成员、消息。

「把 AI 拉进群」这件事在接口上就三步：建群 → 拉成员 → 发消息；发消息时只有被 @ 的 AI 才会回答。
"""

from __future__ import annotations

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

import json

from app import group_chat

router = APIRouter(prefix="/api/group", tags=["group-chat"])

_CODES = {"group_not_found": 404, "member_not_found": 404, "model_not_found": 404,
          "name_required": 400, "text_required": 400, "nothing_pending": 409,
          "code_required": 400, "bad_rank": 400, "owner_locked": 409,
          "nothing_to_update": 400, "message_not_found": 404,
          "revoke_too_late": 409, "not_allowed": 403,
          # R58 红包
          "redpacket_not_found": 404, "amount_required": 400, "amount_too_large": 400,
          "amount_too_small": 400, "count_out_of_range": 400, "balance_low": 409,
          "cannot_grab_own": 409, "redpacket_empty": 409, "redpacket_expired": 409}


def _err(e: group_chat.GroupError):
    raise HTTPException(_CODES.get(e.code, 400), e.code)


@router.get("/groups")
def list_groups(limit: int = 30):
    return {"groups": group_chat.list_groups(limit)}


@router.get("/presets")
def presets():
    """花名册：加人时先选「它是干什么的、能碰哪些工具」。"""
    return {"presets": group_chat.presets()}


@router.post("/groups")
def create_group(body: dict | None = None):
    b = body or {}
    return group_chat.create_group(b.get("name", ""), b.get("topic", ""))


@router.get("/groups/{gid}")
def group_detail(gid: int):
    try:
        return group_chat.group_detail(gid)
    except group_chat.GroupError as e:
        _err(e)


@router.delete("/groups/{gid}")
def delete_group(gid: int):
    try:
        return group_chat.delete_group(gid)
    except group_chat.GroupError as e:
        _err(e)


@router.post("/groups/{gid}/members")
def add_member(gid: int, body: dict):
    b = body or {}
    try:
        return group_chat.add_member(gid, b.get("name", ""), b.get("kind", "ai"), b.get("model", ""),
                                     preset=b.get("preset", ""), role=b.get("role", ""),
                                     skills=b.get("skills"))
    except group_chat.GroupError as e:
        _err(e)


@router.delete("/groups/{gid}/members/{mid}")
def remove_member(gid: int, mid: int):
    try:
        return group_chat.remove_member(gid, mid)
    except group_chat.GroupError as e:
        _err(e)


@router.patch("/groups/{gid}/members/{mid}/model")
def set_member_model(gid: int, mid: int, body: dict):
    try:
        return group_chat.set_member_model(gid, mid, (body or {}).get("model", ""))
    except group_chat.GroupError as e:
        _err(e)


@router.post("/groups/{gid}/messages")
def post_message(gid: int, body: dict):
    b = body or {}
    try:
        return group_chat.post_message(gid, b.get("text", ""), b.get("as_member"),
                                       kind=b.get("kind") or "text", media=b.get("media"))
    except group_chat.GroupError as e:
        _err(e)


@router.post("/groups/{gid}/stream")
def post_stream(gid: int, body: dict):
    """流式发消息（R53）：SSE 推 human / start / plan / tool / delta / pending / msg / end / done。

    用 POST 而不是 EventSource：群里发的是带 `@名字` 的正文，走 query 串既难编码也会进日志。
    前端用 fetch + ReadableStream 读，和副驾那个流式页是同一套写法。
    R56：图片/文件消息也走这条（`kind` + 先上传拿到的 `media`），@ 多个成员时并行。
    """
    b = body or {}
    text = b.get("text", "")
    kind = b.get("kind") or "text"
    media = b.get("media")
    try:
        group_chat.open_message(gid, text, b.get("as_member"), kind=kind, media=media)  # 非法就 400，不开流
    except group_chat.GroupError as e:
        _err(e)

    def gen():
        try:
            for ev in group_chat.post_stream(gid, text, b.get("as_member"), parallel=True):
                yield _sse(ev)
        except Exception as e:   # 流里出错也要给前端一句人话，否则页面停在「正在想…」
            yield _sse({"type": "error", "error": f"{type(e).__name__}: {e}"})
        yield "data: [DONE]\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _sse(ev: dict) -> str:
    return "data: " + json.dumps(ev, ensure_ascii=False, default=str) + "\n\n"


@router.get("/groups/{gid}/events")
def group_events(gid: int):
    """实时订阅一个群（R56）：别人发的消息、成员变动、群设置改动都会推过来。

    SSE 而不是 WebSocket：这里只需要「服务端 → 页面」单向，SSE 自带断线重连、
    不用在前端维护心跳和重连状态机；发消息仍然走 POST。
    """
    try:
        group_chat.group_detail(gid)
    except group_chat.GroupError as e:
        _err(e)
    from app import group_bus

    def gen():
        q = group_bus.subscribe(gid)
        try:
            yield _sse({"type": "hello", "group_id": gid})
            while True:
                try:
                    ev = q.get(timeout=15)
                    yield _sse(ev)
                except Exception:
                    yield ": ping\n\n"          # 心跳：让代理/浏览器知道连接还活着
        finally:
            group_bus.unsubscribe(gid, q)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/groups/{gid}/media/{name}")
def get_media(gid: int, name: str):
    from fastapi.responses import FileResponse
    from app import group_media

    p = group_media.resolve(gid, name)
    if not p:
        raise HTTPException(404, "media_not_found")
    return FileResponse(str(p))


@router.post("/groups/{gid}/upload")
async def upload(gid: int, file: UploadFile = File(...)):
    """图片/文件先上传拿 `media`，再带 `kind`+`media` 发一条消息。"""
    from app import group_media

    try:
        group_chat.group_detail(gid)
    except group_chat.GroupError as e:
        _err(e)
    data = await file.read()
    try:
        media = group_media.save(gid, file.filename or "file", data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "media": media, "kind": media["kind"]}


@router.patch("/groups/{gid}")
def update_group(gid: int, body: dict):
    b = body or {}
    try:
        return group_chat.update_group(gid, name=b.get("name"), topic=b.get("topic"),
                                       notice=b.get("notice"))
    except group_chat.GroupError as e:
        _err(e)


@router.patch("/groups/{gid}/members/{mid}/rank")
def set_rank(gid: int, mid: int, body: dict):
    try:
        return group_chat.set_rank(gid, mid, (body or {}).get("rank", ""))
    except group_chat.GroupError as e:
        _err(e)


@router.get("/groups/{gid}/unread")
def unread(gid: int, as_member: int | None = None):
    try:
        group_chat.group_detail(gid)
        return group_chat.unread(gid, as_member)
    except group_chat.GroupError as e:
        _err(e)


@router.post("/groups/{gid}/read")
def mark_read(gid: int, body: dict | None = None):
    b = body or {}
    try:
        return group_chat.mark_read(gid, b.get("last_id"), b.get("as_member"))
    except group_chat.GroupError as e:
        _err(e)


@router.post("/groups/{gid}/messages/{mid}/revoke")
def revoke(gid: int, mid: int, body: dict | None = None):
    try:
        return group_chat.revoke_message(gid, mid, (body or {}).get("as_member"))
    except group_chat.GroupError as e:
        _err(e)


@router.patch("/groups/{gid}/join-code")
def set_join_code(gid: int, body: dict):
    try:
        return group_chat.set_join_code(gid, (body or {}).get("code", ""))
    except group_chat.GroupError as e:
        _err(e)


@router.post("/groups/join")
def join_by_code(body: dict):
    """面对面建群：输同样的 4 位数字就进同一个群。"""
    b = body or {}
    try:
        return group_chat.join_by_code(b.get("code", ""), b.get("name", ""))
    except group_chat.GroupError as e:
        _err(e)


@router.post("/groups/{gid}/members/{mid}/confirm")
def confirm_member(gid: int, mid: int):
    try:
        return group_chat.confirm_member(gid, mid)
    except group_chat.GroupError as e:
        _err(e)


# ---------------- 红包与钱包（R58） ----------------

@router.post("/groups/{gid}/redpackets")
def send_redpacket(gid: int, body: dict):
    """发红包：`total_cents`（分）/ `count` / `kind`(random|equal) / `blessing`。先扣钱包再落消息。"""
    from app import group_redpacket

    b = body or {}
    try:
        return group_redpacket.send(gid, b.get("as_member"), b.get("total_cents", 0),
                                    b.get("count", 1), b.get("kind", "random"), b.get("blessing", ""))
    except group_chat.GroupError as e:
        _err(e)


@router.get("/groups/{gid}/redpackets/{rpid}")
def redpacket(gid: int, rpid: int, as_member: int | None = None):
    from app import group_redpacket

    try:
        return {"state": group_redpacket.view(gid, rpid, as_member)}
    except group_chat.GroupError as e:
        _err(e)


@router.post("/groups/{gid}/redpackets/{rpid}/claim")
def claim_redpacket(gid: int, rpid: int, body: dict | None = None):
    from app import group_redpacket

    try:
        return group_redpacket.claim(gid, rpid, (body or {}).get("as_member"))
    except group_chat.GroupError as e:
        _err(e)


@router.get("/groups/{gid}/wallet")
def wallet(gid: int, as_member: int | None = None):
    from app import group_redpacket

    try:
        return group_redpacket.wallet(gid, as_member)
    except group_chat.GroupError as e:
        _err(e)


@router.post("/groups/{gid}/wallet/topup")
def wallet_topup(gid: int, body: dict):
    from app import group_redpacket

    b = body or {}
    try:
        return group_redpacket.topup(gid, b.get("cents", 0), b.get("as_member"))
    except group_chat.GroupError as e:
        _err(e)
