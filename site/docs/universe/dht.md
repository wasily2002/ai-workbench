# DHT 与中继

## 距离与路由

```text
distance(target, node) = int(sha256(target + node_id), 16)
```

取最小者作为最近节点，稳定、可复现、无需网络即可用单机模拟。

- `POST /api/dht/announce`：登记节点（可选 `world_id` 时联动 `relay.forward_dht_announce`）。
- `GET /api/dht/nodes`：在线节点列表（按 `last_seen` 排序）。
- `GET /api/dht/nearest?target=&k=`：K 近邻。
- `POST /api/dht/gc`：清理超期节点并返回数量。

## 中继

- `POST /api/relay/world_event`：接收他节点转发的事件（需 `verify_node` 通过）。
- `GET /api/relay/failures`：失败记录，用于排查对端不可达。
- `verify_node` 先按 `nodes.name` 匹配，再回落 `nodes.node_id`。

## 边界

当前实现是「可用的 K 近邻 + 显式中继」，不是完整 Kademlia（无 k-bucket 分裂与迭代收敛）。
多机横向扩展前需补齐路由表维护与 NAT 穿透方案。
