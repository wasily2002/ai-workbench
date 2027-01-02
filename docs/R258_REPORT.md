# R258 · 门牌号邮件「攒几笔再出块」，Merkle 真的长出了层级

## 一句话结论

`/api/chain/mail/send` 以前**无条件**封块，所以「发三封 → 三块 → 再点出块」必然回 `nothing_to_seal`，
块里永远只有一笔交易，块根就等于那笔摘要本身，Merkle 树退化成一根线。
本轮给发信加了 `seal`（默认 `true`，老行为不变），前端邮件页签加「先攒着，稍后一起出块」勾选；
现在三封一批进同一个块，`/api/chain/block/{h}` 返回的 `merkle_levels` 是**三层**（叶 3 / 归并 2 / 根 1），
3D 里点开方块，上方那棵两两归并的树是真数据算出来的。

## 做了什么

1. **后端**：`app/chain_core.send_mail(..., seal_it=True)`。`seal_it=False` 时只把 `mail_anchor` 押进内存池，
   返回 `{skip_seal: true, pending: N}`；默认仍是发一封即出一块，别的调用方（收件箱页、脚本）不受影响。
   `app/chain_api.py` 的 `POST /api/chain/mail/send` 读 body 里的 `seal`（默认 `true`）并透传。
2. **前端**（`hud/js/chain3d.js` 邮件页签）：
   - 加「先攒着，稍后一起出块（同一块里几笔邮件，Merkle 树才有层级可看）」勾选；
     勾选状态存在 `S.batchMail` 里，**是粘性的**——发完一封 `refreshAll()` 重渲染面板不会把你勾的选项复位。
   - 发信后 toast 改成人话：`已入池（待打包 3 笔）—— 去「链」页签点出块，它们一起进下一块`。
   - 池子里有货时，写信框下方常显一条提示「现在有 N 笔已入池、还没出块」。
3. **测试** `tests/test_r258_batch_seal.py`（3 passed）：`seal_it=False` 不长块、三笔同块且 `merkle_levels` 三层、
   不传参数时仍是「一封一块」（回归护栏）。

## 取证（`D:\wasily-work\ai-workbench\docs\screenshots\`）

| 图 | 内容 |
| --- | --- |
| `r258-a-chain-7.png` | 链长到 #7，`#7 · 3 笔` |
| `r258-b-block7-merkle.png` | 选中 #7：方块上方 3 片叶子 → 归并 → MERKLE 根，右栏「交易数 3」+ 三笔「邮件锚定」 |
| `r258-c-mail-batch.png` | 邮件页签「先攒着」勾选排版（一行内，不压行） |
| `r258-e-mail-pending.png` | 界面连发三封后：`#8 · 2 笔`、待打包 3、三封标「待入块」、提示条出现 |
| `r258-f-chain-after-batch.png` | 点「出块」后：`#9 · 3 笔`、待打包 0、链高度 9 |

## 链上实况（用户库 `D:\ai-workbench-data\index\metadata.db`）

- 高度 9，`head f06a44f2…`，`pending 0`，`sealed_txs 14`，`kinds {addr_register:1, compliance_filing:2, mail_anchor:11}`。
- 多笔块：#7（3 笔邮件）、#8（2 笔）、#9（3 笔）——`merkle_levels` 均 ≥2 层。
- `GET /api/chain/verify` 11 项全过（`hash_chain / prev_link / block_signature / merkle_root / tx_digest / tx_signature / address_state / gov_state`…）。
- 这 8 封是本轮自测件（主题带「自测 / 批出块 / 界面攒批」），**不是伪造业务往来**；内容讲的是摘要重算口径与出块规则。

## 测试

- 本轮新增 `tests/test_r258_batch_seal.py`：**3 passed**。
- 链 / 邮件相关用例一起跑（`-k "chain or r258 or mail"`）：**92 passed**。
- 全量 `pytest -q`：**996 passed / 38 failed**。失败全部落在与本轮无关的历史族
  （`test_fs_edit` `test_fs_ops` 的「授权根目录」环境依赖、`test_evolve*` 规则基线、`test_ai_copilot*`
  的 `needs_confirm`、`test_r7x` 飞行相机 / 宇宙主题、`test_r54/r64/r94` 路由与群聊断言），
  与本次改动文件（`chain_core.py` / `chain_api.py` / `chain3d.js`）没有交集，属既有欠账，未在本轮处理。

## 还没做的（如实）

- `chain_filing.filing_no` / `filing_date` 仍空，合规面板 8/9；真实备案号必须先在属地网信办系统提交后回填。
- 门牌号仍只有 `wasily@wb` 一个；要给第二个人用，得先有他的门牌号（名字由用户定）。
