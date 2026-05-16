"""Notification and messaging routes"""
import asyncio
from datetime import datetime, timedelta
from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import text
from models import UserMessageSend
from database import SyncSessionLocal
from user_table_manager import (
    execute_user_query,
    get_user_table_prefix,
    async_execute_user_query,
    async_execute_user_query_one,
)
from task_scheduler import _create_notification
import task_scheduler

router = APIRouter(prefix="/api/notifications", tags=["Notifications"])


@router.get("/{username}")
async def get_notifications(
    username: str,
    is_read: bool = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    """Get user's notification list"""
    prefix = get_user_table_prefix(username)
    offset = (page - 1) * page_size

    if is_read is not None:
        where = "WHERE is_read = %s"
        params = (int(is_read), page_size, offset)
        count_params = (int(is_read),)
    else:
        where = ""
        params = (page_size, offset)
        count_params = ()

    count_row = await async_execute_user_query_one(
        username,
        f"SELECT COUNT(*) as total FROM `{prefix}_notifications` {where}",
        count_params,
    )
    total = count_row["total"] if count_row else 0

    unread_row = await async_execute_user_query_one(
        username,
        f"SELECT COUNT(*) as cnt FROM `{prefix}_notifications` WHERE is_read = 0",
    )
    unread_count = unread_row["cnt"] if unread_row else 0

    rows = await async_execute_user_query(
        username,
        f"SELECT * FROM `{prefix}_notifications` {where} ORDER BY id DESC LIMIT %s OFFSET %s",
        params,
        fetch=True,
    )

    # Convert UTC to UTC+8 for display
    for row in rows:
        created_at = row.get("created_at")
        if created_at and isinstance(created_at, datetime):
            row["created_at"] = created_at + timedelta(hours=8)

    return {
        "notifications": rows,
        "total": total,
        "unread_count": unread_count,
    }


@router.put("/{username}/{notification_id}/read")
async def mark_as_read(username: str, notification_id: int):
    """Mark notification as read"""
    prefix = get_user_table_prefix(username)
    await async_execute_user_query(
        username,
        f"UPDATE `{prefix}_notifications` SET is_read = 1 WHERE id = %s",
        (notification_id,),
    )
    return {"success": True}


@router.put("/{username}/read-all")
async def mark_all_as_read(username: str):
    """Mark all notifications as read"""
    prefix = get_user_table_prefix(username)
    await async_execute_user_query(
        username,
        f"UPDATE `{prefix}_notifications` SET is_read = 1 WHERE is_read = 0",
    )
    return {"success": True}


@router.delete("/{username}/{notification_id}")
async def delete_notification(username: str, notification_id: int):
    """Delete a notification"""
    prefix = get_user_table_prefix(username)
    await async_execute_user_query(
        username,
        f"DELETE FROM `{prefix}_notifications` WHERE id = %s",
        (notification_id,),
    )
    return {"success": True}


@router.post("/{username}/send-message")
async def send_user_message(username: str, data: UserMessageSend):
    """
    Send message to another user:
    1. Check block list
    2. Write to message relay table
    3. Create notification for recipient
    4. Send WeChat notification if bound
    5. Create scheduled task if time specified
    """
    # Check block list
    db = SyncSessionLocal()
    try:
        result = db.execute(
            text("SELECT id FROM user_relation_blocks "
                 "WHERE from_username = :from_u AND to_username = :to_u"),
            {"from_u": username, "to_u": data.to_username},
        )
        if result.fetchone():
            raise HTTPException(status_code=403, detail="Message blocked")
    finally:
        db.close()

    # Check target exists
    db = SyncSessionLocal()
    try:
        result = db.execute(
            text("SELECT username FROM users WHERE username = :username"),
            {"username": data.to_username},
        )
        if not result.fetchone():
            raise HTTPException(status_code=404, detail="Target user not found")
    finally:
        db.close()

    # Write to relay table
    db = SyncSessionLocal()
    try:
        db.execute(
            text("INSERT INTO user_messages (from_username, to_username, content, scheduled_notify) "
                 "VALUES (:from_user, :to_user, :content, :schedule)"),
            {
                "from_user": username,
                "to_user": data.to_username,
                "content": data.content,
                "schedule": str(data.schedule_time) if data.schedule_time else None,
            },
        )
        db.commit()
    finally:
        db.close()

    # Create notification
    _create_notification(
        data.to_username, "message",
        f"Message from {username}", data.content,
        from_user=username,
    )

    # WeChat notification
    try:
        from wechat_integration import send_wechat_message
        wechat_msg = f"Message from {username}\n\n{data.content}"
        send_wechat_message(data.to_username, wechat_msg)
    except Exception:
        pass

    # WebSocket push
    if task_scheduler._ws_broadcast:
        try:
            task_scheduler._ws_broadcast(data.to_username, {
                "type": "notification",
                "data": {
                    "title": f"Message from {username}",
                    "content": data.content,
                    "from_user": username,
                },
            })
        except Exception:
            pass

    # Scheduled task if time specified
    if data.schedule_time:
        from task_scheduler import create_task
        create_task(
            data.to_username,
            {
                "title": f"Reminder from {username}",
                "description": data.content,
                "task_type": "once",
                "trigger_time": str(data.schedule_time),
                "notify_web": True,
                "notify_wechat": True,
            },
        )

    return {"success": True, "message": "Message sent"}
