-- 069_ai_copilot.sql
-- AI 副驾（R23）：工作台内置的对话入口 = 会话 + 消息 + 工具调用记录。
-- 设计取向和「聊天玩具」相反：
--   1) 每条助手消息都带 meta_json（用了哪些工具、耗时、模型），可复盘、可审计；
--   2) 工具调用单独落 ai_actions，失败也记（AI 说了什么、做了什么必须分开看）；
--   3) 会话标题由首条消息截断生成，不额外调用模型，省算力。

CREATE TABLE IF NOT EXISTS ai_sessions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL DEFAULT '新对话',
    model       TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS ai_messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  INTEGER NOT NULL,
    role        TEXT NOT NULL,               -- user / assistant
    content     TEXT NOT NULL DEFAULT '',
    meta_json   TEXT,                        -- {model, deep, tools:[...], elapsed_ms, degraded}
    at          TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_ai_messages_session ON ai_messages(session_id, id);

CREATE TABLE IF NOT EXISTS ai_actions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  INTEGER NOT NULL,
    message_id  INTEGER,
    tool        TEXT NOT NULL,
    args_json   TEXT,
    ok          INTEGER NOT NULL DEFAULT 1,
    result_json TEXT,
    elapsed_ms  INTEGER NOT NULL DEFAULT 0,
    at          TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_ai_actions_session ON ai_actions(session_id, id);
