-- R232 联盟链治理：改名单要先提案、再投票，过半才从某个高度自动生效。
-- 提案里自带 quorum（提案人写下当时的验证者名单），门槛按 quorum 严格过半算——
-- 这样每个节点只用链上数据就能算出同一个通过高度，不依赖各自的本地配置。
CREATE TABLE IF NOT EXISTS chain_gov_proposals(
  proposal_id     TEXT PRIMARY KEY,
  target          TEXT NOT NULL,          -- 被改角色的节点 id
  value           TEXT NOT NULL,          -- validator / observer
  proposer        TEXT NOT NULL,
  quorum_json     TEXT NOT NULL,          -- 提案时的验证者名单（JSON 数组，已排序）
  created_height  INTEGER,                -- 提案上链的块高
  created_at      TEXT,
  apply_height    INTEGER,                -- 过半那一块的高度 + 1；未过半为 NULL
  applied_height  INTEGER,                -- 本机实际落地的高度
  status          TEXT DEFAULT 'pending'  -- pending / approved / applied / rejected
);
CREATE INDEX IF NOT EXISTS idx_gov_proposals_status ON chain_gov_proposals(status, apply_height);

CREATE TABLE IF NOT EXISTS chain_gov_votes(
  proposal_id  TEXT NOT NULL,
  voter        TEXT NOT NULL,
  vote         TEXT NOT NULL,             -- yes / no
  height       INTEGER,
  ts           TEXT,
  PRIMARY KEY(proposal_id, voter)         -- 一人一票，后投覆盖前投
);
