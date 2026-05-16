"""User authentication and registration routes"""
from fastapi import APIRouter, HTTPException
from sqlalchemy import text
from database import AsyncSessionLocal
from models import UserCreate, UserLogin
from user_table_manager import create_user_tables, check_user_tables_exist

router = APIRouter(prefix="/api/auth", tags=["Auth"])


@router.post("/ensure")
async def ensure_user(data: UserLogin):
    """Ensure user exists and tables are created (called on page load)"""
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            text("SELECT id, username, nickname, userlevel, wechat_bound, avatar_url, created_at "
                 "FROM users WHERE username = :username"),
            {"username": data.username},
        )
        row = result.fetchone()

    if row:
        user_info = {
            "id": row[0], "username": row[1], "nickname": row[2],
            "userlevel": row[3], "wechat_bound": bool(row[4]),
            "avatar_url": row[5], "created_at": str(row[6]),
        }
    else:
        async with AsyncSessionLocal() as db:
            await db.execute(
                text("INSERT INTO users (username, nickname, userlevel) VALUES (:username, :nickname, 0)"),
                {"username": data.username, "nickname": data.username},
            )
            await db.commit()
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                text("SELECT id, username, nickname, userlevel, wechat_bound, avatar_url, created_at "
                     "FROM users WHERE username = :username"),
                {"username": data.username},
            )
            row = result.fetchone()
        user_info = {
            "id": row[0], "username": row[1], "nickname": row[2],
            "userlevel": row[3], "wechat_bound": bool(row[4]),
            "avatar_url": row[5], "created_at": str(row[6]),
        }

    if not check_user_tables_exist(data.username):
        create_user_tables(data.username)

    return {"success": True, "user": user_info}


@router.post("/register")
async def register_user(data: UserCreate):
    """Register new user (or return existing)"""
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            text("SELECT id, username, nickname, userlevel, wechat_bound, avatar_url, created_at "
                 "FROM users WHERE username = :username"),
            {"username": data.username},
        )
        row = result.fetchone()

        if row:
            return {
                "id": row[0], "username": row[1], "nickname": row[2],
                "userlevel": row[3], "wechat_bound": bool(row[4]),
                "avatar_url": row[5], "created_at": str(row[6]),
                "is_new": False,
            }

        await db.execute(
            text("INSERT INTO users (username, nickname, userlevel) VALUES (:username, :nickname, 0)"),
            {"username": data.username, "nickname": data.nickname or data.username},
        )
        await db.commit()

        result = await db.execute(
            text("SELECT id, username, nickname, userlevel, wechat_bound, avatar_url, created_at "
                 "FROM users WHERE username = :username"),
            {"username": data.username},
        )
        row = result.fetchone()

    if not check_user_tables_exist(data.username):
        create_user_tables(data.username)

    return {
        "id": row[0], "username": row[1], "nickname": row[2],
        "userlevel": row[3], "wechat_bound": bool(row[4]),
        "avatar_url": row[5], "created_at": str(row[6]),
        "is_new": True,
    }


@router.post("/login")
async def login_user(data: UserLogin):
    """User login (username-based lookup)"""
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            text("SELECT id, username, nickname, userlevel, wechat_bound, avatar_url, created_at "
                 "FROM users WHERE username = :username"),
            {"username": data.username},
        )
        row = result.fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="User not found. Please register first.")

    if not check_user_tables_exist(data.username):
        create_user_tables(data.username)

    return {
        "id": row[0], "username": row[1], "nickname": row[2],
        "userlevel": row[3], "wechat_bound": bool(row[4]),
        "avatar_url": row[5], "created_at": str(row[6]),
    }


@router.get("/user/{username}")
async def get_user_info(username: str):
    """Get user info"""
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            text("SELECT id, username, nickname, userlevel, wechat_bound, avatar_url, created_at "
                 "FROM users WHERE username = :username"),
            {"username": username},
        )
        row = result.fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="User not found")

    return {
        "id": row[0], "username": row[1], "nickname": row[2],
        "userlevel": row[3], "wechat_bound": bool(row[4]),
        "avatar_url": row[5], "created_at": str(row[6]),
    }
