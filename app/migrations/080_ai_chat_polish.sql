-- R38：对话层的两件事——置顶（会话是资产，得能排在最前）和反馈（答得好不好要能回流）。
ALTER TABLE ai_sessions ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0;
ALTER TABLE ai_messages ADD COLUMN feedback INTEGER NOT NULL DEFAULT 0;
