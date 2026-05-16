"""AI Chat Module - supports any OpenAI-compatible API"""
import json
import re
import sys
from typing import Optional
from config import settings
from user_table_manager import (
    execute_user_query,
    execute_user_query_one,
    get_user_table_prefix,
)

# Optional web search module
_search_module_ok = False
try:
    from web_search import search_web
    _search_module_ok = True
except Exception:
    pass


def _get_user_identity(username: str) -> dict:
    """Get user identity info. Falls back to users table."""
    from database import SyncSessionLocal
    from sqlalchemy import text
    db = SyncSessionLocal()
    try:
        result = db.execute(
            text("SELECT nickname, userlevel FROM users WHERE username = :username"),
            {"username": username},
        )
        row = result.fetchone()
        if row:
            return {"nickname": row[0] or username, "userlevel": row[1]}
    except Exception:
        pass
    finally:
        db.close()
    return {"nickname": username, "userlevel": 0}


def _build_system_prompt(username: str, identity: dict, chat_type: str = "ai", npc_id: str = None) -> str:
    """Build system prompt = base prompt + user context"""
    base_prompt = _get_system_prompt(chat_type, npc_id)

    if chat_type == "npc":
        return base_prompt

    user_context = (
        f"【Current User】\n"
        f"Username={username}, Nickname={identity['nickname']}, "
        f"Level={identity['userlevel']}"
    )

    return f"{base_prompt}\n\n{user_context}"


def _get_chat_history(username: str, chat_type: str = "ai", npc_id: str = None, limit: int = None) -> list[dict]:
    """Get recent chat history for context"""
    if limit is None:
        params = _get_ai_params()
        limit = params.get("chat_history_limit", 20)
    prefix = get_user_table_prefix(username)
    if chat_type == "npc" and npc_id:
        rows = execute_user_query(
            username,
            f"SELECT role, content FROM `{prefix}_chat_history` "
            f"WHERE chat_type = %s AND npc_id = %s ORDER BY id DESC LIMIT %s",
            (chat_type, npc_id, limit),
            fetch=True,
        )
    else:
        rows = execute_user_query(
            username,
            f"SELECT role, content FROM `{prefix}_chat_history` "
            f"WHERE chat_type = %s ORDER BY id DESC LIMIT %s",
            (chat_type, limit),
            fetch=True,
        )
    rows.reverse()
    return [{"role": r["role"], "content": r["content"]} for r in rows]


def _get_system_prompt(chat_type: str = "ai", npc_id: str = None) -> str:
    """Get system prompt (AI assistant or NPC character)"""
    from database import SyncSessionLocal
    from sqlalchemy import text

    if chat_type == "npc" and npc_id:
        db = SyncSessionLocal()
        try:
            result = db.execute(
                text("SELECT config_value FROM system_config WHERE config_key = 'npc_list'")
            )
            row = result.fetchone()
            if row and row[0]:
                npc_data = json.loads(row[0])
                for npc in npc_data.get("npcs", []):
                    if npc["id"] == npc_id:
                        return npc["prompt"]
        finally:
            db.close()
        return "You are a game NPC character. Reply in character."

    db = SyncSessionLocal()
    try:
        result = db.execute(
            text("SELECT config_value FROM system_config WHERE config_key = 'ai_role_prompt'")
        )
        row = result.fetchone()
        if row and row[0]:
            config = json.loads(row[0])
            sp = config.get("system_prompt", "")
            if sp:
                return sp
    finally:
        db.close()

    return "You are a helpful AI assistant. Reply in the user's language. Be concise and friendly."


def _get_ai_params() -> dict:
    """Get AI parameters (temperature, max_tokens, etc.)"""
    from database import SyncSessionLocal
    from sqlalchemy import text

    db = SyncSessionLocal()
    try:
        result = db.execute(
            text("SELECT config_value FROM system_config WHERE config_key = 'ai_role_prompt'")
        )
        row = result.fetchone()
        if row and row[0]:
            config = json.loads(row[0])
            return {
                "temperature": config.get("temperature", 0.7),
                "max_tokens": config.get("max_tokens", 2048),
                "chat_history_limit": config.get("chat_history_limit", 20),
            }
    finally:
        db.close()
    return {"temperature": 0.7, "max_tokens": 2048, "chat_history_limit": 20}


def _call_ai_api(messages: list[dict], system_prompt: str, params: dict) -> tuple[str, int]:
    """Call OpenAI-compatible API"""
    from openai import OpenAI

    client = OpenAI(api_key=settings.AI_API_KEY, base_url=settings.AI_API_BASE)
    full_messages = [{"role": "system", "content": system_prompt}] + messages

    response = client.chat.completions.create(
        model=settings.AI_MODEL,
        messages=full_messages,
        temperature=params.get("temperature", 0.7),
        max_tokens=params.get("max_tokens", 2048),
    )

    content = response.choices[0].message.content
    tokens = response.usage.total_tokens if response.usage else 0
    return content, tokens


def _format_message_for_api(role: str, content: str) -> dict:
    """Format message for API (supports image URLs for multimodal models)"""
    img_match = re.match(r'^\[image\]\s*(https?://\S+)$', content)
    if img_match:
        return {
            "role": role,
            "content": [
                {"type": "text", "text": "User sent an image:"},
                {"type": "image_url", "image_url": {"url": img_match.group(1)}},
            ],
        }
    return {"role": role, "content": content}


def send_chat_message(
    username: str,
    user_message: str,
    chat_type: str = "ai",
    npc_id: str = None,
) -> dict:
    """
    Process user chat message:
    1. Save user message to DB
    2. Get chat history as context
    3. Call AI API for response
    4. Save AI response to DB
    """
    prefix = get_user_table_prefix(username)
    params = _get_ai_params()

    # 1. Save user message
    execute_user_query(
        username,
        f"INSERT INTO `{prefix}_chat_history` (chat_type, npc_id, role, content, tokens_used) "
        f"VALUES (%s, %s, 'user', %s, 0)",
        (chat_type, npc_id, user_message),
    )

    # 2. Get history
    history = _get_chat_history(username, chat_type, npc_id)
    history = [_format_message_for_api(m["role"], m["content"]) for m in history]

    # 2.5 Optional web search
    search_context = ""
    if settings.AI_ENABLE_WEB_SEARCH and chat_type == "ai" and _search_module_ok:
        if len(user_message.strip()) >= 4:
            try:
                search_results = search_web(user_message, max_results=5)
                if search_results:
                    search_context = (
                        f"【Web Search Results】\n"
                        f"Use the following search results to answer the user's question:\n\n"
                        f"{search_results}"
                    )
            except Exception:
                pass

    # 3. Build system prompt
    identity = _get_user_identity(username)
    system_prompt = _build_system_prompt(username, identity, chat_type, npc_id)

    # 3.5 Inject search results into last user message
    if search_context and history:
        last = history[-1]
        if isinstance(last.get("content"), str):
            last["content"] = f"{search_context}\n\n【User Question】{last['content']}"

    # 4. Call AI API
    try:
        ai_content, tokens_used = _call_ai_api(history, system_prompt, params)
    except Exception as e:
        print(f"[AI] API call failed: {e}")
        ai_content = "AI service is temporarily unavailable. Please try again later."
        tokens_used = 0

    # 5. Save AI response
    execute_user_query(
        username,
        f"INSERT INTO `{prefix}_chat_history` (chat_type, npc_id, role, content, tokens_used) "
        f"VALUES (%s, %s, 'assistant', %s, %s)",
        (chat_type, npc_id, ai_content, tokens_used),
    )

    return {
        "role": "assistant",
        "content": ai_content,
        "tokens_used": tokens_used,
        "chat_type": chat_type,
        "npc_id": npc_id,
    }


def get_chat_history_paginated(
    username: str,
    chat_type: str = "ai",
    npc_id: str = None,
    page: int = 1,
    page_size: int = 50,
) -> dict:
    """Get paginated chat history"""
    prefix = get_user_table_prefix(username)
    offset = (page - 1) * page_size

    if chat_type == "npc" and npc_id:
        where_clause = "WHERE chat_type = %s AND npc_id = %s"
        params = (chat_type, npc_id, page_size, offset)
    else:
        where_clause = "WHERE chat_type = %s"
        params = (chat_type, page_size, offset)

    count_row = execute_user_query_one(
        username,
        f"SELECT COUNT(*) as total FROM `{prefix}_chat_history` {where_clause}",
        params[:2] if chat_type == "npc" else params[:1],
    )
    total = count_row["total"] if count_row else 0

    rows = execute_user_query(
        username,
        f"SELECT * FROM `{prefix}_chat_history` {where_clause} "
        f"ORDER BY id DESC LIMIT %s OFFSET %s",
        params,
        fetch=True,
    )
    rows.reverse()

    return {"messages": rows, "total": total}
