"""Per-user table manager - auto-creates isolated tables for each user"""
import asyncio
import re
import pymysql
from config import settings


def _get_connection(database: str = None):
    kwargs = {
        "host": settings.DB_HOST,
        "port": settings.DB_PORT,
        "user": settings.DB_USER,
        "password": settings.DB_PASSWORD,
        "charset": "utf8mb4",
    }
    if database:
        kwargs["database"] = database
    return pymysql.connect(**kwargs)


def _sanitize_username(username: str) -> str:
    """Convert username to safe table name suffix"""
    safe = re.sub(r"[^a-zA-Z0-9_]", "_", username.lower())
    return safe.strip("_") or "user"


def get_user_table_prefix(username: str) -> str:
    return f"u_{_sanitize_username(username)}"


def create_user_tables(username: str):
    """Create all per-user tables for a new user"""
    safe_name = _sanitize_username(username)
    table_prefix = f"u_{safe_name}"

    conn = _get_connection(settings.DB_NAME)
    try:
        with conn.cursor() as cursor:
            cursor.execute(f"""
                CREATE TABLE IF NOT EXISTS `{table_prefix}_chat_history` (
                    `id` BIGINT AUTO_INCREMENT PRIMARY KEY,
                    `chat_type` ENUM('ai', 'npc') DEFAULT 'ai',
                    `npc_id` VARCHAR(64) DEFAULT NULL,
                    `role` ENUM('user', 'assistant', 'system') NOT NULL,
                    `content` TEXT NOT NULL,
                    `tokens_used` INT DEFAULT 0,
                    `created_at` DATETIME DEFAULT CURRENT_TIMESTAMP,
                    INDEX `idx_chat_type` (`chat_type`),
                    INDEX `idx_created_at` (`created_at`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """)

            cursor.execute(f"""
                CREATE TABLE IF NOT EXISTS `{table_prefix}_tasks` (
                    `id` BIGINT AUTO_INCREMENT PRIMARY KEY,
                    `title` VARCHAR(256) NOT NULL,
                    `description` TEXT,
                    `task_type` ENUM('once', 'daily', 'weekly', 'monthly', 'custom') DEFAULT 'once',
                    `cron_expr` VARCHAR(128) DEFAULT NULL,
                    `trigger_time` DATETIME DEFAULT NULL,
                    `status` ENUM('pending', 'running', 'completed', 'cancelled', 'expired') DEFAULT 'pending',
                    `notify_web` TINYINT(1) DEFAULT 1,
                    `notify_wechat` TINYINT(1) DEFAULT 0,
                    `result` TEXT,
                    `created_at` DATETIME DEFAULT CURRENT_TIMESTAMP,
                    `updated_at` DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                    INDEX `idx_status` (`status`),
                    INDEX `idx_trigger_time` (`trigger_time`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """)

            cursor.execute(f"""
                CREATE TABLE IF NOT EXISTS `{table_prefix}_notifications` (
                    `id` BIGINT AUTO_INCREMENT PRIMARY KEY,
                    `type` ENUM('task', 'message', 'system') NOT NULL,
                    `title` VARCHAR(256) NOT NULL,
                    `content` TEXT,
                    `from_user` VARCHAR(64) DEFAULT NULL,
                    `is_read` TINYINT(1) DEFAULT 0,
                    `created_at` DATETIME DEFAULT CURRENT_TIMESTAMP,
                    INDEX `idx_type` (`type`),
                    INDEX `idx_is_read` (`is_read`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """)

        conn.commit()
        print(f"[TableManager] Created tables for user {username} (prefix: {table_prefix})")
    finally:
        conn.close()


def check_user_tables_exist(username: str) -> bool:
    prefix = get_user_table_prefix(username)
    conn = _get_connection(settings.DB_NAME)
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) FROM information_schema.tables "
                "WHERE table_schema = %s AND table_name = %s",
                (settings.DB_NAME, f"{prefix}_chat_history"),
            )
            return cursor.fetchone()[0] > 0
    finally:
        conn.close()


def get_all_user_table_prefixes() -> list[str]:
    conn = _get_connection(settings.DB_NAME)
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT DISTINCT SUBSTRING_INDEX(table_name, '_chat', 1) "
                "FROM information_schema.tables "
                "WHERE table_schema = %s AND table_name LIKE 'u\\_%%\\_chat\\_history'",
                (settings.DB_NAME,),
            )
            return [row[0] for row in cursor.fetchall()]
    finally:
        conn.close()


def execute_user_query(username: str, sql: str, params: tuple = None, fetch: bool = False, _retried: bool = False):
    """Execute SQL on user's isolated tables (auto-creates tables if missing)"""
    conn = _get_connection(settings.DB_NAME)
    try:
        with conn.cursor(pymysql.cursors.DictCursor) as cursor:
            cursor.execute(sql, params)
            if fetch:
                result = cursor.fetchall()
                return result if result is not None else []
            conn.commit()
            return cursor.rowcount
    except pymysql.err.ProgrammingError as e:
        if e.args[0] == 1146 and not _retried:
            if not check_user_tables_exist(username):
                create_user_tables(username)
            return execute_user_query(username, sql, params, fetch, _retried=True)
        raise
    except Exception as e:
        if fetch:
            return []
        return 0
    finally:
        conn.close()


def execute_user_query_one(username: str, sql: str, params: tuple = None, _retried: bool = False):
    """Execute SQL, return single row"""
    conn = _get_connection(settings.DB_NAME)
    try:
        with conn.cursor(pymysql.cursors.DictCursor) as cursor:
            cursor.execute(sql, params)
            return cursor.fetchone()
    except pymysql.err.ProgrammingError as e:
        if e.args[0] == 1146 and not _retried:
            if not check_user_tables_exist(username):
                create_user_tables(username)
            return execute_user_query_one(username, sql, params, _retried=True)
        raise
    except Exception:
        return None
    finally:
        conn.close()


async def async_execute_user_query(username: str, sql: str, params: tuple = None, fetch: bool = False):
    return await asyncio.to_thread(execute_user_query, username, sql, params, fetch)


async def async_execute_user_query_one(username: str, sql: str, params: tuple = None):
    return await asyncio.to_thread(execute_user_query_one, username, sql, params)


def migrate_user_tables_if_needed():
    """Run any pending table migrations (idempotent)"""
    prefixes = get_all_user_table_prefixes()
    if not prefixes:
        return
    print(f"[TableManager] Found {len(prefixes)} user table prefixes")
