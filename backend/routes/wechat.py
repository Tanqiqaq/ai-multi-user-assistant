"""WeChat integration routes - binding, QR code, webhook"""
from fastapi import APIRouter, Request
from wechat_integration import (
    generate_bind_qrcode,
    check_bind_status,
    handle_wechat_webhook,
    check_bot_health,
)

router = APIRouter(prefix="/api/wechat", tags=["WeChat"])


@router.get("/{username}/bind-status")
async def get_bind_status(username: str):
    """Check if user has bound WeChat"""
    return check_bind_status(username)


@router.post("/{username}/bind-qrcode")
async def get_bind_qrcode(username: str):
    """Generate WeChat binding QR code for user"""
    return generate_bind_qrcode(username)


@router.post("/webhook")
async def wechat_webhook(request: Request):
    """WeChat Bot webhook callback endpoint"""
    data = await request.json()
    return handle_wechat_webhook(data)


@router.get("/bot/health")
async def bot_health_check():
    """Check WeChat Bot service health"""
    return check_bot_health()
