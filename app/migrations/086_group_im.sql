-- R56：消息面与群管理补到 IM 的基线（参考「假如你来设计微信群聊」那套）
-- 群：公告、群主、面对面建群口令
ALTER TABLE chat_groups ADD COLUMN notice TEXT;
ALTER TABLE chat_groups ADD COLUMN owner_mid INTEGER;
ALTER TABLE chat_groups ADD COLUMN join_code TEXT;
-- 成员：owner / admin / member
ALTER TABLE chat_members ADD COLUMN rank TEXT;
-- 消息：文本 / 图片 / 文件，媒体信息单独一列（不许把二进制塞进 content）
ALTER TABLE group_messages ADD COLUMN kind TEXT NOT NULL DEFAULT 'text';
ALTER TABLE group_messages ADD COLUMN media_json TEXT;

CREATE INDEX IF NOT EXISTS ix_chat_groups_code ON chat_groups(join_code);
