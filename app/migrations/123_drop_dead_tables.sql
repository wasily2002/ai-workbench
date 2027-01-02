-- 123_drop_dead_tables.sql
-- R253：工单 / SLA / 值班表在 R246 已从代码里整体删除（app/tickets_sla.py、app/oncall*.py、
-- hud 里相关卡片与接口全清），但四张表还留在老库里。本轮做物理清表。
--
-- 为什么用「新增一条迁移」而不是直接删 033/044/049/051/108：
--   迁移是带版本号的账本，删文件会让老库的 schema_migrations 与新库对不上，
--   schema 校验、迁移计数都会打架。保留历史、追加一条删除迁移，新库也是
--   「先建后删」，最终两边的表集合一致。
--
-- 保留不动的：settlement_reconciliations.ticket_id 这一列（对账差异单当年借工单表记状态，
-- 现在差异单自己落 settlement_reconciliations，列只作历史留痕，读的地方改为软引用，不清）。
DROP INDEX IF EXISTS idx_tickets_sla;
DROP INDEX IF EXISTS idx_ticket_events;
DROP INDEX IF EXISTS idx_oncall_window;
DROP INDEX IF EXISTS idx_tickets_ref;
DROP TABLE IF EXISTS ticket_events;
DROP TABLE IF EXISTS ticket_replies;
DROP TABLE IF EXISTS tickets;
DROP TABLE IF EXISTS oncall_roster;
