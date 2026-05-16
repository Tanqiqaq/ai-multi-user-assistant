"""
AI Multi-User Assistant - Backend Entry Point
FastAPI + WebSocket + APScheduler
"""
import os
import json
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from config import settings
from database import init_database

# Import route modules
from routes.auth import router as auth_router
from routes.chat import router as chat_router
from routes.tasks import router as tasks_router
from routes.notifications import router as notifications_router
from routes.wechat import router as wechat_router

# Import feature modules
from task_scheduler import init_scheduler, shutdown_scheduler, set_ws_broadcast as set_scheduler_ws


# ========== WebSocket Connection Manager ==========

class ConnectionManager:
    """Manages all user WebSocket connections"""

    def __init__(self):
        self.active_connections: dict[str, list[WebSocket]] = {}

    async def connect(self, username: str, websocket: WebSocket):
        await websocket.accept()
        if username not in self.active_connections:
            self.active_connections[username] = []
        self.active_connections[username].append(websocket)
        print(f"[WS] User {username} connected, total: {len(self.active_connections[username])}")

    def disconnect(self, username: str, websocket: WebSocket):
        if username in self.active_connections:
            if websocket in self.active_connections[username]:
                self.active_connections[username].remove(websocket)
            if not self.active_connections[username]:
                del self.active_connections[username]
        print(f"[WS] User {username} disconnected")

    async def send_to_user(self, username: str, message: dict):
        if username in self.active_connections:
            dead = []
            for ws in self.active_connections[username]:
                try:
                    await ws.send_json(message)
                except Exception:
                    dead.append(ws)
            for ws in dead:
                self.disconnect(username, ws)

    async def broadcast(self, message: dict):
        for username in list(self.active_connections.keys()):
            await self.send_to_user(username, message)

    def get_online_users(self) -> list[str]:
        return list(self.active_connections.keys())


manager = ConnectionManager()
_main_event_loop = None


def set_main_event_loop(loop):
    global _main_event_loop
    _main_event_loop = loop


def ws_broadcast(username: str, message: dict):
    """Thread-safe WebSocket broadcast wrapper for APScheduler threads"""
    if _main_event_loop is None:
        return
    try:
        asyncio.run_coroutine_threadsafe(
            manager.send_to_user(username, message), _main_event_loop
        )
    except Exception:
        pass


# ========== Application Lifecycle ==========

@asynccontextmanager
async def lifespan(app: FastAPI):
    print("[App] Starting AI Multi-User Assistant...")
    init_database()
    init_scheduler()

    set_main_event_loop(asyncio.get_event_loop())
    set_scheduler_ws(ws_broadcast)

    # Start WeChat long polling for bound users
    from wechat_integration import start_all_user_long_polls, set_main_loop
    set_main_loop(asyncio.get_event_loop())
    start_all_user_long_polls()

    print(f"[App] Ready http://{settings.BACKEND_HOST}:{settings.BACKEND_PORT}")
    yield

    shutdown_scheduler()
    print("[App] Shut down")


# ========== Create FastAPI App ==========

def _json_serializer(obj):
    from datetime import datetime, date
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    raise TypeError(f"Type {type(obj)} not serializable")


class UTF8JSONResponse(JSONResponse):
    def render(self, content) -> bytes:
        return json.dumps(
            content,
            ensure_ascii=False,
            allow_nan=False,
            indent=None,
            separators=(",", ":"),
            default=_json_serializer,
        ).encode("utf-8")


app = FastAPI(
    title="AI Multi-User Assistant",
    description="Multi-user AI assistant with task scheduling, real-time notifications, and WeChat integration",
    version="1.0.0",
    lifespan=lifespan,
    default_response_class=UTF8JSONResponse,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list + ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routes
app.include_router(auth_router)
app.include_router(chat_router)
app.include_router(tasks_router)
app.include_router(notifications_router)
app.include_router(wechat_router)


# ========== WebSocket Endpoint ==========

@app.websocket("/ws/{username}")
async def websocket_endpoint(websocket: WebSocket, username: str):
    """WebSocket endpoint for real-time updates"""
    await manager.connect(username, websocket)
    try:
        while True:
            data = await websocket.receive_text()
            try:
                message = json.loads(data)
                msg_type = message.get("type", "")
                if msg_type == "ping":
                    await websocket.send_json({"type": "pong"})
            except json.JSONDecodeError:
                pass
    except WebSocketDisconnect:
        manager.disconnect(username, websocket)
    except Exception as e:
        print(f"[WS] Connection error for {username}: {e}")
        manager.disconnect(username, websocket)


# ========== Basic Endpoints ==========

@app.get("/")
async def root():
    return {
        "service": "AI Multi-User Assistant",
        "version": "1.0.0",
        "status": "running",
        "online_users": len(manager.get_online_users()),
    }


@app.get("/api/health")
async def health_check():
    return {
        "status": "healthy",
        "database": "connected",
        "scheduler": "running",
        "online_users": manager.get_online_users(),
    }


# ========== Entry Point ==========

if __name__ == "__main__":
    import uvicorn
    import sys

    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
            sys.stderr.reconfigure(encoding="utf-8")
        except Exception:
            pass

    uvicorn.run(
        "main:app",
        host=settings.BACKEND_HOST,
        port=settings.BACKEND_PORT,
        reload=settings.DEV_RELOAD,
        log_level="info",
    )
