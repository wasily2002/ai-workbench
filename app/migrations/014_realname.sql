CREATE TABLE IF NOT EXISTS realname_verifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name_masked TEXT, id_hash TEXT, id_number_enc TEXT,
  masked_id TEXT, consent_given INTEGER DEFAULT 0, provider_tx_id TEXT,
  created_at TEXT DEFAULT (datetime('now')));
