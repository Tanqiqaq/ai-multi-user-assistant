"""Pydantic data models (request/response formats)"""
from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime
from enum import Enum


class ChatType(str, Enum):
    AI = "ai"
    NPC = "npc"


class MessageRole(str, Enum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"


class TaskType(str, Enum):
    ONCE = "once"
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    CUSTOM = "custom"


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class NotificationType(str, Enum):
    TASK = "task"
    MESSAGE = "message"
    SYSTEM = "system"


# ========== User ==========

class UserCreate(BaseModel):
    username: str = Field(..., min_length=2, max_length=64)
    nickname: Optional[str] = ""


class UserResponse(BaseModel):
    id: int
    username: str
    nickname: str
    userlevel: int
    wechat_bound: bool
    avatar_url: str
    created_at: datetime

    class Config:
        from_attributes = True


class UserLogin(BaseModel):
    username: str


# ========== Chat ==========

class ChatRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=4096)
    chat_type: ChatType = ChatType.AI
    npc_id: Optional[str] = None


class ChatMessage(BaseModel):
    id: int
    chat_type: str
    npc_id: Optional[str]
    role: str
    content: str
    tokens_used: int
    created_at: datetime

    class Config:
        from_attributes = True


class ChatHistoryResponse(BaseModel):
    messages: list[ChatMessage]
    total: int


# ========== Tasks ==========

class TaskCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=256)
    description: Optional[str] = ""
    task_type: TaskType = TaskType.ONCE
    cron_expr: Optional[str] = None
    trigger_time: Optional[datetime] = None
    notify_web: bool = True
    notify_wechat: bool = False


class TaskUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    status: Optional[TaskStatus] = None
    notify_web: Optional[bool] = None
    notify_wechat: Optional[bool] = None


class TaskResponse(BaseModel):
    id: int
    title: str
    description: Optional[str]
    task_type: str
    cron_expr: Optional[str]
    trigger_time: Optional[datetime]
    status: str
    notify_web: bool
    notify_wechat: bool
    result: Optional[str]
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class TaskListResponse(BaseModel):
    tasks: list[TaskResponse]
    total: int
    completed_count: int


# ========== Notifications ==========

class NotificationResponse(BaseModel):
    id: int
    type: str
    title: str
    content: Optional[str]
    from_user: Optional[str]
    is_read: bool
    created_at: datetime

    class Config:
        from_attributes = True


class UserMessageSend(BaseModel):
    to_username: str = Field(..., min_length=2, max_length=64)
    content: str = Field(..., min_length=1, max_length=2048)
    schedule_time: Optional[datetime] = None


# ========== WebSocket ==========

class WSMessage(BaseModel):
    type: str
    data: dict
    username: Optional[str] = None
