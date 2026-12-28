-- R193：技能外采（skill mining）——"没有的能力"去 GitHub 找现成项目。
--
-- 为什么单独两张表：候选（还没决定）和已采纳（进了 AI 技能表）是两种生命周期。
-- skill_cand 里一条 = 一个外部仓库被某个缺口/关键词搜到的快照（星标、许可、活跃度、
-- 打分依据）。skill_ext 里一条 = 已经登记成 ext.<sid> 技能卡的那一项，enabled 决定它
-- 会不会进 AI 的技能召回。
--
-- 关键取舍：cand 的 state 一旦被人工判过（adopted/rejected）就不再被后续检索翻回 new，
-- 否则同一批"我明确不要的"每次搜都会重新冒出来。
CREATE TABLE IF NOT EXISTS skill_cand (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  repo         TEXT NOT NULL,                  -- owner/name
  source       TEXT NOT NULL DEFAULT 'github',
  query        TEXT,                           -- 实际搜的检索词
  gap_id       INTEGER,                        -- 来自哪条 evolve_gaps（可空）
  gap_text     TEXT,                           -- 缺口原话（可空）
  title        TEXT,
  summary      TEXT,
  url          TEXT,
  stars        INTEGER,
  license      TEXT,
  pushed_at    TEXT,
  topics_json  TEXT,
  score        REAL,
  why_json     TEXT,                           -- 打分依据，给人复核
  state        TEXT DEFAULT 'new',             -- new | adopted | rejected
  found_at     TEXT,
  updated_at   TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_skill_cand_repo ON skill_cand(repo);
CREATE INDEX IF NOT EXISTS idx_skill_cand_state ON skill_cand(state);

CREATE TABLE IF NOT EXISTS skill_ext (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  sid        TEXT NOT NULL,                    -- 进技能表的 id：ext.github.owner.name
  cand_id    INTEGER,
  title      TEXT,
  repo       TEXT,
  url        TEXT,
  kind       TEXT DEFAULT 'info',              -- info（只说明，不执行）| http（按模板调）
  spec_json  TEXT,                             -- {method,url,headers,args,timeout}
  enabled    INTEGER DEFAULT 1,
  adopted_at TEXT,
  updated_at TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_skill_ext_sid ON skill_ext(sid);
