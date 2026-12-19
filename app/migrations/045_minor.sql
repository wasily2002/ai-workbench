ALTER TABLE users ADD COLUMN birthdate TEXT;
ALTER TABLE users ADD COLUMN is_minor INTEGER DEFAULT 0;
ALTER TABLE users ADD COLUMN guardian_consent_at TEXT;
ALTER TABLE users ADD COLUMN guardian_verified INTEGER DEFAULT 0;
CREATE TABLE IF NOT EXISTS guardian_consents (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, guardian_name TEXT,
  guardian_id_hash TEXT, guardian_contact TEXT, consent_text_hash TEXT,
  consent_at TEXT DEFAULT (datetime('now')), revoked_at TEXT);
