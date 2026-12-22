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
          "cannot_grab_own": 409, "redpacket_empty": 409, "redpacket_expired": 409,
          # R59 任务卡
          "task_not_found": 404, "title_required": 400, "bad_status": 400, "bad_priority": 400}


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
def group_detail(gid: int, around: int | None = None):
    try:
        return group_chat.group_detail(gid, around)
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
    task_id = b.get("task_id")
    try:
        group_chat.open_message(gid, text, b.get("as_member"), kind=kind, media=media,
                                task_id=task_id, dry=True)  # 只校验：非法就 400，不开流；落库由 post_stream 做
    except group_chat.GroupError as e:
        _err(e)

    def gen():
        try:
            for ev in group_chat.post_stream(gid, text, b.get("as_member"), parallel=True,
                                             task_id=task_id):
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
async def upload(gid: int, file: UploadFile = File(...), kind: str = ""):
    """图片/文件/语音/视频先上传拿 `media`，再带 `kind`+`media` 发一条消息。"""
    from app import group_media

    try:
        group_chat.group_detail(gid)
    except group_chat.GroupError as e:
        _err(e)
    data = await file.read()
    try:
        media = group_media.save(gid, file.filename or "file", data, hint=kind)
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


# ---------------- 任务卡（R59） ----------------

@router.post("/groups/{gid}/tasks")
def create_task(gid: int, body: dict):
    """建一张任务卡：一条任务对应群里一条 `kind='task'` 的消息。"""
    from app import group_task

    b = body or {}
    try:
        return group_task.create(gid, b.get("title", ""), b.get("brief", ""),
                                 b.get("owner_mid"), b.get("priority", "normal"),
                                 b.get("due_at"), b.get("as_member"))
    except group_chat.GroupError as e:
        _err(e)


@router.get("/groups/{gid}/tasks")
def list_tasks(gid: int, status: str | None = None, limit: int = 50):
    from app import group_task

    try:
        group_chat.group_detail(gid)
        return {"tasks": group_task.list_tasks(gid, status, limit)}
    except group_chat.GroupError as e:
        _err(e)


@router.get("/groups/{gid}/tasks/{tid}")
def task_detail(gid: int, tid: int):
    from app import group_task

    try:
        return group_task.detail(gid, tid)
    except group_chat.GroupError as e:
        _err(e)


@router.patch("/groups/{gid}/tasks/{tid}")
def update_task(gid: int, tid: int, body: dict):
    from app import group_task

    b = body or {}
    try:
        return group_task.update(gid, tid, b.get("status"), b.get("owner_mid"), b.get("title"),
                                 b.get("brief"), b.get("priority"), b.get("due_at"),
                                 b.get("as_member"))
    except group_chat.GroupError as e:
        _err(e)


@router.post("/groups/{gid}/tasks/{tid}/claim")
def claim_task(gid: int, tid: int, body: dict | None = None):
    from app import group_task

    try:
        return group_task.claim(gid, tid, (body or {}).get("as_member"))
    except group_chat.GroupError as e:
        _err(e)


@router.post("/groups/{gid}/tasks/{tid}/notes")
def task_note(gid: int, tid: int, body: dict):
    from app import group_task

    b = body or {}
    try:
        return group_task.note(gid, tid, b.get("text", ""), b.get("as_member"))
    except group_chat.GroupError as e:
        _err(e)


@router.get("/groups/{gid}/tasks/{tid}/prompt")
def task_prompt(gid: int, tid: int):
    """「让 AI 接手」要发的那句话（前端拿去填输入框，人还能改）。"""
    from app import group_task

    try:
        return group_task.sweep_status(gid, tid)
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


# ---------------- R60 搜索 / 待办我 ----------------

@router.get("/search")
def search(q: str = "", gid: int | None = None, mid: int | None = None,
           kind: str | None = None, since: str | None = None, until: str | None = None,
           task_id: int | None = None, limit: int = 50, offset: int = 0):
    from app import group_search

    return group_search.search(q=q, gid=gid, mid=mid, kind=kind, since=since,
                               until=until, task_id=task_id, limit=limit, offset=offset)


@router.get("/inbox")
def inbox(as_member: int | None = None, limit: int = 40):
    from app import group_search

    return group_search.inbox(as_member=as_member, limit=limit)


# ---------------- R61 AI 成员设置 / 长对话摘要 / 群二维码 ----------------

@router.get("/groups/{gid}/members/{mid}/profile")
def member_profile(gid: int, mid: int):
    try:
        return group_chat.member_profile(gid, mid)
    except group_chat.GroupError as e:
        _err(e)


@router.patch("/groups/{gid}/members/{mid}/profile")
def set_member_profile(gid: int, mid: int, body: dict):
    try:
        return group_chat.set_member_profile(gid, mid, body or {})
    except group_chat.GroupError as e:
        _err(e)


@router.get("/groups/{gid}/summary")
def group_summary(gid: int):
    from app import group_summary as gs

    try:
        group_chat.group_detail(gid)
    except group_chat.GroupError as e:
        _err(e)
    return {"summary": gs.latest(gid)}


@router.post("/groups/{gid}/summarize")
def make_summary(gid: int, body: dict | None = None):
    from app import group_summary as gs

    b = body or {}
    try:
        group_chat.group_detail(gid)
    except group_chat.GroupError as e:
        _err(e)
    return gs.build(gid, b.get("upto"), use_model=bool(b.get("use_model", True)))


@router.get("/groups/{gid}/qrcode")
def group_qrcode(gid: int, base: str = ""):
    """群二维码：内容是「带口令的进群链接」，扫了就能输口令进同一个群。"""
    import io

    import segno

    try:
        d = group_chat.group_detail(gid)
    except group_chat.GroupError as e:
        _err(e)
    code = (d["group"].get("join_code") or "").strip()
    root = (base or "").rstrip("/") or "http://127.0.0.1:8010"
    target = f"{root}/hud/group.html?join={code}" if code else f"{root}/hud/group.html?gid={gid}"
    qr = segno.make(target, error="m")
    buf = io.BytesIO()
    qr.save(buf, kind="svg", scale=4, border=2, dark="#eaf1ff", light=None, xmldecl=False)
    return {"ok": True, "join_code": code, "target": target,
            "svg": buf.getvalue().decode("utf-8")}
