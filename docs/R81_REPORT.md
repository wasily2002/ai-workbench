# R81 报告：观测准入补齐几何门，语料按 persona 分层（两条都带实测）

> R75 起，论文里「见到就存在」一直只有一半代码：R65 做了**数据准入**（没链就只回答存在），但没有**几何可见**——只要链通，哪怕目标在身后、在山那边、在墙后面，也照样把描述发过去。R81 把这一半补上，并把 R79/R80 反复被「报告自己写进了评测数值」反噬的问题，从「靠自律」改成「靠结构」。

## 1 自检：三处还没到「可商用」的地方

| # | 问题 | 现状 |
|---|---|---|
| 1 | 观测只有授权、没有可见性 | 链一通就发描述，视锥/遮挡/距离一概不看；`E6 存在性契约` 在论文里仍是「登记未执行」 |
| 2 | 凭证没有时效、没有第三方验证入口 | 拿到一份凭证可以永久转发；`proof` 只签不验，外部无法离线确认 |
| 3 | 语料里 582 段是「系统对自己的记录」 | 报告 447 段 + 论文 135 段与产品文档同池竞争 top1；评测的 6 条正确里有 5 条来自报告/论文，用户看不出这是研究记录还是产品说明 |

## 2 做了什么

**2.1 `app/visibility.py`（新，几何门）。** 纯函数、无引擎依赖、全部米制：

- `Camera(pos, yaw, pitch, fov_h, near, far)`，也接受 `look` 朝向向量（省掉调用方算角度）；
- `box_from(state)`：`pose` 是**底面中心**（与 3D 端 `surfaceHeight()` 同口径）+ `size{w,h,d}`；**缺 pose 就判不可见**，不凭空造坐标；
- `in_frustum`：先球体夹角粗筛，再做近/远平面 + 左右/上下半宽的三轴分离裁剪；
- `occluded`：线段–AABB slab 相交，先按「比目标还远就丢」粗筛，再 `t ∈ (0.999)` 才算挡住；
- `check()` 返回 `{visible, reason, distance}`，reason 取值 `in_view | out_of_frustum | occluded | too_far | no_pose | no_camera`，**永不抛异常**。

**2.2 `entity.observe()` 变成两道门。** 数据准入（public / owner / 有链）通过后，若调用方给了 `camera`，再跑几何门；几何不过 → `403 not_in_view:<reason>` 并写 `entity_observations`（被拒也留痕）。不给相机时行为与 R65 完全一致——旧调用方不破。

**2.3 凭证有时效、可离线验。** 返回体新增 `world_id / issued_at / expires_at`（默认 60 s，可按次传 `ttl`），摘要覆盖全部字段；新增 `verify_receipt()`：

- 摘要自洽（改一个字节就 `digest_mismatch`）；
- ECDSA P-256 验签（`node_identity.verify_event`）；
- 过期即 `expired`。

新端点：`POST /api/entity/{did}/observe`（带 `camera`/`occluders`/`ttl`）、`POST /api/entity/verify-receipt`（**不需要登录**，第三方可验）、`GET /api/entity/node-key`（只给公钥 JWK）。

**2.4 语料 persona 分层（`app/cognition.py`）。**

- `persona_of(path)` → `paper`（论文）/ `report`（轮次报告）/ `product`（其余对外资料）；
- `doc_lookup` 先扫 product；product 最高分 < `PERSONA_FALLBACK=0.55` 时才把 report/paper 并进来；product 同分加 `PERSONA_BONUS=0.05`；
- 每条命中带 `persona` 字段，前端可以据此标注「这是研究记录」；
- 语料分布（实测）：**product 4425 段、report 447 段、paper 135 段**。

**2.5 界面（`hud/entity.html`）。** 观察台加：相机（x/y/z/朝向/FOV）+「启用几何门控」开关 + 几何结论行 + 「验证凭证」按钮。成功时显示 `几何：可见（in_view）· 距离 12.03 m` 与「凭证 59s 后失效」；被拒时给出可读解释而不是裸错误码。

## 3 实测

**3.1 几何门的拒绝分布（14 条守卫测试覆盖）。**

| 场景 | 结果 |
|---|---|
| 目标在正前方 10 m | `in_view` |
| 目标在身后 10 m | `out_of_frustum` |
| 目标 6 km 外（远平面 5 km） | `too_far` |
| 目标在 60° 半视场外（距离 10 m、偏 60°） | `out_of_frustum` |
| 3 m 高墙挡在中间 | `occluded`；绕到侧面 → `in_view` |
| 只有 1 m 高的矮墙、目标悬在 4 m | `in_view`（矮墙挡不到高处） |
| 目标没有 `pose` | `no_pose`（宁可判不可见） |
| 不给相机 | `no_camera`（R65 行为不变） |

**3.2 性能（本机，2000 次取样）。**

| 路径 | 单次耗时 |
|---|---|
| 直接传 state 字典（51 个覆盖体） | **205 μs** |
| 预建 `Box`（50 个遮挡物全在视线上，最坏情况） | **59 μs** |
| `box_from` 单次 | 2.5 μs |

结论：进每帧剔除要预建 Box；59 μs 对单实体剔除够用，但 N 个实体要由调用方先做广相（视锥外先排掉），这里不做 N² 的事。

**3.3 凭证。** 篡改 `state` 里多塞一个字段 → `digest_mismatch`；TTL=1 且手工改 `expires_at` → 先撞 `digest_mismatch`（改了就废，这本身是对的）；正常凭证第三方验证 → `ok=true, expires_in≈59`。

**3.4 persona 分层对检索的影响（16 正样本 + 3 域外）。**

| 口径 | hit@1 | 域外误命中 | p50 | top1 来源 |
|---|---|---|---|---|
| flat（R80 基线，不分层） | 6/16 | 0/3 | 13.6 ms | report 4 / product 1 / paper 1 |
| product-only（最严格） | 2/16 | 0/3 | 13.6 ms | product 3 |
| **product-first（默认）** | **6/16** | **0/3** | 16.1 ms | report 4 / product 1 / paper 1 |

关键事实要说清楚：**6 条正确里 4 条来自报告、1 条来自论文**。这不是分层失败，而是说明这套评测集问的多数是「系统内部机制」，答案天然在报告里。分层的价值不在提高命中率，而在：产品语料同分优先、研究记录必须被标出来、并且随时可以一键切成只查产品（`personas=("product",)`）。

## 4 守卫测试

`tests/test_r81_presence.py`（14 条）：8 条几何纯函数（含矮墙不挡高处、绕侧解遮挡、远平面、身后对称、无 pose、无相机）、1 条吞吐守卫（最坏情况 1000 次 < 60 ms）、5 条集成（有链但视锥外 403、可见时拿到带签凭证并能被 `verify-receipt` 验过、篡改被拒、过期被拒、无链时几何看得见也拒）。

## 5 回归

- 认知 + 意识体：`test_r65_entity` / `test_r76_cognition` / `test_r77_external_memory` / `test_r78_rerank` / `test_r79_eval_isolation` / `test_r80_sem_index` / `test_r81_presence` 合计 **69 passed**（R65 的 15 条在本轮改动后仍全绿，说明观察返回体只是**增字段**、老断言不破）。
- 服务侧：`/api/health` 200；`/api/entity/{did}/observe` 带相机 → 200 且 `geo.reason=in_view`；`/api/entity/verify-receipt` → `ok=true`。
- 界面：CDP 真渲染截图两张（`docs/screenshots/r81-presence-gate.png` 可见通过、`r81-presence-denied.png` 视锥外被拒）。

## 6 论文

升到 **v1.6**：新增 §6.6「观测准入的两道门与可离线验证的凭证（R81 实测）」，原 §6.6（登记未执行）顺延 §6.7，并把 E6 从「登记未执行」改成「已实现最小闭环」。摘要与 §9 同步。

## 7 下一轮建议（R82）

1. **把几何门接进 3D 端剔除**：`universe3d.html` 每帧已经有相机，把 `visibility.check` 的预建 Box 路径接上去，让「视锥外不发描述」在真实渲染里生效，并统计每帧剔除耗时。
2. **换检索专用编码器**（bge-small-zh / gte-small 量级）：R80 的索引与模型绑定，重编一次即可替换；这是唯一有希望改变「语义层净收益为零」的变量。
3. **来源信誉分层与撤回级联**：凭证已经可验、有时效，下一步要能回答「这份描述的源头是谁、它被撤回过吗」。
4. **跨节点链交换**：现在 `entity.observe` 仍是单节点授权；星球互联需要一个最小的 A→B→C 凭证转发协议（B 拿 A 的凭证给 C 看，C 能验到 A 的公钥）。
5. **认知芯片铺到群聊与室内面板**，并把 `persona` 标签显示在 chip 上（「来源：研究记录」）。
