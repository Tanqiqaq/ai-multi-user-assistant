"""
WeChat Integration - Based on Tencent iLink Bot API

Each user gets an independent bot_token after scanning QR code.
API endpoints (base: https://ilinkai.weixin.qq.com):
  POST /ilink/bot/get_bot_qrcode?bot_type=3   - Get QR code
  GET  /ilink/bot/get_qrcode_status?qrcode=xxx - Poll scan status (35s long poll)
  POST /ilink/bot/sendmessage                  - Send message
  POST /ilink/bot/getupdates                    - Long poll for incoming messages (35s)
"""
import os
import sys
import json
import base64
import random
import threading
import time
import httpx
import traceback

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
for _stream_name in ("stdout", "stderr"):
    _stream = getattr(sys, _stream_name)
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8")
        except Exception:
            pass

from config import settings
from database import SyncSessionLocal
from sqlalchemy import text


def _safe_str(e: Exception) -> str:
    try:
        return str(e)
    except Exception:
        return repr(e)


# Constants (aligned with official openclaw-weixin)
ILINK_BASE_URL = "https://ilinkai.weixin.qq.com"
ILINK_APP_ID = "bot"
ILINK_APP_CLIENT_VERSION = str(((2 << 16) | (4 << 8) | 3))
ILINK_CHANNEL_VERSION = "1.0.2"

_pending_bindings: dict[str, str] = {}
_poll_states: dict[str, bool] = {}
_poll_threads: dict[str, threading.Thread] = {}
_last_conversation: dict[str, dict] = {}
_main_loop = None


def set_main_loop(loop):
    global _main_loop
    _main_loop = loop


# ========== HTTP Helpers ==========

def _random_wechat_uin() -> str:
    uint32 = random.randint(0, 0xFFFFFFFF)
    return base64.b64encode(str(uint32).encode()).decode()


def _random_client_id() -> str:
    import secrets
    return "openclaw-weixin-" + secrets.token_hex(8)


def _build_common_headers() -> dict:
    return {
        "iLink-App-Id": ILINK_APP_ID,
        "iLink-App-ClientVersion": ILINK_APP_CLIENT_VERSION,
    }


def _build_auth_headers(bot_token: str) -> dict:
    return {
        "Content-Type": "application/json",
        "AuthorizationType": "ilink_bot_token",
        "Authorization": f"Bearer {bot_token}",
        "X-WECHAT-UIN": _random_wechat_uin(),
        **_build_common_headers(),
    }


# ========== Database Helpers ==========

def _get_all_bot_tokens() -> list[str]:
    db = SyncSessionLocal()
    try:
        result = db.execute(
            text("SELECT wechat_bot_token FROM users "
                 "WHERE wechat_bound = 1 AND wechat_bot_token IS NOT NULL AND wechat_bot_token != ''")
        )
        return [row[0] for row in result.fetchall() if row[0]]
    finally:
        db.close()


def _get_user_bot_token(username: str) -> str:
    db = SyncSessionLocal()
    try:
        result = db.execute(
            text("SELECT wechat_bot_token FROM users WHERE username = :username"),
            {"username": username},
        )
        row = result.fetchone()
        return (row[0] or "") if row else ""
    finally:
        db.close()


def _get_user_openid(username: str) -> str:
    db = SyncSessionLocal()
    try:
        result = db.execute(
            text("SELECT wechat_openid FROM users WHERE username = :username"),
            {"username": username},
        )
        row = result.fetchone()
        return (row[0] or "") if row else ""
    finally:
        db.close()


def _ensure_db_columns():
    db = SyncSessionLocal()
    try:
        for col_name, col_def in [
            ("wechat_bot_token", "TEXT DEFAULT NULL"),
            ("wechat_bot_id", "VARCHAR(128) DEFAULT NULL"),
            ("wechat_pending_qrcode", "VARCHAR(64) DEFAULT NULL"),
        ]:
            try:
                db.execute(text(f"ALTER TABLE users ADD COLUMN {col_name} {col_def}"))
                db.commit()
            except Exception:
                db.rollback()
    finally:
        db.close()


def _clear_user_binding(username: str):
    db = SyncSessionLocal()
    try:
        db.execute(
            text("UPDATE users SET wechat_bound = 0, wechat_bot_token = NULL, "
                 "wechat_bot_id = NULL, wechat_openid = NULL, wechat_pending_qrcode = NULL "
                 "WHERE username = :username"),
            {"username": username},
        )
        db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()


# ========== QR Code Binding ==========

def generate_bind_qrcode(username: str) -> dict:
    """Generate WeChat binding QR code for user"""
    _ensure_db_columns()

    status = check_bind_status(username)
    if status["bound"]:
        return {"success": True, "already_bound": True, "message": "Already bound"}

    local_token_list = _get_all_bot_tokens()

    try:
        with httpx.Client(timeout=15) as client:
            resp = client.post(
                f"{ILINK_BASE_URL}/ilink/bot/get_bot_qrcode",
                params={"bot_type": "3"},
                headers={"Content-Type": "application/json", **_build_common_headers()},
                json={"local_token_list": local_token_list},
            )

            if resp.status_code != 200:
                return {"success": False, "error": f"HTTP {resp.status_code}"}

            data = resp.json()
            qrcode_id = data.get("qrcode", "")
            qrcode_url = data.get("qrcode_img_content", "")

            if not qrcode_url:
                return {"success": False, "error": "No QR code returned"}

            _pending_bindings[qrcode_id] = username

            db = SyncSessionLocal()
            try:
                db.execute(
                    text("UPDATE users SET wechat_pending_qrcode = :qrcode WHERE username = :username"),
                    {"qrcode": qrcode_id, "username": username},
                )
                db.commit()
            finally:
                db.close()

            return {"success": True, "qrcode_url": qrcode_url, "qrcode_id": qrcode_id}

    except Exception as e:
        return {"success": False, "error": _safe_str(e)}


def check_bind_status(username: str) -> dict:
    """Check user's WeChat binding status"""
    _ensure_db_columns()

    db = SyncSessionLocal()
    try:
        result = db.execute(
            text("SELECT wechat_bound, wechat_openid, wechat_pending_qrcode, wechat_bot_token "
                 "FROM users WHERE username = :username"),
            {"username": username},
        )
        row = result.fetchone()
        if not row:
            return {"bound": False, "openid": None}

        already_bound = bool(row[0])
        openid = row[1] if row[1] else None
        pending_qrcode = row[2] or ""
        bot_token = row[3] or ""

        if already_bound and bot_token:
            return {"bound": True, "openid": openid}
        if already_bound and not bot_token:
            db.execute(text("UPDATE users SET wechat_bound = 0 WHERE username = :username"), {"username": username})
            db.commit()

        if pending_qrcode:
            result = _poll_qrcode_status(pending_qrcode, username)
            if result.get("confirmed"):
                return {"bound": True, "openid": result.get("openid")}
            if result.get("expired"):
                return {"bound": False, "openid": None, "qrcode_expired": True}

        return {"bound": False, "openid": None}
    finally:
        db.close()


def _poll_qrcode_status(qrcode_id: str, username: str) -> dict:
    try:
        with httpx.Client(timeout=40) as client:
            resp = client.get(
                f"{ILINK_BASE_URL}/ilink/bot/get_qrcode_status",
                params={"qrcode": qrcode_id},
                headers=_build_common_headers(),
                timeout=35.0,
            )

            if resp.status_code != 200:
                return {}

            data = resp.json()
            status = data.get("status", "")

            if status == "confirmed":
                bot_token = data.get("bot_token", "")
                ilink_user_id = data.get("ilink_user_id", "")
                ilink_bot_id = data.get("ilink_bot_id", "")

                if not bot_token:
                    return {}

                db = SyncSessionLocal()
                try:
                    db.execute(
                        text("UPDATE users SET wechat_bound = 1, wechat_openid = :openid, "
                             "wechat_bot_token = :bot_token, wechat_bot_id = :bot_id, "
                             "wechat_pending_qrcode = NULL WHERE username = :username"),
                        {"openid": ilink_user_id, "bot_token": bot_token,
                         "bot_id": ilink_bot_id, "username": username},
                    )
                    db.commit()
                finally:
                    db.close()

                _pending_bindings.pop(qrcode_id, None)
                _ensure_user_long_poll(username, bot_token)

                # Send welcome message
                send_wechat_message(username, f"Binding successful! You can now chat with AI via this Bot.")

                return {"confirmed": True, "openid": ilink_user_id}

            if status == "expired":
                db = SyncSessionLocal()
                try:
                    db.execute(
                        text("UPDATE users SET wechat_pending_qrcode = NULL WHERE username = :username"),
                        {"username": username},
                    )
                    db.commit()
                finally:
                    db.close()
                _pending_bindings.pop(qrcode_id, None)
                return {"expired": True}

            return {}
    except Exception:
        return {}


# ========== Message Sending ==========

def send_wechat_message(
    username: str,
    message: str,
    context_token: str = None,
    to_user_id: str = None,
) -> bool:
    """Send message to a WeChat-bound user"""
    token = _get_user_bot_token(username)
    if not token:
        return False

    if not context_token:
        last_ctx = _last_conversation.get(username)
        if last_ctx:
            context_token = last_ctx.get("context_token")
            to_user_id = to_user_id or last_ctx.get("from_user_id")

    if not to_user_id:
        to_user_id = _get_user_openid(username)
    if not to_user_id:
        return False

    try:
        with httpx.Client(timeout=15) as client:
            msg_body = {
                "from_user_id": "",
                "to_user_id": to_user_id,
                "client_id": _random_client_id(),
                "message_type": 2,
                "message_state": 2,
                "item_list": [{"type": 1, "text_item": {"text": message}}],
            }
            if context_token:
                msg_body["context_token"] = context_token

            resp = client.post(
                f"{ILINK_BASE_URL}/ilink/bot/sendmessage",
                json={"msg": msg_body, "base_info": {"channel_version": ILINK_CHANNEL_VERSION}},
                headers=_build_auth_headers(token),
            )

            if resp.status_code == 200:
                data = resp.json()
                if data.get("errcode", 0) != 0:
                    return False
                return True
            return False
    except Exception:
        return False


# ========== Message Receiving (Long Polling) ==========

def _ensure_user_long_poll(username: str, bot_token: str):
    if _poll_states.get(username):
        _poll_states[username] = False
        old_thread = _poll_threads.pop(username, None)
        if old_thread and old_thread.is_alive():
            old_thread.join(timeout=2)

    _poll_states[username] = True
    thread = threading.Thread(target=_user_long_poll_loop, args=(username, bot_token), daemon=True)
    thread.start()
    _poll_threads[username] = thread


def _user_long_poll_loop(username: str, bot_token: str):
    update_buf = ""
    poll_count = 0
    consecutive_errors = 0
    try:
        while _poll_states.get(username, False):
            try:
                poll_count += 1
                with httpx.Client(timeout=40) as client:
                    resp = client.post(
                        f"{ILINK_BASE_URL}/ilink/bot/getupdates",
                        json={"get_updates_buf": update_buf, "base_info": {"channel_version": ILINK_CHANNEL_VERSION}},
                        headers=_build_auth_headers(bot_token),
                        timeout=35.0,
                    )

                    if resp.status_code == 200:
                        data = resp.json()
                        errcode = data.get("errcode", 0)

                        if errcode != 0:
                            if errcode == -14:
                                consecutive_errors += 1
                                if consecutive_errors >= 30:
                                    _clear_user_binding(username)
                                    break
                                time.sleep(3)
                                continue
                            else:
                                consecutive_errors = 0
                            time.sleep(3)
                            continue
                        else:
                            consecutive_errors = 0

                        new_buf = data.get("get_updates_buf")
                        if new_buf is not None:
                            update_buf = new_buf

                        msgs = data.get("msgs") or []
                        if msgs:
                            for msg in msgs:
                                _process_incoming_message(username, msg, bot_token)

                    elif resp.status_code == 401:
                        _clear_user_binding(username)
                        break
                    else:
                        time.sleep(5)
            except httpx.TimeoutException:
                continue
            except Exception:
                time.sleep(5)
    finally:
        if _poll_threads.get(username) is threading.current_thread():
            _poll_states[username] = False
            _poll_threads.pop(username, None)


def start_all_user_long_polls():
    """Restore long polling for all bound users on startup"""
    _ensure_db_columns()
    db = SyncSessionLocal()
    try:
        result = db.execute(
            text("SELECT username, wechat_bot_token FROM users "
                 "WHERE wechat_bound = 1 AND wechat_bot_token IS NOT NULL AND wechat_bot_token != ''")
        )
        for row in result.fetchall():
            _ensure_user_long_poll(row[0], row[1])
    except Exception:
        pass
    finally:
        db.close()


def _transcribe_voice(voice_url: str) -> str:
    """Transcribe voice to text using STT API"""
    import tempfile

    stt_base = settings.STT_API_BASE or settings.AI_API_BASE
    stt_key = settings.STT_API_KEY or settings.AI_API_KEY
    stt_model = settings.STT_MODEL

    if not stt_key:
        return ""

    stt_base = stt_base.rstrip("/")
    stt_url = f"{stt_base}/audio/transcriptions" if stt_base.endswith("/v1") else f"{stt_base}/v1/audio/transcriptions"

    tmp_path = None
    try:
        with httpx.Client(timeout=30) as client:
            resp = client.get(voice_url)
            if resp.status_code != 200:
                return ""

            ct = resp.headers.get("content-type", "")
            ext = ".ogg"
            if "mp3" in ct:
                ext = ".mp3"
            elif "wav" in ct:
                ext = ".wav"

            with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
                tmp.write(resp.content)
                tmp_path = tmp.name

        with open(tmp_path, "rb") as audio_file:
            with httpx.Client(timeout=60) as client:
                resp = client.post(
                    stt_url,
                    headers={"Authorization": f"Bearer {stt_key}"},
                    files={"file": (f"voice{ext}", audio_file, ct or "audio/ogg")},
                    data={"model": stt_model, "language": "zh"},
                )
                if resp.status_code == 200:
                    return resp.json().get("text", "").strip()
                return ""
    except Exception:
        return ""
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except Exception:
                pass


def _process_incoming_message(username: str, msg: dict, bot_token: str):
    """Process incoming WeChat message - uses same AI chat flow as web"""
    try:
        msg_type = msg.get("message_type", 1)
        if msg_type != 1:
            return

        item_list = msg.get("item_list", [])
        text_content = ""
        image_url = ""
        voice_url = ""
        voice_duration = 0
        msg_type_label = "text"

        for item in item_list:
            item_type = item.get("type", 0)
            if item_type == 1:
                text_content = item.get("text_item", {}).get("text", "")
            elif item_type == 2:
                image_url = item.get("image_item", {}).get("url", "")
                if image_url:
                    msg_type_label = "image"
            elif item_type == 3:
                voice_url = item.get("voice_item", {}).get("url", "")
                voice_duration = item.get("voice_item", {}).get("duration", 0)
                if voice_url:
                    msg_type_label = "voice"

        if msg_type_label == "image":
            if not image_url:
                return
            ai_user_content = f"[image] {image_url}"
            display_content = "[image]"
        elif msg_type_label == "voice":
            if not voice_url:
                return
            stt_text = _transcribe_voice(voice_url)
            if stt_text:
                ai_user_content = stt_text
                display_content = f"[voice] {stt_text}"
            else:
                ai_user_content = f"[voice message {voice_duration}s]"
                display_content = f"[voice {voice_duration}s]"
        else:
            if not text_content:
                return
            ai_user_content = text_content
            display_content = text_content

        context_token = msg.get("context_token", "")
        from_user_id = msg.get("from_user_id", "")

        if context_token and from_user_id:
            _last_conversation[username] = {
                "context_token": context_token,
                "from_user_id": from_user_id,
            }

        # Call AI
        from ai_module import send_chat_message
        result = send_chat_message(username, ai_user_content, chat_type="ai")
        ai_content = result.get("content", "")

        if ai_content:
            send_wechat_message(username, ai_content, context_token=context_token, to_user_id=from_user_id)

        # Detect reminder requests
        try:
            from routes.chat import _detect_and_create_task
            detect_text = ai_user_content if msg_type_label == "voice" else text_content
            _detect_and_create_task(username, detect_text)
        except Exception:
            pass

        # Push to WebSocket
        if _main_loop and _main_loop.is_running():
            try:
                from main import manager
                import asyncio
                asyncio.run_coroutine_threadsafe(
                    manager.send_to_user(username, {
                        "type": "chat",
                        "data": {"role": "user", "content": display_content, "source": "wechat"},
                    }),
                    _main_loop,
                )
                asyncio.run_coroutine_threadsafe(
                    manager.send_to_user(username, {
                        "type": "chat",
                        "data": {"role": "assistant", "content": ai_content},
                    }),
                    _main_loop,
                )
            except Exception:
                pass

    except Exception:
        traceback.print_exc()


# ========== Health & Webhook ==========

def check_bot_health() -> dict:
    db = SyncSessionLocal()
    try:
        result = db.execute(text("SELECT COUNT(*) FROM users WHERE wechat_bound = 1"))
        count = result.fetchone()[0]
        if count > 0:
            return {"online": True, "detail": f"Bound users: {count}", "total_bots": count}
        return {"online": False, "detail": "No users bound"}
    finally:
        db.close()


def handle_wechat_webhook(data: dict) -> dict:
    event = data.get("event", "")
    if event == "new_friend":
        return {"success": True, "message": "Recorded"}
    return {"success": False, "message": f"Unknown event: {event}"}
