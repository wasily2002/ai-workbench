CREATE TABLE IF NOT EXISTS invoices (
  id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER, invoice_no TEXT, type TEXT,
  amount REAL, tax REAL, pdf_url TEXT, created_at TEXT DEFAULT (datetime('now')));
