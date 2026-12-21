-- R29 换表征：给每条学到的路由存一份句向量（本机 GGUF，1536 维）
CREATE TABLE IF NOT EXISTS route_vectors (
  route_id   INTEGER PRIMARY KEY,      -- = learned_routes.id
  dim        INTEGER NOT NULL,
  vec_json   TEXT NOT NULL,            -- 1536 个 float，JSON 数组
  model      TEXT,
  updated_at TEXT NOT NULL
);
-- 基准现在有三个规划器：规则 / 字面(+规则) / 向量混合(+规则)
ALTER TABLE evolve_runs ADD COLUMN vector_json TEXT;
