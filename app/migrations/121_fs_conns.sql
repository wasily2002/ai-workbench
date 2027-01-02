-- R249：文件管理器 · 远程位置（导入源）
--
-- 用户口径：「导入数据的方式参考服务器文件管理方式例如 ftp 工具，但用户页面就和 windows 的
-- 文件管理器一样查看，不要改变原始文件位置」。
-- 也就是说这里存的只是「怎么连过去」，不是「把文件搬进来」：
-- 浏览远程 → 选中 → 拉到本地指定目录（复制一份），远程那份原地不动，本地原有文件也不挪窝。
CREATE TABLE IF NOT EXISTS fs_conns (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  name        TEXT    NOT NULL DEFAULT '',
  proto       TEXT    NOT NULL DEFAULT 'ftp',   -- ftp / sftp / webdav
  host        TEXT    NOT NULL DEFAULT '',
  port        INTEGER NOT NULL DEFAULT 0,
  username    TEXT    NOT NULL DEFAULT '',
  secret_enc  TEXT    NOT NULL DEFAULT '',
  root_path   TEXT    NOT NULL DEFAULT '/',     -- 连上后默认落在哪个远程目录
  tls         INTEGER NOT NULL DEFAULT 0,        -- 1 = FTPS / https
  passive     INTEGER NOT NULL DEFAULT 1,
  note        TEXT    NOT NULL DEFAULT '',
  created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
  last_ok_at  TEXT,
  last_error  TEXT
);
CREATE INDEX IF NOT EXISTS ix_fs_conns_proto ON fs_conns(proto);
