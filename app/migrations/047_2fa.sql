ALTER TABLE users ADD COLUMN email_verified INTEGER DEFAULT 0;
ALTER TABLE users ADD COLUMN totp_secret TEXT;
ALTER TABLE users ADD COLUMN totp_enabled INTEGER DEFAULT 0;
CREATE TABLE IF NOT EXISTS email_verifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, email TEXT, token_hash TEXT,
  expires_at TEXT, verified_at TEXT, created_at TEXT DEFAULT (datetime('now')));
