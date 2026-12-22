-- R57：撤回、未读、@ 提醒（IM 里「不丢消息」的三件小事）
ALTER TABLE group_messages ADD COLUMN revoked_at TEXT;
ALTER TABLE group_messages ADD COLUMN revoked_by INTEGER;
-- 每个人（成员位）读到哪了；AI 成员也占一行，但不会用到
ALTER TABLE chat_members ADD COLUMN last_read_id INTEGER;

CREATE INDEX IF NOT EXISTS ix_group_messages_group_id ON group_messages(group_id, id);

-- 老库升级：把历史消息当已读，不然一进来 99+
UPDATE chat_members SET last_read_id=(SELECT COALESCE(MAX(id),0) FROM group_messages x WHERE x.group_id=chat_members.group_id) WHERE kind='human' AND last_read_id IS NULL;
