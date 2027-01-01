# R229 报告：联盟链两个真节点互联（追块成真、分叉不重组）

一句话：**链从「一个节点 + 一句多节点口号」变成「两个独立进程互相同步」**。两个 uvicorn 实例、两套 workspace、两把节点密钥，互相显式加入后能各自出块、互相同步、各自整链校验通过；出现同高不同块时明确报分叉并**拒绝重组**。3D 链页新增「节点」页签：链上方长出每个节点的球，一根线连到链头，颜色直接表示是否与链头一致。

## 一、为什么不做自动发现

链在中国大陆的合规口径是：**谁在链上、谁能出块必须可查**（《区块链信息服务管理规定》第 4、8、11 条）。所以：

- 不做公网广播、不做自动发现、不做匿名加入；
- 一个节点只有被**显式加入**（`POST /api/chain/peer/add`，读对端 `node/info` 拿到 `node_id` + 公钥）才算联盟成员，名单落 `chain_peers` 表；
- 对端公钥第一次加入时记下（TOFU），之后一直用它验签，本机不认识任何没登记过的公钥。

## 二、后端

**迁移 115**：`chain_peers(peer_id, url, name, pubkey, role, height, head_hash, added_at, last_seen, note)`

**`app/chain_core.py`**

| 新增 | 作用 |
|---|---|
| `merged_pubmap(conn)` | 验签公钥表 = `chain_nodes`（本机/已上链节点）∪ `chain_peers`（已显式加入的对端） |
| `node_info(conn)` | 本节点自述：`node_id` / `pubkey` / 高度 / 链头 / 待打包 / 对端数 |
| `peer_list / peer_register / peer_touch / peer_remove` | 联盟名单的增删查与高度戳 |
| `peer_fork_report(conn, rows)` | 分叉体检：同高同链头 = `agree`，同高不同链头 = `conflict` |

改了两处判定：
- `import_blocks` 验签改用 `merged_pubmap`（否则对端块永远「未知 proposer」）；
- `import_blocks` 遇到**同高不同块**从「skipped」改成 `rejected: fork_conflict`，并把本地/对端哈希前缀一起报出来；
- `verify_chain` 也用 `merged_pubmap`，所以「对端块签名」这一项是真验的。

**`app/chain_api.py`** 新接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/chain/node/info` | 本节点自述（对端加我们时读这个） |
| GET | `/api/chain/peers` | 名单 + 分叉体检；每次读都顺手问对端 `node/info`（3 s 超时），拿最新高度 |
| POST | `/api/chain/peer/add` | `{url, peer_token?, self_url?}`：读对端 info 登记，再带对端 token 做**双向登记** |
| POST | `/api/chain/peer/remove` | 移除对端（写审计 `peer_leave`） |
| POST | `/api/chain/sync` | `{peer_id?, push?}`：向对端拉 `export?from=本地高+1` 并 `import_blocks`；`push=true` 时再把自己多出来的块推给对端 |

同步只做「接得上就接」：prev 链接、块头哈希、Merkle 根、块签名四道全过才落库。

## 三、3D 与页面

- `hud/chain3d.html`：页签加「节点」。
- `hud/js/chain3d.js`：新增 `gNodes` 层 + `rebuildNodes()`：每个节点一个二十面体，从链头拉一根线过去；本机蓝色、对端与链头一致绿色、不一致琥珀；节点标签写「名称 · #高度」。链页也补了一行「联盟对端」计数。
- 新页签「节点」：本节点 ID / 链头 / **对端一致性（同高同链头｜有分叉）** / 加入方式 / 对端列表（高度与领先落后）/ 加入对端 URL + 对端 token 输入 / 加入、双向同步、同步并推送、移除对端按钮 / 同步规则的说明。

## 四、取证（`scripts/r229_federation.py`，12 项）

两实例：A=`127.0.0.1:8039`（`D:\wbshots\r2291`），B=`127.0.0.1:8040`（`D:\wbshots\r2292`）。

| # | 判据 | 实测 |
|---|---|---|
| 1 | 两个独立节点 | `self-d70f08202e93` vs `self-8a44ab65635d`，公钥不同 |
| 2 | A 显式加入 B（带公钥） | 200，peer=`self-8a44ab65…` |
| 3 | 双向登记 | B 的对端 = `['self-d70f08202e93']` |
| 4 | B 追到 A 的 #1 | A #1 `4a29fe768f9b` / B #1 `4a29fe768f9b` |
| 5 | 反向也通（B 出块，A 追） | A #2 `ddce7640b7d5` / B 同 |
| 6 | 对端块签名用 peer 公钥验过 | 两边 `verify.ok=True` |
| 7 | 同高不同块 → 报分叉 | `#3 conflict=['self-8a44ab65635d']` |
| 8 | 硬塞对端块 → `fork_conflict`，本地头不变 | `rejected=['fork_conflict']`，A 仍 #3 |
| 9 | 代币/资产类仍直接拒 | 400 `unknown_kind` |
| 10 | 合规口径不变 | 「数据境内存储 / 不涉代币」仍 ok，细节写出联盟对端数（备案号未回填，基线 8/9） |
| 11 | 节点页 + 3D 标记 | 3D 标记 6 个（2 节点 × 球/线/标签），对端 1 个 |
| 12 | 全程无 JS 报错 | `[]` |

截图：`docs/screenshots/r229-a-chain-with-nodes.png`（链页 + 节点球）、`r229-b-nodes-tab.png`（节点页：高度 3、对端 1、`有分叉`）；明细 `r229-selftest.txt`。

## 五、踩到的两个坑

1. **门牌号不能用 `/api/chain/tx` 提交**：会回 400 `use_dedicated_endpoint`（门牌号要先规范化 + 查重，必须走 `/api/chain/address/register`）。第一次脚本用裸交易建门牌号，整条链停在 0 高，后面五条全跟着 FAIL。
2. **分叉体检差点是「旧值体检」**：`chain_peers.height` 只在同步时戳一次，A 刚出完自己的 #3 时对端记录还是 #2，`peer_fork_report` 自然看不出同高冲突。改成 `GET /api/chain/peers` 每次顺手问对端 `node/info` 后再算，才真的能一眼看到分叉。
3. 取证脚本要等 `WBCHAIN.ready`：首屏 `refreshAll()` 结束时会 `setTab('chain')`，脚本过早切到「节点」页签会被它覆盖回去，读到的还是链页。

## 六、结论与下一步

- 交付：两节点真实互联（加入/追块/推送/双向登记）、分叉识别与拒绝重组、3D 节点层、节点页操作台；12/12 取证通过。
- 仍留（下一轮候选）：出块权（proposer 轮转/白名单）仍是「谁点谁出」，没有共识轮转；对端公钥只做 TOFU，没有证书链；跨机（非本机回环）部署要走 HTTPS + 备案域名；R225 遗留的门牌号自有域名后缀与密钥导出迁移仍未做。
