# AI Multi-User Assistant

一个开源的多用户 AI 助手后端系统，支持 AI 对话、定时任务、通知推送、微信集成。

基于 **FastAPI + MySQL + WebSocket + APScheduler** 构架，每个用户拥有独立的数据表，实现数据隔离。

## 核心特性

- **多用户 AI 对话** — 支持任何 OpenAI 兼容 API（OpenAI、DeepSeek、Claude 代理等）
- **用户数据隔离** — 每个用户独立的聊天记录、任务、通知表，自动创建
- **定时任务系统** — 支持单次、每日、每周、每月、自定义 cron 表达式
- **实时通知** — WebSocket 实时推送 + 微信消息通知
- **微信集成** — 基于腾讯 iLink Bot API，用户扫码绑定，支持文本/图片/语音消息
- **NPC 角色对话** — 可配置多个 NPC 角色，独立人设和对话上下文
- **联网搜索** — 可选的百度智能搜索 API，为 AI 提供实时信息
- **语音转文字** — 可选的 Whisper STT，支持微信语音消息识别
- **用户间消息** — 用户可互相发送消息和定时提醒

## 架构总览

```
┌─────────────────────────────────────────────────┐
│                   FastAPI App                     │
├──────────┬──────────┬──────────┬─────────────────┤
│ Auth API │ Chat API │ Task API │ Notification API│
├──────────┴──────────┴──────────┴─────────────────┤
│              AI Module (OpenAI API)               │
├──────────────────────────────────────────────────┤
│         User Table Manager (per-user isolation)   │
├──────────┬───────────────────┬───────────────────┤
│ MySQL    │  APScheduler      │  WebSocket Manager│
│ (async)  │  (task dispatch)  │  (real-time push) │
├──────────┴───────────────────┴───────────────────┤
│  WeChat Integration (iLink Bot API long polling) │
└──────────────────────────────────────────────────┘
```

## 目录结构

```
├── backend/
│   ├── main.py                 # 应用入口，FastAPI + WebSocket
│   ├── config.py               # 配置加载（.env → Settings）
│   ├── database.py             # 数据库连接管理（同步+异步）
│   ├── models.py               # Pydantic 数据模型
│   ├── ai_module.py            # AI 对话核心模块
│   ├── task_scheduler.py       # 定时任务调度（APScheduler + Timer）
│   ├── user_table_manager.py   # 用户独立表管理器
│   ├── wechat_integration.py   # 微信 iLink Bot 集成
│   ├── web_search.py           # 百度联网搜索模块
│   ├── requirements.txt        # Python 依赖
│   └── routes/
│       ├── auth.py             # 用户认证路由
│       ├── chat.py             # 聊天路由
│       ├── tasks.py            # 定时任务路由
│       ├── notifications.py    # 通知路由
│       └── wechat.py           # 微信路由
├── database/
│   └── schema.sql              # 数据库建表脚本
├── .env.example                # 环境变量模板
├── .gitignore
└── README.md
```

## 快速开始

### 1. 环境要求

- Python 3.10+
- MySQL 8.0+
- Node.js 18+（如需前端）

### 2. 安装依赖

```bash
cd backend
python -m venv venv
# Windows:
venv\Scripts\activate
# Linux/Mac:
source venv/bin/activate

pip install -r requirements.txt
```

### 3. 配置环境变量

```bash
cp .env.example .env
```

编辑 `.env` 文件，至少填写：

```env
DB_HOST=127.0.0.1
DB_PORT=3306
DB_USER=root
DB_PASSWORD=your_password
DB_NAME=ai_assistant

AI_API_BASE=https://api.openai.com/v1
AI_API_KEY=sk-your-key
AI_MODEL=gpt-4o-mini
```

### 4. 启动服务

```bash
cd backend
python main.py
```

服务默认运行在 `http://localhost:8000`。

首次启动会自动：
- 创建数据库和表结构
- 启动定时任务调度器
- 恢复数据库中的待执行任务

### 5. 验证

```bash
# 健康检查
curl http://localhost:8000/api/health

# 注册用户
curl -X POST http://localhost:8000/api/auth/register \
  -H "Content-Type: application/json" \
  -d '{"username": "testuser", "nickname": "Test"}'

# 发送聊天消息
curl -X POST http://localhost:8000/api/chat/testuser \
  -H "Content-Type: application/json" \
  -d '{"content": "Hello!"}'
```

## API 接口文档

启动服务后访问 `http://localhost:8000/docs` 查看自动生成的 Swagger 文档。

### 认证接口 `/api/auth`

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/auth/ensure` | 确保用户存在（页面加载时调用） |
| POST | `/api/auth/register` | 注册新用户 |
| POST | `/api/auth/login` | 用户登录 |
| GET | `/api/auth/user/{username}` | 获取用户信息 |

### 聊天接口 `/api/chat`

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/chat/{username}` | 发送聊天消息，AI 生成回复 |
| GET | `/api/chat/{username}/history` | 获取聊天历史（分页） |
| GET | `/api/chat/{username}/npcs` | 获取可用 NPC 列表 |

**聊天请求体：**
```json
{
  "content": "你好",
  "chat_type": "ai",
  "npc_id": null
}
```

- `chat_type`: `"ai"` 普通 AI 对话，`"npc"` NPC 角色对话
- `npc_id`: NPC 对话时指定 NPC 标识

**自动提醒检测：** 消息中包含"通知"、"提醒"等关键词时，系统自动创建定时任务。

### 定时任务接口 `/api/tasks`

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/tasks/{username}` | 创建定时任务 |
| GET | `/api/tasks/{username}` | 获取任务列表（分页，可按状态过滤） |
| PUT | `/api/tasks/{username}/{task_id}` | 更新任务 |
| DELETE | `/api/tasks/{username}/{task_id}` | 删除任务 |

**创建任务请求体：**
```json
{
  "title": "提醒：开会",
  "description": "下午3点有会议",
  "task_type": "once",
  "trigger_time": "2026-05-16T15:00:00",
  "notify_web": true,
  "notify_wechat": false
}
```

任务类型：`once`（单次）、`daily`（每日）、`weekly`（每周）、`monthly`（每月）、`custom`（自定义 cron）。

### 通知接口 `/api/notifications`

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/notifications/{username}` | 获取通知列表（分页，可按已读过滤） |
| PUT | `/api/notifications/{username}/{id}/read` | 标记单条已读 |
| PUT | `/api/notifications/{username}/read-all` | 全部标记已读 |
| DELETE | `/api/notifications/{username}/{id}` | 删除通知 |
| POST | `/api/notifications/{username}/send-message` | 向其他用户发送消息 |

**发送消息请求体：**
```json
{
  "to_username": "other_user",
  "content": "你好！",
  "schedule_time": null
}
```

### 微信接口 `/api/wechat`

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/wechat/{username}/bind-qrcode` | 生成微信绑定二维码 |
| GET | `/api/wechat/{username}/bind-status` | 查询绑定状态 |
| POST | `/api/wechat/webhook` | 微信 Bot 回调接口 |
| GET | `/api/wechat/bot/health` | 检查 Bot 服务状态 |

### WebSocket

连接地址：`ws://localhost:8000/ws/{username}`

接收的消息类型：
- `chat` — 聊天消息
- `notification` — 通知推送
- `task_update` — 任务状态更新
- `pong` — 心跳响应

客户端发送 `{"type": "ping"}` 进行心跳保活。

## 数据库设计

### 全局表

| 表名 | 说明 |
|------|------|
| `users` | 用户主表 |
| `system_config` | 系统配置（AI 提示词、NPC 列表等） |
| `user_messages` | 用户间消息中转 |
| `user_relation_blocks` | 用户间消息屏蔽 |
| `user_daily_usage` | 每日功能使用计数 |

### 用户独立表（自动创建）

每个用户注册时自动创建以下表，表名格式为 `u_{sanitized_username}_xxx`：

| 表名 | 说明 |
|------|------|
| `u_{user}_chat_history` | 聊天记录（AI + NPC） |
| `u_{user}_tasks` | 定时任务 |
| `u_{user}_notifications` | 通知记录 |

## 配置说明

### AI 提示词配置

通过数据库 `system_config` 表的 `ai_role_prompt` 键配置：

```json
{
  "system_prompt": "你是一个有帮助的AI助手...",
  "temperature": 0.7,
  "max_tokens": 2048,
  "chat_history_limit": 20
}
```

### NPC 角色配置

通过 `system_config` 表的 `npc_list` 键配置：

```json
{
  "npcs": [
    {
      "id": "npc_001",
      "name": "村长",
      "prompt": "你是新手村的村长，慈祥而智慧，用古风口吻说话。"
    },
    {
      "id": "npc_002",
      "name": "铁匠",
      "prompt": "你是铁匠铺的老板，性格豪爽，说话粗犷。"
    }
  ]
}
```

## 部署指南

### Linux 服务器部署

```bash
# 1. 安装 Python 3.10+
sudo apt update
sudo apt install python3.10 python3.10-venv

# 2. 安装 MySQL
sudo apt install mysql-server

# 3. 克隆项目
git clone <your-repo-url>
cd ai-multi-user-assistant/backend

# 4. 创建虚拟环境并安装依赖
python3.10 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 5. 配置 .env
cp ../.env.example .env
nano .env  # 填写数据库和 AI API 配置

# 6. 启动（生产环境建议用 systemd 或 screen）
nohup python main.py > app.log 2>&1 &
```

### 使用 systemd 管理服务

创建 `/etc/systemd/system/ai-assistant.service`：

```ini
[Unit]
Description=AI Multi-User Assistant
After=network.target mysql.service

[Service]
Type=simple
User=www
WorkingDirectory=/path/to/ai-multi-user-assistant/backend
ExecStart=/path/to/ai-multi-user-assistant/backend/venv/bin/python main.py
Restart=always
RestartSec=5
Environment=PYTHONIOENCODING=utf-8

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable ai-assistant
sudo systemctl start ai-assistant
sudo systemctl status ai-assistant
```

### Nginx 反向代理

```nginx
server {
    listen 80;
    server_name your-domain.com;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;

        # WebSocket support
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 86400;
    }
}
```

## 后续可开发功能

本项目具备良好的扩展性，以下是适配当前 AI 生态的可开发方向：

### 1. Skill 技能系统

将 AI 助手从单一对话升级为可扩展的技能平台：

- **技能注册接口** — 在 `system_config` 中注册技能定义（名称、描述、参数 schema）
- **技能路由** — 新增 `/api/skills` 路由，支持技能的 CRUD 和执行
- **自动技能匹配** — AI 根据用户意图自动选择并调用合适的技能
- **技能市场** — 支持导入/导出技能配置，实现技能共享

示例技能：天气查询、日程管理、翻译、代码执行、数据分析等。

### 2. Agent 角色系统

构建多 Agent 协作框架：

- **Agent 定义** — 每个 Agent 有独立的 system prompt、工具集、记忆
- **Agent 路由** — 新增 `/api/agents` 路由，支持 Agent 的创建和管理
- **多轮对话记忆** — 为每个 Agent 维护独立的上下文窗口和长期记忆
- **Agent 间通信** — 支持 Agent 之间的消息传递和协作

### 3. 工具调用（Function Calling）

集成 OpenAI Function Calling 能力：

- **工具注册** — 在配置中定义可用工具的 JSON Schema
- **自动调用** — AI 根据对话内容自动决定调用哪些工具
- **结果注入** — 工具执行结果自动注入对话上下文

### 4. 知识库 / RAG

为 AI 添加私有知识检索能力：

- **文档上传** — 支持 PDF、Markdown、TXT 等格式
- **向量化存储** — 集成 embedding 模型和向量数据库（如 ChromaDB、Milvus）
- **检索增强** — 对话时自动检索相关文档片段注入 prompt

### 5. 多模态增强

扩展 AI 的感知能力：

- **图片理解** — 已支持基础的图片 URL 传入，可扩展为本地图片上传
- **文件处理** — 支持上传文件让 AI 分析（Excel、CSV、代码文件等）
- **语音对话** — 已有 STT 基础，可添加 TTS 实现完整的语音对话

### 6. 插件系统

构建可热插拔的插件架构：

- **插件接口** — 定义标准的插件生命周期（初始化、执行、清理）
- **事件钩子** — 在消息接收、AI 回复、任务执行等关键节点提供钩子
- **权限控制** — 基于用户等级的插件访问控制

## 技术栈

| 组件 | 技术 |
|------|------|
| Web 框架 | FastAPI 0.115 |
| 数据库 | MySQL 8.0 + SQLAlchemy 2.0（异步） |
| AI 接口 | OpenAI 兼容 API（openai SDK） |
| 任务调度 | APScheduler 3.10 + threading.Timer |
| 实时通信 | WebSocket（FastAPI 原生） |
| 微信集成 | 腾讯 iLink Bot API |
| 数据验证 | Pydantic 2.10 |
| HTTP 客户端 | httpx |

## License

MIT License

## 贡献

欢迎提交 Issue 和 Pull Request。
