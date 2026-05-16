"""Task Scheduler Module - APScheduler + threading.Timer"""
import json
import re
import threading
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from config import settings
from user_table_manager import (
    execute_user_query,
    execute_user_query_one,
    get_user_table_prefix,
)

TZ_SHANGHAI = ZoneInfo("Asia/Shanghai")


def _now_shanghai() -> datetime:
    return datetime.now(TZ_SHANGHAI).replace(tzinfo=None)


scheduler = BackgroundScheduler(timezone="Asia/Shanghai")
_ws_broadcast = None


def set_ws_broadcast(broadcast_func):
    global _ws_broadcast
    _ws_broadcast = broadcast_func


def init_scheduler():
    if not scheduler.running:
        scheduler.start()
        print("[Scheduler] Task scheduler started")

    # Restore pending tasks from DB
    _restore_pending_tasks()

    # Heartbeat
    scheduler.add_job(
        _scheduler_heartbeat,
        trigger="interval",
        seconds=60,
        id="_scheduler_heartbeat",
        replace_existing=True,
    )


def _scheduler_heartbeat():
    jobs = scheduler.get_jobs()
    pending = [j for j in jobs if j.id != "_scheduler_heartbeat"]
    if pending:
        print(f"[Scheduler] Heartbeat: {len(pending)} pending jobs")


def shutdown_scheduler():
    if scheduler.running:
        scheduler.shutdown(wait=False)
        print("[Scheduler] Shut down")


def _restore_pending_tasks():
    """Restore all pending tasks from database"""
    from database import SyncSessionLocal
    from sqlalchemy import text

    db = SyncSessionLocal()
    try:
        result = db.execute(text("SELECT username FROM users"))
        usernames = [row[0] for row in result.fetchall()]
    except Exception as e:
        print(f"[Scheduler] Failed to query users: {e}")
        return
    finally:
        db.close()

    count = 0
    for username in usernames:
        prefix = get_user_table_prefix(username)
        try:
            tasks = execute_user_query(
                username,
                f"SELECT * FROM `{prefix}_tasks` WHERE status = 'pending'",
                fetch=True,
            )
            for task in tasks:
                _schedule_task(username, task)
                count += 1
        except Exception:
            pass

    print(f"[Scheduler] Restored {count} pending tasks")


def _execute_task(username: str, task_id: int):
    """Execute a single task (called by scheduler thread)"""
    try:
        prefix = get_user_table_prefix(username)

        # Update status to running
        execute_user_query(
            username,
            f"UPDATE `{prefix}_tasks` SET status = 'running', updated_at = NOW() WHERE id = %s",
            (task_id,),
        )

        task = execute_user_query_one(
            username,
            f"SELECT * FROM `{prefix}_tasks` WHERE id = %s",
            (task_id,),
        )
        if not task:
            return

        result_text = f"Task '{task['title']}' completed at {_now_shanghai().strftime('%Y-%m-%d %H:%M:%S')}"

        # Check for target notification markers in description
        target_user = None
        desc = task.get("description") or ""
        target_match = re.match(r"__target__(\S+)", desc)
        if target_match:
            target_user = target_match.group(1)

        # Update status
        new_status = "completed" if task["task_type"] == "once" else "pending"
        execute_user_query(
            username,
            f"UPDATE `{prefix}_tasks` SET status = %s, result = %s, updated_at = NOW() WHERE id = %s",
            (new_status, result_text, task_id),
        )

        # Create web notification for creator
        if task.get("notify_web"):
            try:
                _create_notification(
                    username, "task",
                    f"Task completed: {task['title']}", result_text,
                )
            except Exception:
                pass

            # Notify target user
            if target_user and target_user != username:
                try:
                    notify_msg = f"{username} reminds you: {result_text}"
                    _create_notification(
                        target_user, "task",
                        f"Reminder from {username}", notify_msg,
                        from_user=username,
                    )
                except Exception:
                    pass

        # WeChat notification
        if task.get("notify_wechat"):
            notify_user = target_user if target_user else username
            _send_wechat_notification(notify_user, result_text)

        # WebSocket push
        if _ws_broadcast:
            try:
                _ws_broadcast(username, {
                    "type": "task_update",
                    "data": {
                        "task_id": task_id,
                        "title": task["title"],
                        "status": new_status,
                        "result": result_text,
                    },
                })
            except Exception:
                pass

            if target_user and target_user != username:
                try:
                    _ws_broadcast(target_user, {
                        "type": "notification",
                        "data": {
                            "title": f"Reminder from {username}",
                            "content": result_text,
                            "from_user": username,
                        },
                    })
                except Exception:
                    pass

    except Exception as e:
        import traceback
        print(f"[Scheduler] Task execution error: {username} task_id={task_id}")
        traceback.print_exc()
        try:
            prefix = get_user_table_prefix(username)
            execute_user_query(
                username,
                f"UPDATE `{prefix}_tasks` SET status = 'cancelled', result = %s, updated_at = NOW() WHERE id = %s",
                (f"Failed: {str(e)}", task_id),
            )
        except Exception:
            pass


def _create_notification(username: str, ntype: str, title: str, content: str, from_user: str = None):
    prefix = get_user_table_prefix(username)
    execute_user_query(
        username,
        f"INSERT INTO `{prefix}_notifications` (type, title, content, from_user) VALUES (%s, %s, %s, %s)",
        (ntype, title, content, from_user),
    )


def _send_wechat_notification(username: str, message: str):
    try:
        from wechat_integration import send_wechat_message
        send_wechat_message(username, message)
    except Exception:
        pass


def _utc_to_shanghai(dt) -> datetime:
    if dt is None:
        return None
    if isinstance(dt, str):
        for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                dt = datetime.strptime(dt, fmt)
                break
            except ValueError:
                continue
        else:
            return None
    return dt + timedelta(hours=8)


_active_timers: dict[str, threading.Timer] = {}


def _schedule_task(username: str, task: dict):
    job_id = f"user_{username}_task_{task['id']}"

    if job_id in _active_timers:
        return
    if scheduler.get_job(job_id):
        return

    task_type = task["task_type"]

    if task_type == "once":
        trigger_time = task.get("trigger_time")
        if trigger_time:
            if isinstance(trigger_time, str):
                parsed = None
                for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
                    try:
                        parsed = datetime.strptime(trigger_time, fmt)
                        break
                    except ValueError:
                        continue
                if parsed is None:
                    return
                trigger_time = parsed

            if hasattr(trigger_time, 'tzinfo') and trigger_time.tzinfo is not None:
                trigger_time = trigger_time.replace(tzinfo=None)

            now_utc = datetime.utcnow()
            delay = (trigger_time - now_utc).total_seconds()

            if delay > 0:
                try:
                    timer = threading.Timer(delay, _execute_task, args=[username, task["id"]])
                    timer.daemon = True
                    timer.start()
                    _active_timers[job_id] = timer
                except Exception:
                    pass
            else:
                prefix = get_user_table_prefix(username)
                execute_user_query(
                    username,
                    f"UPDATE `{prefix}_tasks` SET status = 'expired' WHERE id = %s",
                    (task["id"],),
                )

    elif task_type in ("daily", "weekly", "monthly", "custom"):
        cron_expr = task.get("cron_expr")
        if cron_expr:
            try:
                trigger = CronTrigger.from_crontab(cron_expr)
                scheduler.add_job(
                    _execute_task,
                    trigger=trigger,
                    args=[username, task["id"]],
                    id=job_id,
                    replace_existing=True,
                )
            except Exception:
                pass


def create_task(username: str, task_data: dict) -> dict:
    """Create a new scheduled task. trigger_time accepts UTC+8, stored as UTC."""
    prefix = get_user_table_prefix(username)

    trigger_time = task_data.get("trigger_time")
    if isinstance(trigger_time, datetime):
        trigger_time = trigger_time.strftime("%Y-%m-%d %H:%M:%S")

    if trigger_time and isinstance(trigger_time, str):
        for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
            try:
                dt = datetime.strptime(trigger_time, fmt)
                dt_utc = dt - timedelta(hours=8)
                trigger_time = dt_utc.strftime("%Y-%m-%d %H:%M:%S")
                break
            except ValueError:
                continue

    execute_user_query(
        username,
        f"INSERT INTO `{prefix}_tasks` "
        f"(title, description, task_type, cron_expr, trigger_time, notify_web, notify_wechat) "
        f"VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (
            task_data["title"],
            task_data.get("description", ""),
            task_data.get("task_type", "once"),
            task_data.get("cron_expr"),
            trigger_time,
            task_data.get("notify_web", True),
            task_data.get("notify_wechat", False),
        ),
    )

    task = execute_user_query_one(
        username,
        f"SELECT * FROM `{prefix}_tasks` ORDER BY id DESC LIMIT 1",
    )

    if task:
        _schedule_task(username, task)

    return task


def get_tasks(username: str, status: str = None, page: int = 1, page_size: int = 20) -> dict:
    """Get user's task list (paginated)"""
    prefix = get_user_table_prefix(username)
    offset = (page - 1) * page_size

    if status:
        where = "WHERE status = %s"
        params = (status, page_size, offset)
        count_params = (status,)
    else:
        where = ""
        params = (page_size, offset)
        count_params = ()

    count_row = execute_user_query_one(
        username,
        f"SELECT COUNT(*) as total FROM `{prefix}_tasks` {where}",
        count_params,
    )
    total = count_row["total"] if count_row else 0

    completed_row = execute_user_query_one(
        username,
        f"SELECT COUNT(*) as cnt FROM `{prefix}_tasks` WHERE status = 'completed'",
    )
    completed_count = completed_row["cnt"] if completed_row else 0

    rows = execute_user_query(
        username,
        f"SELECT * FROM `{prefix}_tasks` {where} ORDER BY id DESC LIMIT %s OFFSET %s",
        params,
        fetch=True,
    )

    for row in rows:
        if row.get("trigger_time"):
            row["trigger_time"] = _utc_to_shanghai(row["trigger_time"])
        if row.get("created_at"):
            row["created_at"] = row["created_at"] + timedelta(hours=8)
        if row.get("updated_at"):
            row["updated_at"] = row["updated_at"] + timedelta(hours=8)

    return {"tasks": rows, "total": total, "completed_count": completed_count}


def update_task(username: str, task_id: int, updates: dict) -> dict:
    prefix = get_user_table_prefix(username)

    set_clauses = []
    params = []
    for key, value in updates.items():
        if key in ("title", "description", "status", "notify_web", "notify_wechat"):
            set_clauses.append(f"`{key}` = %s")
            params.append(value)

    if not set_clauses:
        return {"error": "No fields to update"}

    params.append(task_id)
    execute_user_query(
        username,
        f"UPDATE `{prefix}_tasks` SET {', '.join(set_clauses)}, updated_at = NOW() WHERE id = %s",
        tuple(params),
    )

    if updates.get("status") == "cancelled":
        job_id = f"user_{username}_task_{task_id}"
        if scheduler.get_job(job_id):
            scheduler.remove_job(job_id)
        timer = _active_timers.pop(job_id, None)
        if timer:
            timer.cancel()

    task = execute_user_query_one(
        username,
        f"SELECT * FROM `{prefix}_tasks` WHERE id = %s",
        (task_id,),
    )
    if task:
        if task.get("trigger_time"):
            task["trigger_time"] = _utc_to_shanghai(task["trigger_time"])
        if task.get("created_at"):
            task["created_at"] = task["created_at"] + timedelta(hours=8)
        if task.get("updated_at"):
            task["updated_at"] = task["updated_at"] + timedelta(hours=8)
    return task


def delete_task(username: str, task_id: int) -> bool:
    prefix = get_user_table_prefix(username)

    job_id = f"user_{username}_task_{task_id}"
    if scheduler.get_job(job_id):
        scheduler.remove_job(job_id)
    timer = _active_timers.pop(job_id, None)
    if timer:
        timer.cancel()

    execute_user_query(
        username,
        f"DELETE FROM `{prefix}_tasks` WHERE id = %s",
        (task_id,),
    )
    return True
