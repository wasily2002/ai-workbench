ALTER TABLE tickets ADD COLUMN sla_hours INTEGER;
ALTER TABLE tickets ADD COLUMN resolution_hours INTEGER;
ALTER TABLE tickets ADD COLUMN sla_due_at TEXT;
ALTER TABLE tickets ADD COLUMN resolution_due_at TEXT;
ALTER TABLE tickets ADD COLUMN first_response_at TEXT;
ALTER TABLE tickets ADD COLUMN escalate_level INTEGER DEFAULT 0;
ALTER TABLE tickets ADD COLUMN escalated_at TEXT;
ALTER TABLE tickets ADD COLUMN breach_at TEXT;

CREATE INDEX IF NOT EXISTS idx_tickets_sla ON tickets(status, sla_due_at);

CREATE TABLE IF NOT EXISTS ticket_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket_id INTEGER NOT NULL,
  event TEXT,
  from_level INTEGER,
  to_level INTEGER,
  detail TEXT,
  created_at TEXT DEFAULT (datetime('now')));

CREATE INDEX IF NOT EXISTS idx_ticket_events ON ticket_events(ticket_id, event);
