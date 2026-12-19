"""站内通知接口（SLA 提醒/超时/升级落到这里）。"""
from fastapi import APIRouter, Depends

from app import notify
from app.auth import current_user

router = APIRouter()


@router.get("/api/notifications")
def list_notifications(limit: int = 50, unread_only: bool = False,
                       user_id: int = Depends(current_user)):
    return {"items": notify.list_for(user_id, limit, unread_only),
            "unread": notify.unread_count(user_id)}


@router.get("/api/notifications/count")
def notifications_count(user_id: int = Depends(current_user)):
    return {"unread": notify.unread_count(user_id)}


@router.post("/api/notifications/{notification_id}/read")
def read_notification(notification_id: int, user_id: int = Depends(current_user)):
    return {"id": notification_id, "changed": notify.mark_read(user_id, notification_id),
            "unread": notify.unread_count(user_id)}


@router.post("/api/notifications/read_all")
def read_all(user_id: int = Depends(current_user)):
    return {"changed": notify.mark_all_read(user_id), "unread": 0}
