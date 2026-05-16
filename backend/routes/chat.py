"""Chat routes - AI conversation"""
import asyncio
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from fastapi import APIRouter, HTTPException, Query
from models import ChatRequest
from ai_module import send_chat_message, get_chat_history_paginated, _get_user_identity
from user_table_manager import execute_user_query, get_user_table_prefix

router = APIRouter(prefix="/api/chat", tags=["Chat"])


# ========== Task/Reminder Detection ==========

TASK_PATTERNS = [
    r"(\d+)\s*min.*(?:remind|notify|alert|wake)",
    r"(\d+)\s*hour.*(?:remind|notify|alert|wake)",
    r"(\d+)\s*sec.*(?:remind|notify|alert|wake)",
    r"(?:remind|notify).*?(\d+)\s*min",
    r"(?:remind|notify).*?(\d+)\s*hour",
    r"(\d+):(\d+).*(?:remind|notify)",
    r"(?:remind|notify).*?(\d+):(\d+)",
    # Chinese patterns
    r"(\d+)\s*分钟.*(?:通知|提醒|叫|喊)",
    r"(\d+)\s*小时.*(?:通知|提醒|叫|喊)",
    r"(\d+)\s*秒.*(?:通知|提醒|叫|喊)",
    r"(?:通知|提醒).*?(\d+)\s*分钟",
    r"(?:通知|提醒).*?(\d+)\s*小时",
    r"(\d+):(\d+).*(?:通知|提醒|叫)",
    r"(?:通知|提醒).*?(\d+):(\d+)",
    r"(?:明天|后天)\s*(\d+)\s*[点时:](\d*)\s*(?:通知|提醒|叫)",
]


def _extract_target_from_message(message: str) -> str:
    """Extract notification target name from message"""
    m = re.search(r"(?:remind|notify|通知|提醒)\s*([^\s,，。！？!?：:\d]{1,20})", message)
    if m:
        return m.group(1).strip()
    return ""


def _resolve_target_name(name: str) -> str:
    """Resolve target name to username via progressive matching"""
    if not name:
        return ""
    from database import SyncSessionLocal
    from sqlalchemy import text
    for i in range(len(name), 1, -1):
        candidate = name[:i]
        db = SyncSessionLocal()
        try:
            result = db.execute(
                text("SELECT username FROM users WHERE username = :name"),
                {"name": candidate},
            )
            row = result.fetchone()
            if row:
                return row[0]
        finally:
            db.close()
    return ""


def _detect_and_create_task(username: str, message: str) -> bool:
    """Detect reminder/task requests in user message and auto-create them"""
    now = datetime.now(ZoneInfo("Asia/Shanghai")).replace(tzinfo=None)
    from task_scheduler import create_task
    trigger_time = None
    title = ""

    # Pattern: X minutes later
    m = re.search(r"(\d+)\s*(?:分钟|min).*(?:通知|提醒|remind|notify)", message)
    if not m:
        m = re.search(r"(?:通知|提醒|remind|notify).*?(\d+)\s*(?:分钟|min)", message)
    if m:
        trigger_time = now + timedelta(minutes=int(m.group(1)))
        title = f"Reminder: {message[:50]}"

    # Pattern: X hours later
    if not trigger_time:
        m = re.search(r"(\d+)\s*(?:小时|hour).*(?:通知|提醒|remind|notify)", message)
        if not m:
            m = re.search(r"(?:通知|提醒|remind|notify).*?(\d+)\s*(?:小时|hour)", message)
        if m:
            trigger_time = now + timedelta(hours=int(m.group(1)))
            title = f"Reminder: {message[:50]}"

    # Pattern: X seconds later
    if not trigger_time:
        m = re.search(r"(\d+)\s*(?:秒|sec).*(?:通知|提醒|remind|notify)", message)
        if m:
            trigger_time = now + timedelta(seconds=int(m.group(1)))
            title = f"Reminder: {message[:50]}"

    # Pattern: HH:MM
    if not trigger_time:
        m = re.search(r"(\d{1,2}):(\d{2}).*(?:通知|提醒|remind|notify)", message)
        if not m:
            m = re.search(r"(?:通知|提醒|remind|notify).*?(\d{1,2}):(\d{2})", message)
        if m:
            hour, minute = int(m.group(1)), int(m.group(2))
            trigger_time = now.replace(hour=hour, minute=minute, second=0)
            if trigger_time <= now:
                trigger_time += timedelta(days=1)
            title = f"Reminder: {message[:50]}"

    # Pattern: immediate
    if not trigger_time:
        if re.search(r"(?:立刻|立即|马上|now|immediately)\s*(?:通知|提醒|remind|notify)", message) \
                or re.search(r"(?:通知|提醒|remind|notify).*(?:立刻|立即|马上|now|immediately)", message):
            trigger_time = now + timedelta(seconds=1)
            title = f"Reminder: {message[:50]}"

    # Fallback: message contains remind/notify keywords
    if not trigger_time:
        if re.search(r"通知|提醒|remind|notify", message):
            trigger_time = now + timedelta(seconds=1)
            title = f"Reminder: {message[:50]}"

    if not trigger_time:
        return False

    # Check if targeting another user
    target_name = _extract_target_from_message(message)
    target_username = _resolve_target_name(target_name) if target_name else ""

    if target_name and not target_username:
        return False

    if target_username and target_username != username:
        desc = f"__target__{target_username}\nReminder from {username}: {message[:200]}"
        task_data = {
            "title": title,
            "description": desc,
            "task_type": "once",
            "trigger_time": trigger_time.strftime("%Y-%m-%d %H:%M:%S"),
            "notify_web": True,
            "notify_wechat": True,
        }
        try:
            task = create_task(username, task_data)
            if task:
                return True
        except Exception:
            pass
        return True

    # Self-reminder
    task_data = {
        "title": title,
        "description": f"User reminder: {message[:200]}",
        "task_type": "once",
        "trigger_time": trigger_time.strftime("%Y-%m-%d %H:%M:%S"),
        "notify_web": True,
        "notify_wechat": False,
    }
    try:
        task = create_task(username, task_data)
        if task:
            return True
    except Exception:
        pass
    return False


# ========== Chat Endpoint ==========

@router.post("/{username}")
async def chat(username: str, data: ChatRequest):
    """Send chat message - AI generates response"""
    try:
        result = await asyncio.to_thread(
            send_chat_message,
            username=username,
            user_message=data.content,
            chat_type=data.chat_type.value,
            npc_id=data.npc_id,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail="AI service temporarily unavailable.")

    # Detect reminder requests
    if _detect_and_create_task(username, data.content):
        result["task_created"] = True

    return result


@router.get("/{username}/history")
async def get_chat_history(
    username: str,
    chat_type: str = Query("ai"),
    npc_id: str = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    """Get chat history (paginated)"""
    result = await asyncio.to_thread(
        get_chat_history_paginated,
        username=username,
        chat_type=chat_type,
        npc_id=npc_id,
        page=page,
        page_size=page_size,
    )
    return result


@router.get("/{username}/npcs")
async def get_npc_list(username: str):
    """Get available NPC list"""
    from database import SyncSessionLocal
    from sqlalchemy import text
    import json

    db = SyncSessionLocal()
    try:
        result = db.execute(
            text("SELECT config_value FROM system_config WHERE config_key = 'npc_list'")
        )
        row = result.fetchone()
        if row and row[0]:
            data = json.loads(row[0])
            return data.get("npcs", [])
    finally:
        db.close()
    return []
