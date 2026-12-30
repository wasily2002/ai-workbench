# R207：联邦节点「真租借」——写进去、读回来、哈希一致

日期：2026-12-31　｜　基线：R206 `2681e5a`

## 为什么有这一轮

R206 把「握手」做真了，但它只证明**对端活着、自报有这么些容量**。用户的要求是尺寸
「一切以真实尺寸计算，多大的尺寸取决于自身可以支撑的算力和存储，不可以超出自身能力」。
如果节点只是嘴上说「我有 9.45 GB」，而我们按 60% 记账，那就是拿一句自报去换真实尺寸——这正是
R206 报告里自己标出的第二条残留边界：「握手不校验它是否真把容量借出来」。

这一轮把这条边界补上：**往对端真写分片 → 逐片读回来比对 sha256 → 删掉**。写得进、读得回、
哈希一致，才算「它真借得出容量」；同时顺带拿到三个真数：写入上行、读回下行、对端磁盘剩余。

## 三档信任分级（本轮的核心口径变化）

| 状态 | 折扣 | 含义 |
| --- | --- | --- |
| 未握手 | 35% | 只知道有这么个 endpoint，可能根本不在线 |
| 已握手、未租借 | **45%**（原 60%） | 它自证活着且报了容量，但没证明借得出来 |
| 已握手 + 租借通过 | 60% | 真写进去、真读回来、哈希一致 |
| 云扩展包 | 按包 SLA 全额 | 有合同，不打联邦折扣 |

并且租借通过后，可用存储会被**对端自己报的磁盘剩余**再封顶（`storage_bytes =
min(自报容量, lease_free_bytes)`）——防止「我声明 100 TB，实际盘只剩 3 GB」。

把「只握手」从 60% 降到 45% 是刻意的：R206 的 60% 是建立在「自报可信」上的，现在有了真租借，
自报就不该再拿满折扣。R206 的回归断言同步改成 45%（`scripts/r206_be.py` C5）。

## 做了什么

### 节点侧（对端也是同一个程序，只是另起一个进程）

| 端点 | 说明 |
| --- | --- |
| `PUT /api/planet/shard/{key}` | 收一片世界数据落盘。必须带 `x-planet-sig = HMAC-SHA256(secret, "key|sha256(body)")`，验签不过 403；单片上 64 MB；写完 `fsync` 再原子替换；回报 `bytes/sha256/ms/disk_free_bytes` |
| `GET /api/planet/shard/{key}` | 原样取回；`?meta=1` 返回 `bytes + sha256` |
| `DELETE /api/planet/shard/{key}` | 删分片，同样要签名 |
| `POST /api/planet/sources/{id}/lease-check?confirm=1&mb=8` | 租借方发起：分 4 片随机数据写入 → 逐片读回算哈希 → 删干净 → 落库 |

分片落在 `<workspace>/planet_shards/`，这也是对端「真占了盘」的可核查证据（自检直接去目录数文件）。

### 本端租借流程（`planet_budget.lease_check`）

1. 生成 `run` 前缀（12 位十六进制），分片键 `lease-<run>-NN`，每次租借都不复用旧名；
2. 逐片 PUT，累加写入字节与耗时；顺手收集对端每片回报的磁盘剩余（取最小值）；
3. 逐片 GET，比对 sha256；任一不一致即 `sha_mismatch`；
4. 无论成败都尝试删除；
5. 返回 `ok / bytes / read_bytes / shards / deleted / up_mbps / down_mbps / free_bytes`。

写入吞吐 = `写入字节 × 8 / 写入耗时`，读回吞吐同理。**这两个数是这条链路实测出来的**，
不是任何一方声明的值。

## 自检结果

### 后端（`scripts/r207_be.py`，20/20 PASS）

隔离：被测端走 TestClient（`D:\wbshots\r207ws`），对端是真 uvicorn 进程 8026
（`D:\wbshots\r207node`），共享 `WB_PLANET_NODE_SECRET=r207-shared-secret`。

```
PASS [01] A1 跨进程握手成功
PASS [02] A2 只握手不租借 → 按 45% 计（不是 60%）  usable=2.55 GB · k=0.45
PASS [03] A3 租借前 lease_ok=0
PASS [04] B1 租借校验 200
PASS [05] B2 真写满 8 MiB（对端回执字节数==发送字节）  8388608 / 8388608
PASS [06] B3 分成 4 片写，逐片读回 sha256 全一致  shards=4 reason=ok
PASS [07] B4 拿到真实写入/读回吞吐（都是正数）  上行 279.21 Mb / 下行 407.44 Mb
PASS [08] B5 对端报了自己的真实磁盘剩余（用于给容量封顶）  18.8 GB
PASS [09] B6 租借完把垃圾删干净：4 片全删，节点目录无残留  deleted=4 目录文件=0
PASS [10] C1 lease_ok=1 且记录上行/下行/租借字节  leased=8 MiB
PASS [11] C2 折扣升到 60%（握手+真租借）  usable=3.39 GB
PASS [12] C3 可用存储被对端真实剩余空间封顶（storage ≤ lease_free）
PASS [13] C4 总容量比只握手时更多  12.0 GB → 12.8 GB
PASS [14] D1 签名不对的写入被拒（403）
PASS [15] D2 每次租借用新 run 前缀（不复用旧分片名）
PASS [16] D3 读不存在的分片 → 404
PASS [17] D4 删除分片同样要签名（403）
PASS [18] D5 没握手就租借 → 409 not_verified
PASS [19] D6 租借要 confirm（缺则 400）
PASS [20] D7 租借后目录仍为 0 个文件
RESULT 20/20 PASS, 0 FAIL
```

### 界面（`scripts/r207_ui.py`，12/12 PASS；8014 被测 + 8015 对端，同一密钥）

```
PASS 新接入节点先标「未验证」
PASS 握手后明确标「已握手 · 未租借」（不冒充已租借）  … 已握手 · 未租借 · 582 ms  9.43 GB · 47.24×10⁶ cell/s · 20 Mb
PASS 握手后容量变大  9.4 GB → 12.8 GB
PASS 租借通过后标「已租借 ✓」  … 真写 8.0 MB / 读回一致 · 上行 360 Mb · 下行 464 Mb · 对端剩余 18.84 GB
PASS 界面写明「读回一致」（哈希校验过）
PASS 显示真实写入/读回吞吐
PASS 显示对端自己报的磁盘剩余（容量封顶依据）
PASS 租借后容量比只握手时更多（45% → 60%）  12.82 GB → 13.95 GB
PASS 顶部容量条跟着变  9.43 GB → 13.95 GB
PASS 事件流记下租借结果
PASS 接口层 lease_ok=1、leased_bytes=8 MiB
PASS 页面无 JS 报错
RESULT PASS
```

节点行现在按状态显示三种标签：`未验证` / `已握手 · 未租借` / `已租借 ✓`，并在后面直接列出
「真写 X MB / 读回一致 · 上行 X Mb · 下行 X Mb · 对端剩余 X GB」。按钮也跟着变：未验证是「真握手」，
握手后多一个「租借校验」，租借后是「重新租借」。

截图：`docs/screenshots/r207-a-verified-unleased.png`、`r207-b-node-leased.png`、`r207-c-capacity-leased.png`

### 回归

- `scripts/r205_be.py` 38/38 PASS（容量模型、409 硬拒、快照未受影响）
- `scripts/r206_be.py` 25/25 PASS（上行真测、握手、错密钥 503 均正常；C5 按新口径改成 45%）

## 数据与迁移

`app/migrations/112_planet_lease.sql` 新增 7 列：
`lease_ok / lease_at / lease_up_mbps / lease_down_mbps / leased_bytes / lease_free_bytes / lease_error`。
真实库 `C:\Users\Administrator\.ai-workbench\index\metadata.db` 已应用到 **112**（`VERSIONS = 112,111,110`）。

## 踩坑

1. **`app.config` 里只有 `settings.WORKBENCH_WORKSPACE`，没有模块级 `WORKBENCH_WORKSPACE`。**
   第一版 `from app.config import WORKBENCH_WORKSPACE` 直接 `ImportError`，对端 PUT 全 500；
   uvicorn 的 stdout 被重定向到 DEVNULL，错误只在 stderr 日志里，`urllib` 只看到「HTTP 500」。
   教训：写端点引配置一律 `from app.config import settings`。
2. `urllib.error` 没有显式 import 就 `except urllib.error.HTTPError` —— 因为 `import urllib.request`
   会顺带把 `urllib.error` 挂上，能跑，但显式写更稳。
3. 自检里 `lr.json()["effective"]` 在失败分支会 KeyError，把后面的清理断言全带崩；
   已改成失败即 `return`，避免「一个 500 让 15 条断言看不见」。

## 仍然诚实的边界

- **对端仍在本机**：这一轮的租借是在 127.0.0.1 上验证的，证明的是「这条租借协议真的会写盘、真会校验」；
  跨公网时同样成立，但要有一台不在本机的节点（云主机）才有意义，那是下一轮的事。
- **租借只证明「收得下 8 MB」**，不等于它现在真能给你 3.4 GB。所以可用存储同时受
  `min(自报容量, 对端磁盘剩余)` 和 60% 折扣双重约束——宁可保守，也不虚高。
- 没有到期清理任务：云包 `expires_at` 过期只是不再计入，行还在表里。

## 变更文件

- `app/planet_budget.py`：`VERIFIED_UNLEASED=0.45`、`shard_sig()`、`lease_check()`；`effective_sources()` 三档分级 + 剩余空间封顶
- `app/planet_api.py`：`_shard_dir/_shard_path`、`PUT/GET/DELETE /api/planet/shard/{key}`、`POST /api/planet/sources/{id}/lease-check`
- `app/migrations/112_planet_lease.sql`
- `hud/universe.html`：节点行三态标签 + 租借按钮 `leaseCheck()` + `window.__uni.editor.leaseCheck`
- `scripts/r207_be.py`（新）、`scripts/r207_ui.py`（新）、`scripts/r206_be.py`/`r206_ui.py`（口径同步）
