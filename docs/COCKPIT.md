# 驾驶舱（值班面板）

`/hud/` 是节点运维视角的单页面板，一次 `GET /api/hud/overview` 把值班要看的数据凑齐，前端 15s 自动刷新（可暂停）。

## 面板分区

| 区块 | 指标 | 口径 |
|---|---|---|
| 节点 | node_id、pid、uptime、库文件大小、blob 总大小 | `os.getpid()`、进程启动时间、`os.path.getsize(DB_PATH)`、`SUM(blobs.size)` |
| 世界 · 本租户 | 世界数、文件、分块、成员 | 按 `X-Tenant-Id` 过滤 `worlds`（缺省 `default`，`NULL` 视为 default） |
| 在线节点 | online/total、平均 RTT | `dht_nodes.status='online'`；对在线节点主动 `GET <endpoint>/api/health`，超时 0.6s，结果缓存 20s |
| 迁移版本 | 最大版本、已应用数、待执行 | `schema_migrations` + `scripts/migrate.py` 的 pending 计算 |
| 世界占用 | 每个世界的文件数、体积、占比条、成员 | `world_file_refs` ⋈ `files`（未删除）⋈ `file_versions.size` |
| 邻居延迟 | 每节点状态点、端点、RTT、最近心跳 | 同上探活；`age_s > 3600` 整行置灰（心跳过期） |
| 迁移耗时 | 折线 + 最近 6 条 | `migration_runs`（064 起有 `duration_ms`）；旧库回落到 `schema_migrations.applied_at` 时间线 |
| 世界列表 / 创建 Fork 发布 | 原有能力保留 | `GET/POST /api/worlds`、`/fork`、`/publish`（列表接口本身不按租户过滤，故标注「全部租户」） |
| 连接设置 | endpoint / token / tenant | localStorage，默认折叠 |

## 迁移耗时是怎么来的

- `app/migrations/064_migration_runs.sql` 建表 `migration_runs(version, started_at, finished_at, duration_ms, ok, error)`。
- `app/db.py::apply_migrations` 每条迁移用 `time.perf_counter()` 计时，成功/失败都落一行；表不存在时静默跳过（旧库兼容）。
- 升级到 064 之前的迁移没有耗时，面板会明确标注「只有 1 次带耗时的迁移」，不会用假数据填满曲线。

## 接口

```
GET /api/hud/overview
Header: X-Tenant-Id（可选）
```

返回：

```json
{
  "node": {"node_id","pid","started_at","uptime_s","db","tenant","db_bytes","blob_bytes"},
  "totals": {"files","chunks","worlds","members","tasks"},
  "schema": {"applied","max_version","pending":[...]},
  "worlds": [{"world_id","name","visibility","members","files","bytes","forked_from","updated_at"}],
  "peers":  [{"node_id","endpoint","status","last_seen","age_s","rtt_ms","reachable"}],
  "migrations": {"source":"runs|applied_at","items":[{"version","started_at","duration_ms","ok"}]}
}
```

## 验收

```powershell
# 1) 迁移（首次会建 migration_runs 并记录本次耗时）
.\.venv\Scripts\python.exe scripts\migrate.py

# 2) 接口
curl.exe -s "http://127.0.0.1:8010/api/hud/overview" -H "X-Tenant-Id: t_d2336071"

# 3) 页面
#    浏览器打开 http://127.0.0.1:8010/hud/ ，看四张 KPI、世界占用条、邻居 RTT、迁移折线

# 4) 回归
.\.venv\Scripts\python.exe -m pytest -q      # 含 tests/test_hud_overview.py
```

## 已知边界

- 邻居 RTT 是「面板触发的探活」，不是持续心跳；离线节点会显示「超时」，不会误报成 0ms。
- `worlds` 接口本身不按租户过滤（历史行为），所以「世界列表（全部租户）」与 KPI「世界 · 本租户」数量可能不同，这是有意标注的。
- 未引入外网字体/图表库，折线用原生 canvas 画。

## 账本卡（P6-5）

`/api/hud/overview` 里每个世界多一个 `ledger` 字段：

```json
{"ok": true, "events": 3722, "error": null, "head": "4748f280b5eb"}
```

面板据此渲染「账本链」KPI（全部通过 / N 个异常）、链头列表（前 6 个世界），以及世界表最后一列的
`✓ 已校验 / ✗ 异常` 徽标（悬停显示 `error`）。校验是**每次刷新都重算**——3722 条约 40ms，可以接受；
世界数变多后应改成按需校验，见 `docs/LEDGER.md` 第 6 节。
