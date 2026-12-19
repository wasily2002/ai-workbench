# Fork 语义

Fork 是「复制一份可独立演进的世界」，不是分支指针。

## 规则

- 新世界 id 由服务端生成，`forked_from` 与 `parent_world_id` 指向父世界。
- 父世界 `world_catalog.forked_count` 累加 1（表不存在时静默跳过，兼容旧库）。
- 子世界继承清单内容与可见性默认值，之后独立发事件，父世界事件流不受影响。
- 同一父世界可 Fork 多次，互不影响。

## 目录与排序

`GET /api/worlds` 与 `/api/worlds/catalog` 排序为：

```sql
ORDER BY w.created_at DESC, w.world_id DESC
```

`worlds` 表主键是 `world_id`（**没有 `id` 列**），所有查询必须用 `world_id` 或 `rowid AS id`。

## 星标

`POST /api/worlds/{id}/star` 幂等：首次返回 `starred: true`，重复返回 `false`，不重复计数。
