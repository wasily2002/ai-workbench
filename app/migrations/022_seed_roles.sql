INSERT OR IGNORE INTO roles(name, permissions) VALUES
  ('admin', '["*"]'),
  ('creator', '["dataset:create","dataset:register","dataset:license","effect:install","order:create"]'),
  ('buyer', '["order:create","dataset:compute","effect:order"]');
