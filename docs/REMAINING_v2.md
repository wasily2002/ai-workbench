# 未完成项（REMAINING_v2）

> 2026-12-19 v3：阶段 B 切片 6 的**本地可验部分**与**切片 4 尾巴**已完成——
> 算力 dispatch→report 全链、世界实时通道 `/ws/world/{id}`（两客户端互见）、
> 2FA 备份码一次性消费与轮换、敏感操作 step-up（改密 / 退款 / 分账）。
> 仍未完成的是"要外部凭据或第二台机器"的那些，列在下方。

按优先级排列，P0 阻塞上线，P1 影响合规完整度，P2 影响体验与规模。
v2 变更：向量检索由 P1 降为 P2（架构师 2026-12-19 确认，纯 FTS5 即为 MVP 基线）。

## P0

- [ ] 真实支付通道联调（`providers/alipay.py`、`providers/wechat.py` 的签名与验签在真实密钥下回归）
- [ ] 真实电子签 / 开票 / 实名 / 登记 / 公证通道（当前为 mock 或未配置即降级，状态见 `GET /api/providers/status`）
- [x] **证据包 PDF 化与公证回执回填** — R202 落地。每个包自带正本 `evidence-pack.pdf`（A4 八节，
      页数/摘要/路径落库）；`POST .../pdf` 重排、`GET .../pdf` 下载、`POST .../notary` 回填回执后**强制重排**；
      正本唯一输入是包内 `manifest.json` + 包摘要，所以「正本与包同源」可自证。
      `snapshot_api` 的旧建包路径已收口到 `compliance_api.create_pack`（不再有两套 manifest）。
      供应商仍是人工回填，未接真实公证/时间戳服务（要凭据）。`docs/R202_REPORT.md`。

## P1

- [ ] 邮件通道（SMTP）与短信验证码（找回密码、监护人验证、举报通知）——站内通知已通，邮件/短信仍需凭据
- [x] 工单 SLA 计时与超时升级（2026-12-19 v4：策略表 / 首响 / 临近提醒去重 / L1–L3 升级 / `ticket_events` 审计 / 后台扫单 / 状态页 SLA 卡）
- [x] SLA 升级的站内通知闭环（2026-12-19 v5：`notifications` 表 / 三类通知 / 去重发信 / 已读接口 / 状态页通知行）
- [x] 值班表 + 升级自动派单（2026-12-19 v6：`oncall_roster` / 三级班次 / 命中自动 assign + `ticket.assigned`）
- [x] 站内通知 90 天保留期清理（2026-12-19 v6：并入 `retention_purge` 每小时循环）
- [x] **分账对账差异自动建单与人工处理台** — R203 落地。`app/settlement.py` 重写：容差 ±0.01，
      差异按幅度分档（urgent≥1000 / high≥100 / 其余 normal）自动建工单（`source='reconcile'`，
      走既有 SLA 计时与值班派单，按**批次**幂等不刷单）；`app/settlement_api.py` 五个接口；
      工作台新增「财务」页处理台（录入通道总额 → 建单 → 四动作处置 → 关单留痕），
      `repost` 单独过 step-up。真实通道账单未对接（要密钥）。`docs/R203_REPORT.md`。
- [x] **未成年人支付拦截接入真实支付前置校验** — R204 落地。`app/minor_pay.py` 把门禁焊进
      `pay.create_topup`（**生成支付串之前**，同一事务内写拦截审计，被拒不留订单）：
      档位 `<8 禁付 / 8–16 单笔50月200 / 16–18 单笔100月400`（env `WB_MINOR_LIMITS` 可覆盖），
      月累计按**账号**汇总、UTC 基线、**退款不回冲额度**；未绑定账号的成员默认放行并记
      `skipped` 审计，`WB_MINOR_STRICT=1` 则拒。`app/minor_api.py` 九个端点 + 设置页
      「未成年人守护」卡片（生日/监护人同意/成员绑定/拦截留痕）。
      实名核验与短信回执仍需外部供应商（真监护人双人确认未做）。`docs/R204_REPORT.md`。

## 已完成（2026-12-19 v3，留档）

- [x] 算力 `dispatch → execute → report` 全链（含 `payload_json` 裸字符串缺陷）
- [x] 世界实时通道 `/ws/world/{world_id}`（join / leave / state，token 与 session 校验）
- [x] 2FA 备份码：签发 8 枚 / 一次性消费 / 轮换作废 / 关闭清空
- [x] 敏感操作二次验证：改密、退款、分账（仅对已开 2FA 的账号强制）
- [x] 串流会话 mock 生命周期与计费幂等（用例补齐）

## P2

- [x] **向量检索（混合召回）** — R201 落地。不走 LanceDB/Qdrant（要额外服务进程，本机 4 GB 内存吃不下），
      改成**进程内 SQLite 存 int8 量化向量 + numpy 矩阵乘**：`app/chunk_index.py`（表 `cvec` + `meta`）、
      FTS 与向量两路 **RRF(k=60)** 融合（`app/search_api.py::hybrid_search`）、每条命中带
      `matched_by=fts|vec|both`，响应带 `mode` 与 `vec{rows,median,query_ms}`。门槛用**对比度**
      不用余弦原值（这族模型 cosine 中位数 0.8+，绝对阈值失效）。索引未建/`WB_CHUNKVEC=0`/
      模型不可用时自动退回纯 FTS，旧调用方零改动。`?mode=fts` 可强制只看字面。
      `docs/R201_REPORT.md`。
- [x] **宇宙页「我的星球」外观与真实尺寸容量预算** — R205 落地。`app/planet_budget.py` + `app/planet_api.py`
      + `migrations/110_planet_capacity.sql`：存储 `N×64B×4/3`、算力 `π·view²/c²×60fps + N/600`、
      带宽 `(30/c)×64B×4s×(1+4访客) + N/600×64B×2%`，三轴各自反解上限取最小值并标 `binding`；
      超能力 `POST /api/planet/spec` 直接 **409 且不落库**；云包沙箱记账（不够就买 → 能力真变大）、
      联邦节点未验证按 35% 计。背面自检 `scripts/r205_be.py` 38/38、`scripts/r205_ui.py` 22/22。
      `docs/R205_REPORT.md`。
- [x] **上行带宽真测 + 联邦节点真握手** — R206 落地。`POST /api/planet/uplink/probe`（本机栈回环灌包 /
      向对端真上传）、`GET /api/planet/attest`（HMAC-SHA256 签名 + nonce + 时间窗）、
      `POST /api/planet/sources/{id}/verify`（四道检查：可达/nonce/时间/签名，过了才 verified=1 并把容量
      换成对端实测值）、`migrations/111_planet_attest.sql`。口径：出口实测 > 声明值，本机栈与回环对端只作上界，
      不冒充公网带宽。`scripts/r206_be.py` 25/25（两真进程跨 HTTP）、`scripts/r206_ui.py` 13/13。
      `docs/R206_REPORT.md`。仍留：要有第二台机器才有真实出口数。
- [x] **联邦节点真租借（写进去 / 读回来 / 哈希一致）** — R207 落地。`PUT/GET/DELETE /api/planet/shard/{key}`
      （HMAC 签名验过才落盘，回 `disk_free_bytes`）、`POST /api/planet/sources/{id}/lease-check?confirm=1&mb=8`
      （分 4 片随机数据真写 → 逐片读回比 sha256 → 删干净）、`migrations/112_planet_lease.sql`。新三档口径：
      未握手 35% / 只握手 45%（原 60%）/ 握手+租借 60%，且可用存储被「对端自己报的磁盘剩余」再封顶。
      `scripts/r207_be.py` 20/20（两真进程）、`scripts/r207_ui.py` 12/12；R205 38/38、R206 25/25 回归通过。
      `docs/R207_REPORT.md`。仍留：租借只证明「收得下 8 MB」，跨公网要有不在本机的节点。
- [x] **宇宙页视觉按真实宇宙重做** — R208 落地。真空黑底（四角亮度 3.5）、离屏银河带（3 万颗星 +
      30 道尘埃带，带区亮度 36.4 对角落 3.5）、1400 颗按星等幂律与光谱色温生成的前场星（仅 1.3% 有星芒）、
      `drawPlanetSphere` 单光源真实成象（受光侧 153 vs 背光侧 10）、环带含卡西尼缝。`scripts/r208_ui.py` 7/7
      （直接读画布像素判定，不只看截图）。`docs/R208_REPORT.md`。仍留：2D 程序化绘制，没有地表贴图/环影/绕射环。
- [x] **星球程序化地表贴图（海陆 / 云层 / 自转 / 环影）** — R209 落地。1024×512 等距柱状贴图，两遍生成：
      第一遍只算 fbm 噪声，按**分位数**定海陆阈值（陆地稳定占 38%）与云量阈值，第二遍铺色；陆地色相向
      植被绿 120° 收敛、海洋随深度压暗、极冠按 `ice` 覆盖；云为独立一层、转得比地表快 13%。`projectSphere`
      按球面逐竖列投影（列宽 1.45 倍重叠消梳齿），加球面环影。`scripts/r209_ui.py` 5/5（横线亮度标准差 7.00
      对渐变 2、2.5 s 自转差 18.52、开环前后网格点亮 65 点）。`docs/R209_REPORT.md`。
      仍留：无真法线光照（山体不投影）、环无厚度、星芒无绕射环、飞船仍是白色三角。
- [x] **星球质感：山体自阴影 / 环缝细化 / 亮星绕射环** — R210 落地。高程场（大陆抬升 + 细节噪声）取
      ±2 px 中心差分与贴图空间光向点积，`f = clamp(1+(shade-0.5)*1.2, 0.55, 1.5)` 只乘陆地；行星环改为
      `1.34→2.44r`、步长 0.008r 的程序化环缝（三层正弦噪声 + 主缝 1.90–1.98 压到 12%）；亮星补 `r*2.6`
      衍射环。`scripts/r210_ui.py` 5/5（贴图 nbr 4.46、受光半球采样网 stdev 42.03、环缝峰谷 42 次）。
      `docs/R210_REPORT.md`。仍留：光向锚在贴图上随自转走（要真解需 three.js 真球体）、飞船仍是白色三角。
- [x] **星空与大气层的光：尘埃云体积 / 晨昏线暖色 / 散射光晕** — R211 落地。`buildNebula()` 用 4 色系 × 260 层小椭圆
      叠出团块、再 `destination-out` 挖 40 处暗尘埃带（cover 0.142、sd 38.57），视差 0.02 + 极慢漂移；
      晨昏线在 `0.50–0.58` 区间叠 `rgba(255,172,112,0.10*atmo)` 暖光；大气外再加 `r*(1.55+atmo*0.25)` 淡光晕。
      `scripts/r211_ui.py` 4/4（晨昏线 R−B +5.18、受光侧光晕 74.6 对背光 52.2）。`docs/R211_REPORT.md`。
      仍留：星云与恒星的遮挡关系未做、飞船仍是白色三角。
- [x] **星球改真三维（离屏 WebGL 球体）** — R212 落地。48×96 经纬网格 + 本色/法线两张贴图，
      着色器按切空间扰动法线、与**固定视空间光源**做漫反射，菲涅耳边缘光 + 晨昏线暖色 + 掠射半影；
      颜色贴图不再烘山体明暗（否则双重压暗），山体起伏只走 `normal`（高程 ±1 px 差分 ×22）。
      `scripts/r212_ui.py` 6/6（受光 89.2 / 夜面 7.0、自转 2.5 s 差 24.64、受光面积占比 0.440→0.440）。
      `docs/R212_REPORT.md`。仍留：行星环还是 2D 椭圆（无厚度、无真遮挡）、飞船仍是白色三角、大气散射分两处未统一。
- [ ] WebRTC 串流（`aiortc`）替代 WebSocket 中继
- [ ] 世界编排器（多 world 传送门、结算/掉落物）
- [ ] Rapier 物理与 LOD 联调、移动端性能预算
- [ ] 多节点 DHT 真实路由与 NAT 穿透
