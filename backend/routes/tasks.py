"""Task scheduling routes"""
import asyncio
from fastapi import APIRouter, HTTPException, Query
from models import TaskCreate, TaskUpdate
from task_scheduler import create_task, get_tasks, update_task, delete_task

router = APIRouter(prefix="/api/tasks", tags=["Tasks"])


@router.post("/{username}")
async def create_new_task(username: str, data: TaskCreate):
    """Create a new scheduled task"""
    task_data = {
        "title": data.title,
        "description": data.description,
        "task_type": data.task_type.value,
        "cron_expr": data.cron_expr,
        "trigger_time": str(data.trigger_time) if data.trigger_time else None,
        "notify_web": data.notify_web,
        "notify_wechat": data.notify_wechat,
    }
    task = await asyncio.to_thread(create_task, username, task_data)
    if not task:
        raise HTTPException(status_code=500, detail="Failed to create task")
    return task


@router.get("/{username}")
async def get_user_tasks(
    username: str,
    status: str = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    """Get user's task list"""
    result = await asyncio.to_thread(get_tasks, username, status=status, page=page, page_size=page_size)
    return result


@router.put("/{username}/{task_id}")
async def update_user_task(username: str, task_id: int, data: TaskUpdate):
    """Update a task"""
    updates = {}
    if data.title is not None:
        updates["title"] = data.title
    if data.description is not None:
        updates["description"] = data.description
    if data.status is not None:
        updates["status"] = data.status.value
    if data.notify_web is not None:
        updates["notify_web"] = int(data.notify_web)
    if data.notify_wechat is not None:
        updates["notify_wechat"] = int(data.notify_wechat)

    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    task = await asyncio.to_thread(update_task, username, task_id, updates)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


@router.delete("/{username}/{task_id}")
async def delete_user_task(username: str, task_id: int):
    """Delete a task"""
    await asyncio.to_thread(delete_task, username, task_id)
    return {"success": True, "message": "Task deleted"}
