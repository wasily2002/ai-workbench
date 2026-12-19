-- 056_dht.sql
-- 阶段 C：B 语义（P2P DHT，Kademlia 风格的最简实现：节点表 + 距离排序）
CREATE TABLE IF NOT EXISTS dht_nodes (
    node_id TEXT PRIMARY KEY,
    endpoint TEXT,
    capability_json TEXT DEFAULT '{}',
    status TEXT DEFAULT 'online',
    last_seen TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS dht_routing (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    node_id TEXT,
    k_bucket_prefix TEXT,
    distance TEXT,
    last_seen TEXT DEFAULT (datetime('now'))
);
