-- ============================================================
-- AI Multi-User Assistant - Database Schema
-- MySQL 8.0+
-- ============================================================

CREATE DATABASE IF NOT EXISTS `ai_assistant` DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE `ai_assistant`;

-- ============================================================
-- 1. Users (global shared table)
-- ============================================================
CREATE TABLE IF NOT EXISTS `users` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `username` VARCHAR(64) NOT NULL UNIQUE COMMENT 'Unique username',
    `nickname` VARCHAR(128) DEFAULT '' COMMENT 'Display nickname',
    `userlevel` INT DEFAULT 0 COMMENT 'User level (0=normal, 9=admin)',
    `wechat_openid` VARCHAR(128) DEFAULT NULL COMMENT 'WeChat OpenID',
    `wechat_bound` TINYINT(1) DEFAULT 0 COMMENT 'WeChat bound flag',
    `wechat_bot_token` TEXT DEFAULT NULL COMMENT 'WeChat bot token',
    `wechat_bot_id` VARCHAR(128) DEFAULT NULL COMMENT 'WeChat bot ID',
    `wechat_pending_qrcode` VARCHAR(64) DEFAULT NULL COMMENT 'Pending QR code',
    `avatar_url` VARCHAR(512) DEFAULT '' COMMENT 'Avatar URL',
    `created_at` DATETIME DEFAULT CURRENT_TIMESTAMP,
    `updated_at` DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX `idx_username` (`username`),
    INDEX `idx_userlevel` (`userlevel`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================
-- 2. System Config (global key-value store)
-- ============================================================
CREATE TABLE IF NOT EXISTS `system_config` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `config_key` VARCHAR(128) NOT NULL UNIQUE COMMENT 'Config key',
    `config_value` TEXT COMMENT 'Config value (JSON)',
    `description` VARCHAR(256) DEFAULT '' COMMENT 'Description',
    `updated_at` DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Default AI assistant prompt
INSERT INTO `system_config` (`config_key`, `config_value`, `description`) VALUES
('ai_role_prompt', '{"system_prompt": "You are a helpful AI assistant. Reply in the user\\'s language. Be concise and friendly.", "temperature": 0.7, "max_tokens": 2048, "chat_history_limit": 20}', 'AI assistant configuration')
ON DUPLICATE KEY UPDATE `config_value` = VALUES(`config_value`);

-- ============================================================
-- 3. User Messages (global message relay)
-- ============================================================
CREATE TABLE IF NOT EXISTS `user_messages` (
    `id` BIGINT AUTO_INCREMENT PRIMARY KEY,
    `from_username` VARCHAR(64) NOT NULL,
    `to_username` VARCHAR(64) NOT NULL,
    `content` TEXT NOT NULL,
    `is_delivered` TINYINT(1) DEFAULT 0,
    `is_read` TINYINT(1) DEFAULT 0,
    `scheduled_notify` DATETIME DEFAULT NULL,
    `created_at` DATETIME DEFAULT CURRENT_TIMESTAMP,
    INDEX `idx_from` (`from_username`),
    INDEX `idx_to` (`to_username`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================
-- 4. User Relation Blocks (global)
-- ============================================================
CREATE TABLE IF NOT EXISTS `user_relation_blocks` (
    `id` BIGINT AUTO_INCREMENT PRIMARY KEY,
    `blocked_by` VARCHAR(64) NOT NULL,
    `from_username` VARCHAR(64) NOT NULL,
    `to_username` VARCHAR(64) NOT NULL,
    `created_at` DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY `uk_relation` (`from_username`, `to_username`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================
-- 5. Per-user tables (auto-created by user_table_manager.py)
--    Table naming: u_{sanitized_username}_xxx
--
--    - u_{user}_chat_history  : Chat messages (AI + NPC)
--    - u_{user}_tasks         : Scheduled tasks
--    - u_{user}_notifications : Notification records
-- ============================================================

-- ============================================================
-- 6. Daily Usage Tracking
-- ============================================================
CREATE TABLE IF NOT EXISTS `user_daily_usage` (
    `id` BIGINT AUTO_INCREMENT PRIMARY KEY,
    `username` VARCHAR(64) NOT NULL,
    `command_type` VARCHAR(64) NOT NULL,
    `used_date` DATE NOT NULL,
    `used_at` DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY `uk_user_cmd_date` (username, command_type, used_date),
    INDEX `idx_username` (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
