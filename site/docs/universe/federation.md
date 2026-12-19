# 世界与事件链

一个世界是一份可签名的清单（`worlds.manifest_json` + `manifest_hash` + `signature`），带可见性
（`public` / `private`）、成员、订阅与事件流。

## 生命周期

1. **创建 / 更新**：`POST /api/worlds`，同 `world_id` 重复提交走 upsert（兼容离线重放）。
2. **加入**：`POST /api/worlds/{id}/join`，写 `world_members`，发 `member_joined` 事件。
3. **发布**：`POST /api/worlds/{id}/publish`，置 `visibility=public`，upsert `world_catalog`。
4. **收藏 / 订阅**：`star` 幂等累加 `star_count`；`subscriptions` 记录节点订阅关系。
5. **Fork**：`POST /api/worlds/{id}/fork`，新世界 `forked_from` 指向父世界，`forked_count + 1`。

## 事件链

```text
body      = {type, world_id, payload, created_at, actor}
prev_hash = 上一条事件的 hash（首条为 "" ）
hash      = sha256(prev_hash + canonical(body))
```

任何节点都可从头重放校验；中间被改一个字节，后续哈希全部失配。

## 实时推送

`WS /ws/worlds/{world_id}`：

- 连上先回填最近 20 条，然后游标推进到最大 id（不重复推）。
- 支持 `ping` / `pong` 保活。
- 服务端 `fanout_loop()` 每秒轮询新增事件，广播成功后尝试中继给订阅节点，失败写 `relay_failures`。

兼容旧的 `WS /ws/world/{id}`（`WorldHub`）路径，供历史页面使用。
