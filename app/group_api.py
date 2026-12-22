"""群聊的 HTTP 面（R52）：群、成员、消息。

「把 AI 拉进群」这件事在接口上就三步：建群 → 拉成员 → 发消息；发消息时只有被 @ 的 AI 才会回答。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app import group_chat

router = APIRouter(prefix="/api/group", tags=["group-chat"])

_CODES = {"group_not_found": 404, "member_not_found": 404, "model_not_found": 404,
          "name_required": 400, "text_required": 400}


def _err(e: group_chat.GroupError):
    raise HTTPException(_CODES.get(e.code, 400), e.code)


@router.get("/groups")
def list_groups(limit: int = 30):
    return {"groups": group_chat.list_groups(limit)}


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
        return group_chat.add_member(gid, b.get("name", ""), b.get("kind", "ai"), b.get("model", ""))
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
        return group_chat.post_message(gid, b.get("text", ""), b.get("as_member"))
    except group_chat.GroupError as e:
        _err(e)
