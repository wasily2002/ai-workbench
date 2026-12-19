CREATE TABLE IF NOT EXISTS contracts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER, text TEXT, contract_hash TEXT,
  sign_provider TEXT, sign_status TEXT, signature_value TEXT, signer_cert TEXT,
  timestamp_token TEXT, signed_at TEXT, created_at TEXT DEFAULT (datetime('now')));
