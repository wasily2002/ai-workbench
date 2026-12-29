# R206：上行带宽真测 + 联邦节点真握手 —— 两条边界按「真实世界」补齐

> 用户口径：这两件事都要**按照世界的进行**（不是手填一个数字了事）。
> 结论先行：现在上行带宽有两种真测路径（本机栈 / 真实对端出口），联邦节点必须**出示签名证明**
> 才能把 35% 的折算提到 60%，而且容量换成**对端自己实测**的值 —— 手填的 500 GB 不再管用。

## 1. 上行带宽：测两次，用哪次要讲清

| 测法 | 怎么测 | 结论可信度 |
|---|---|---|
| `mode=local` 本机栈 | 起一个只读丢弃的 TCP 监听（127.0.0.1 随机端口），往里灌 8 MB，量真实传输速率 | 是这台机器能吐出的**上界**（协议栈+缓冲），**不含运营商限速**，所以不计入对外带宽 |
| `mode=remote` 出口 | 向一个真实对端 `POST /api/planet/upstream-probe` 上传 4 MB，对端读掉并回字节数 | 只有对端**不在本机**时才代表公网上行 |

判定口径写在 `usable_uplink()` 里：**出口实测（非回环）> 声明值**；本机栈只做上界展示与钳制
（出口测得比本机栈还高时，按本机栈封顶）。

本机实测（2026-12-30）：本机栈 1 192–4 864 Mbit/s（每次跑差异大，取决于当时的 I/O 调度与 CPU 抢占），
出口经对端回环 808–1 558 Mbit/s —— 两者都被明确标成「回环」，容量条上写的仍是
`声明值（出口测到的是本机回环） · 本机栈上界 XXXX Mb`，没有把 4 Gbit/s 冒充成公网带宽。
这正是不骗人的地方：**没接真实对端之前，对外带宽就是声明值**。

```powershell
# 真测（body: mode=local|remote, endpoint, mb）
POST /api/planet/uplink/probe
```

## 2. 联邦节点：要它自己签名

`GET /api/planet/attest?nonce=&ts=&node_id=` —— 本机作为节点应答：

```
answer = HMAC-SHA256(secret, "node_id|nonce|ts|storage|cells|uplink")
capacity = { storage_bytes: 磁盘可用×0.5, cells_per_sec: 实测×0.6, uplink_mbps: 当前口径 }
```

`POST /api/planet/sources/{id}/verify?confirm=1` —— 真握手，四道检查全过才算：

| 检查 | 失败原因 |
|---|---|
| 对端可达（6 s 超时） | `unreachable: …` |
| `nonce` 原样回显 | `nonce_mismatch` |
| `ts` 与本地时钟差 ≤120 s | `stale_ts` |
| 签名能用共享密钥复算 | `bad_signature` |

通过后：`verified=1`、`last_latency_ms`、`attested_json` 落库，`storage_bytes/cells_per_sec/uplink_mbps`
**换成对端实测值**（我们手填的数被覆盖）；未验证的一律 `×0.35`，验证过 `×0.6`（再乘 availability）。
失败则写 `last_error`，界面显示「未验证 + 原因」，绝不放宽。

信任根：`WB_PLANET_NODE_SECRET`（env）优先；没设就在 workspace 生成 `.planet_node_secret` 复用。
两个进程（8014 工作台 / 8015 对端）共享同一密钥 —— 这就是「同一张网里的信任根」。

## 3. 实测数据（两个真进程，跨 HTTP）

| 项 | 结果 |
|---|---|
| 握手时延 | 415–561 ms（含对端 `/attest` 内部实测磁盘与 CPU 的时间） |
| 对端自报容量 | 9.45 GB 存储 / 54.7–60.8×10⁶ cell·s⁻¹（对端自己的实测量） |
| 握手前 → 后可用存储 | 9.5 GB → 14.0 GB（+9.45×0.6×0.8） |
| 握手后上行 | 20.0 → 29.6 Mbit/s（对端声明 20 ×0.6×0.8） |
| 错密钥对端 | `503 bad_signature`，仍按 35% 计（105 GB，不是它自报的 500 GB） |
| 端点 8099 不存在 | `503 unreachable: … 10061` |

## 4. 界面

编辑器折叠区新增两块，都在「容量不够？真加容量」里：

- **上行带宽实测**：`测本机上行` / `测出口（对端）` 两个按钮；容量条第三格的副标题会变成
  `出口实测` 或 `声明值（出口测到的是本机回环） · 本机栈上界 4405 Mb`
- **联邦节点**：每个节点一行，带 `未验证/已验证` 徽标、握手时延、对端实测容量，右侧 `真握手 / 重新握手`

Toast 与事件流都留痕（`已握手：542 ms，对端实测 9.45 GB / 54.74×10⁶ cell/s`、
`出口测到本机回环 808 Mbit/s，不计入对外带宽`）。

## 5. 踩坑

1. `ts` 里的 `+00:00` 在 query string 里会被解成空格 → 签名对不上。`verify_node` 用 `urlencode` 是
   正确的，自检里手拼 URL 必须同样转义（B1 就是这么挂过一次）。
2. 一开始让本机栈实测直接顶替容量 → 回环 4 364 Mbit/s 把「带宽」这一轴彻底废掉，
   6371 km 也只卡存储不卡带宽。改成「本机栈只作上界、对外取出口或声明」后语义才对。
3. 回环对端测出的「出口」同样虚高，故加 `loopback` 判定：`127.0.0.1/localhost/::1/127.*` 一律不计入。
4. 界面取证跑在复用的临时库上会读到上一轮已验证的节点（断言「未验证」直接 FAIL）；
   干净库 + `节点 ID 带时间戳` + 按行定位，才稳定。

## 6. 复验

```powershell
cd D:\wasily-work\ai-workbench
$env:PYTHONIOENCODING='utf-8'; $env:PYTHONPATH='D:\wasily-work\ai-workbench'
.\.venv\Scripts\python.exe scripts\r206_be.py     # 25 项：本机栈/签名/跨进程握手/出口/错密钥/不通/折扣
```

界面取证要两个进程，且共享同一密钥：

```powershell
$env:WB_PLANET_NODE_SECRET='r206-ui-secret'
$env:WORKBENCH_WORKSPACE='D:\wbshots\r206uiws'; $env:WB_CHUNKVEC='0'; $env:ALLOW_X_USER_ID='true'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8014
$env:WORKBENCH_WORKSPACE='D:\wbshots\r206uiwu'; $env:WB_PLANET_NODE_ID='wb-node-ui'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8015
$env:WB_SHOT_DIR='D:\wbshots'
.\.venv\Scripts\python.exe scripts\r206_ui.py     # 13 项：上界标注/未验证→已验证/容量变大/回环不当公网
```

结果：后端 **25/25 PASS**，界面 **13/13 PASS**；R205 回归 `r205_be.py` **38/38**、`r205_ui.py` **PASS**。

## 7. 还剩下的边界（如实写）

- 出口测速需要**一台不在本机的节点**才有意义。手头只有一台机器，所以现在测到的出口都是回环，
  容量仍按声明值 —— 要拿到真实公网上行，得用户在另一台机器/云主机上跑一个实例并填它的 endpoint。
- 握手只校验「对端确实活着、且确实有它自报的容量」，**不校验它是否真的会把这份容量借出来**
  （没有分片写入与回读校验）。那需要把世界数据真按 shard 写到对端再读回，是下一步。
- 容量源没有到期清理任务：云包 `expires_at` 过期只是不再计入，行还在表里。

## 8. 截图

| 文件 | 内容 |
|---|---|
| `docs/screenshots/r206-a-uplink-measured.png` | 点「测本机上行」后：容量仍 20.0 Mbit/s（声明值），副标题标出「本机栈上界 4405 Mb」 |
| `docs/screenshots/r206-b-node-verified.png` | 对端 `wb-node-ui-…` 已验证 · 542 ms · 9.45 GB / 54.74×10⁶ cell/s，toast「已握手」 |
| `docs/screenshots/r206-c-capacity-with-node.png` | 握手后可用存储 9.5 → 14.0 GB、上行 20.0 → 29.6 Mbit/s |
| `docs/screenshots/r206-d-uplink-remote.png` | 出口真上传 808 Mbit/s，但 toast 明说「对端在本机回环：只算上界，公网上行仍按声明值」 |
