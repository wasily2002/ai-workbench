# P0–P7 路线图与完成度（R200 核查结论）

一句话回答「继续完善是不是至少要做到 p7」：**是，P1–P7 就是这套工作台的交付主线，做到 P7 = 主线收口。**
而且到目前为止 **P1–P7 已经全部有实现 + 有文档 + 有可复跑的验收**；剩下的是 P7 里的两个已知边界
（`.xls` 老格式、图片 OCR 缺二进制），不属于「没做」，属于「有条件地降级」。

> 注意 `docs/REMAINING_v2.md` 是 2026-12-19 的另一套编号（P0 真实支付 / P1 邮件短信 / P2 向量检索…），
> 和这里的 P0–P7 不是同一套。看 P 级请看本文件。

## 阶段总表

| 阶段 | 主题 | 落地物（代码 / 接口） | 文档 | 回执 |
|---|---|---|---|---|
| P0 | 本地私库骨架：采集 → 索引 → 检索 → 带引用问答 | `app/indexer.py`、`app/parsers.py`、`chunks`/`chunks_fts`、`/api/search`（R201 起含分块向量混合召回 `app/chunk_index.py`） | `PROJECT_MASTER.md`、`R201_REPORT.md` | `RECEIPT_1_8.md`、`RECEIPT_2_0.md` |
| P0-合规 | 证据包 PDF 正本 + 公证回执回填（R202） | `app/pack_pdf.py`、`compliance_api` 的 `/packs/{id}/pdf`、`/packs/{id}/notary`、`migrations/107_pack_pdf.sql` | `R202_REPORT.md` | `scripts/r202_be.py`（16/16）、`scripts/r202_ui.py`（8/8） |
| P1-财务 | 分账对账差异自动建单 + 人工处理台（R203） | `app/settlement.py`、`app/settlement_api.py`、`migrations/108_settlement_recon.sql`、工作台「财务」页 | `R203_REPORT.md` | `scripts/r203_be.py`（25/25）、`scripts/r203_ui.py`（10/10） |
| P1-邮箱 | 设置页补齐 + 邮箱驱动对话：`mail_convs`/`mail_conv_msgs` 只存索引、正文永远指向 `mail_msgs`；`app/mail_driver.py` 归集（幂等）/判定（默认只认主题 `[WB]`，白名单为空即全拒）/`ai_reply`（真 SMTP 发出 + 落「已发送」，发失败也留痕）/`run_once`（只回「最后一封是来信」）/`sweep`（`interval_sec` 节流，后台第 9 个任务）；接口 `app/mail_driver_api.py`（静态段必须先于 `{conv_id}` 注册）；新页 `hud/mailchat.html` + 导航「沟通」组；设置页「邮件账号」可增删检测收信、「外观」加落点 `ui.prefs.landing`、新增「邮箱驱动对话」卡；修 CSS 属性选择器吃不到 `width:100%` 的输入框裁切 |
| P1-守护 | 未成年人支付前置拦截（R204） | `app/minor_pay.py`、`app/minor_api.py`、`pay.create_topup` 前置门禁、`migrations/109_minor_pay.sql`、设置页「未成年人守护」 | `R204_REPORT.md` | `scripts/r204_be.py`（25/25）、`scripts/r204_ui.py`（14/14） |
| P2-星球 | 「我的星球」外观与真实尺寸容量预算（R205） | `app/planet_budget.py`、`app/planet_api.py`（9 端点）、`migrations/110_planet_capacity.sql`、`hud/universe.html` 右栏编辑器 | `R205_REPORT.md` | `scripts/r205_be.py`（38/38）、`scripts/r205_ui.py`（22/22） |
| P2-联邦 | 上行带宽真测 + 联邦节点真握手（R206） | `planet_budget.probe_uplink_* / verify_node / attest_answer`、`/api/planet/attest`、`/api/planet/uplink/probe`、`/sources/{id}/verify`、`migrations/111_planet_attest.sql` | `R206_REPORT.md` | `scripts/r206_be.py`（25/25，双进程跨 HTTP）、`scripts/r206_ui.py`（13/13） |
| P2-联邦 | 节点真租借：写进去 / 读回来 / sha256 一致（R207） | `planet_budget.lease_check / shard_sig / VERIFIED_UNLEASED`、`/api/planet/shard/{key}`（PUT/GET/DELETE）、`/sources/{id}/lease-check`、`migrations/112_planet_lease.sql` | `R207_REPORT.md` | `scripts/r207_be.py`（20/20，双进程）、`scripts/r207_ui.py`（12/12） |
| P2-视觉 | 宇宙页按真实宇宙重做：真空黑底 + 银河带 + 星等色温 + 星球明暗界线（R208） | `hud/universe.html`：`buildMilkyWay / pickSpectrum / drawPlanetSphere / planetPalette / hexA / drawBackground` | `R208_REPORT.md` | `scripts/r208_ui.py`（7/7，读画布像素判定） |
| P2-视觉 | 星球从「一圈渐变」升级为程序化地表贴图：海陆 + 云层 + 自转 + 球面环影（R209） | `hud/universe.html`：`planetTexture / projectSphere / hslToRgb / hash01 / noise2 / fbm2 / PLANET_TEX`，`__uni.texStats()` | `R209_REPORT.md` | `scripts/r209_ui.py`（5/5：贴图标准差 7.00、自转 18.52、开环点亮 65 点） |
| P2-视觉 | 星球质感补全：山体自阴影 + 程序化环缝 + 亮星绕射环（R210） | `hud/universe.html`：`planetTexture` 内 `hAt` 坡度光照、`drawPlanetSphere` ⑧ 环缝、`drawStars` 衍射环 | `R210_REPORT.md` | `scripts/r210_ui.py`（5/5：nbr 4.46、采样网 stdev 42.03、环缝峰谷 42 次） |
| P2-视觉 | 星空与大气层的光：尘埃云体积 + 晨昏线暖色 + 散射光晕（R211） | `hud/universe.html`：`buildNebula / nebCanvas`、`drawPlanetSphere` ①b/④b | `R211_REPORT.md` | `scripts/r211_ui.py`（4/4：尘埃 sd 38.57、晨昏线 R−B +5.18、光晕 74.6 对 52.2） |
| P2-视觉 | 星球改离屏 WebGL 真球体：真法线 + 光向固定在视空间（R212） | `hud/universe.html`：`initGL3D / renderPlanetGL / glTex / GL3D`、`planetTexture` 新增 `normal` | `R212_REPORT.md` | `scripts/r212_ui.py`（6/6：受光 89.2 / 夜面 7.0、受光占比 0.440→0.440、`__uni.glInfo()`） |
| P2-视觉 | 行星环并进同一 GL 程序：真环面 + 球遮挡 + 真交点环影 + 云进着色器（R213） | `hud/universe.html`：`RING_VS / RING_FS`、`initGL3D` 里第二个 program 与环面缓冲、`renderPlanetGL` 先球后环、`GL_FS` 环影分支与 `uCloud` | `R213_REPORT.md` | `scripts/r213_ui.py`（7/7：环竖向 P90 0.40r、横向 2.20r、环影 −67.8、球内下半 26.2→88.1） |
| P2-视觉 | 前景星际尘埃层：垫在银盘之上、近景亮星之下，产生消光与红化（R214） | `hud/universe.html`：`buildDust / dustAt / drawStarPass`、`drawBackground` 三段顺序（远景星→尘埃 multiply→近景星）、`stars[].near`、`__uni.dustStats / dustProbe / setDust / freezeTwinkle` | `R214_REPORT.md` | `scripts/r214_ui.py`（8/8：覆盖 0.246、厚尘区亮度比 0.635、无尘区差 0.67、B/R 1.063→0.788、近景星 0.997） |
| P2-视觉 | 星团结构：球状（老年红星群、核心陡密、糊成亮核）+ 疏散（年轻蓝星群、松散）（R215） | `hud/universe.html`：`buildClusters / drawClusterHaze`、`stars[].cl/dx/dy`、`__uni.clusterStats / clusterColorProbe / setClusterHaze` | `R215_REPORT.md` | `scripts/r215_ui.py`（8/8：核心/外圈 2.80、核心/场星 53×、B/R 0.897 vs 1.480、横移后 R 不变） |
| P2-视觉 | 星云前后分层：前层气体对远景星做遮蔽（multiply）+ 发射（screen），近景亮星仍在前（R216） | `hud/universe.html`：`nebAlpha / nebAt / nebXf`、`drawBackground` 五段顺序、`__uni.nebProbe / setNebFront / setScan` | `R216_REPORT.md` | `scripts/r216_ui.py`（8/8：云里 0.955 vs 云外 1.000、背景 1.182、空白 1.137、近景 1.001） |
| P2-视觉 | 环的背光散射与颜色分层：前向散射（冲日增亮）+ 内圈冰屑蓝白 / 外圈混尘埃暖灰（R217） | `hud/universe.html`：`RING_FS` 的 `uDust / uView / uSurge`、`fm = smoothstep(1.30,2.45,rr)`、`surge = uSurge·0.62·ph^2.5`、`rloc.dust/view/surge`、`__uni.setRingBack / ringProbe / ringSample` | `R217_REPORT.md` | `scripts/r217_ui.py`（6/6：内圈 B/R 1.118 vs 外圈 0.859、卡西尼缝 0.0 对 126/132、开/关 1.159 与 1.139 两次一致） |
| P2-视觉 | 大气散射统一：GL 与 2D 共用一条公式（rim/晨昏线/球外 haze），大气色跟行星调色板（R219） | `hud/universe.html`：`ATMO_RIM_POW / ATMO_HAZE_K / SUN_V / atmoRim / atmoHaze / paintAtmo2D`、`GL_FS` 的 `uAtmoAmt / uAtmoOnly` + 解析法线、`__uni.atmoProfile / atmoRim / atmoHaze / atmoDebug / atmoScan / setForce2D / setAtmoOnly / setSpinLock` | `R219_REPORT.md` | `scripts/r219_ui.py`（7/7：Pearson 左 1.0000 / 右 0.9997、跨阈值 5.6%、暗侧仅 ~20/255 阈值放宽到 0.88） |
| P2-视觉 | 球体地形自阴影：山体挡住身后地面，影长随光照角度变（R223） | `hud/universe.html`：`planetTexture` 的 `height` 贴图与 `heightMeta`、`GL_FS.terrainShadow`、`uHeight / uShadowOn / uShadowOnly / uShadowK`、`__uni.setShadow / setShadowOnly / setShadowK / heightStats / glShadow` | `R223_REPORT.md` | `scripts/r223_ui.py`（7/7：影覆盖 7.9%→13.8%→0.00%、开影亮度 −3.5%） |
| P2-视觉 | 恒星钉在世界坐标：相机绕星球转，昼夜相位跟着变，整片夜大陆可看（R222） | `hud/universe.html`：`SUN_BASE / sunOrbit / sunVec / sunV / sunScreen / setSunOrbit`、`renderPlanetGL` 的 `L` 与环 `uLight`、右键拖拽与 `[ ]`、`__uni.setSunOrbit / sunInfo / glDisc / discStats` | `R222_REPORT.md` | `scripts/r222_ui.py`（9/9：亮像素 27.4%→1.1%、暖色占比 1.17%→4.72%、零回归偏差 0.0000） |
| P3-工作台 | 一切都在工作台里显示：外链/新窗口目标/`window.open` 不再弹浏览器，统一工作台浮窗，无地址栏；浮窗内页面进嵌入模式（R221） | `hud/nav.js`：`EMBEDDED` / `loadWin()` 注入 / `build()` 顶部嵌入分支；`hud/win.js`：`openUrl / absUrl / titleFor` + capture 阶段 click 接管 + `window.open` 垫片 + `.fb` 去 URL | `R221_REPORT.md` | `scripts/r221_ui.py`（8/8：浏览器页数 1→1、无地址栏、嵌入页无 #hudNav） |
| P2-视觉 | 夜侧城市灯光：灯光只长陆地/贴海岸线/极冠归零，云挡 72%，只在背光侧叠加（R220） | `hud/universe.html`：`planetTexture` 的 `liA / lScale / 1/4 软化 / 陆地掩膜 / lightsMeta`、`GL_FS` 的 `uLights / uNight`、`__uni.setNightLights / lightsStats / nightProbe / discDump` | `R220_REPORT.md` | `scripts/r220_ui.py`（6/6：逐像素 A/B 抬升 50.8 级、海面 10.9%、白天侧 1.17 级、R/B 1.57） |
| P3-操控 | 飞船左右转向修正：`A/←` 给正角速度（h 增大 = 机头左偏），雷达箭头 `rotate(π−h)` 才指船头（R224） | `hud/universe3d.html`：`stepPhysics` 的 `targetTurn` 符号与注释、`drawRadar` 的箭头旋转 | `R224_REPORT.md` | `scripts/r224_ui.py`（7/7：A Δh +1.02、船头投影 −178.5px；D Δh −2.06、+175.5px；雷达箭头四卡点 下/右/上/左 全对、点积 +0.99） |
| P2-视觉 | 环的颗粒感与环缝：上千条细环（频率由屏幕像素反推）+ 恩克/基勒缝，球面环影同口径（R218） | `hud/universe.html`：`RING_FS` 的 `ringlets / uDetail / vAng`、`GL_FS` 的 `uRingDetail`、`renderPlanetGL` 的 `rdet`、`__uni.ringDetail / setRingDetail / ringScan` | `R218_REPORT.md` | `scripts/r218_ui.py`（9/9：高频起伏 18.30 vs 10.16、恩克 0 对 74、基勒 3 对 163、20px 时 detail=0） |
| P1 | 插件规范 + 运行时 + 内置插件 + 管理页 | `app/plugins.py`、`plugin_installs`、`/hud/plugins.html` | `PLUGIN_SPEC.md`、`VERIFIED_PLUGINS.md` | `RECEIPT_5_0.md` |
| P2 | 插件沙箱 · 模板 · 校验 CLI · CI | `app/skill_sandbox.py`、`scripts/plugin_*`、CI | `PLUGIN_SPEC.md` | `RECEIPT_P2.md` |
| P3 | ViewMode 抽象（FPS / 第三人称 / 俯视 / WebXR） | `hud/universe3d.html` 的 viewmode 层 | `UNIVERSE_3D.md`、`WORLD_3D.md` | `RECEIPT_P3.md` |
| P4 | 去中心化插件市场（清单分发 + 签名） | 市场页、清单校验 | `PLUGIN_SPEC.md` | `RECEIPT_P4.md` |
| P5 | 开源社区（技能/插件共享口径） | 分享链路、`skill_ext` | `VERIFIED_PLUGINS.md` | `RECEIPT_P5.md` |
| P6 | 身份与空间：DID 免密登录，身份=本机密钥 | `app/auth.py`、`app/tenant.py`、`/api/auth/*` | `IDENTITY_P6.md` | 见该文档 |
| P7-1 | 文件查看器：六种渲染模式 + 缺插件自动装 | `app/viewer.py`、`app/viewer_client.js`、`app/viewer_api.py`、`/api/files/{id}/raw|text|view-plan|view|sheet` | `FILE_VIEWER.md` | R200（本轮补 `.xlsx` 真解析） |
| P7-2 | AI 文件整理：建议 / 勾选 / 可逆执行 | `app/ai_organize.py`、`app/ai_organize_api.py`、`tests/test_organize.py`、`/api/ai/organize/*` | `AI_ORGANIZE.md` | R200（本轮补对话入口） |

| P2-合规 | 门牌号 + 区块链存证：`name@wb` 当世界地址，登记/撤销/邮件摘要入链，链只存摘要不存正文，6 类登记交易无代币无挖矿，合规 9 项由代码事实推出（R225） | `app/chain_core.py`、`app/chain_api.py`、`app/migrations/113_chain_mailbox.sql`、`hud/chain3d.html`、`hud/js/chain3d.js`、`/api/chain/*` | `R225_REPORT.md` | `scripts/r225_chain.py`（22/22）+ `tests/test_chain_core.py`（6 passed） |

| P3-操控 | 跟船机位追尾跟转：机位方位追 `h+π`（最小角差 + 指数趋近，tau 0.35 s），船头恒朝屏幕上方；机身按 turn 侧倾 ±17°（euler `YXZ`）；拖拽释放自由视角、`H` 接管（R226） | `hud/universe3d.html`：`camFollow`、`updateCamera` 的追尾段、`stepPhysics` 后的 `shipGroup.rotation.z`、`pointerdown` 释放、`__uni3d.setCamFollow / camFollowState` | `R226_REPORT.md` | `scripts/r226_cam.py`（14/14：ΔcamYaw 1.530 vs Δh 1.551、船头 x −6.6px / 旧行为 −457px、roll −16°、拖拽释放后不被抢回） |

| P3-世界 | 宇宙页不再有对抗玩法，游戏只建在自己的世界里：删敌方单位/开火/雷达红点/击落任务/`kill` 统计，`X` 键改 `G` 进「我的游戏」；游戏表挂 `world_id`+`owner_id` 按世界隔离，模板只有「星尘收集」，战争词名直接 `war_not_allowed`，排行榜按每人最好一局（R227） | `hud/universe3d.html`（删 `spawnEnemies`/`fire`/敌人分支）、`app/migrations/114_world_games.sql`、`app/games.py`、`app/games_api.py`、`hud/games.html`、`hud/nav.js`、`hud/planet.html` | `R227_REPORT.md` | `scripts/r227_games.py`（19/19：残留词 `[]`、按 X 前后 stats 一致、A/B 世界 1/0、他人删 403、越界分 400、点开始非背景像素 4.7%） |

| P3-世界 | 游戏回到世界里：引擎抽到 `hud/js/stardust.js`（`WBStardust`，单点维护、只在开局时吃键并走捕获阶段拦截），星球页「本世界游戏」改成屏幕居中弹层里直接玩，结算写同一份排行榜（R228） | `hud/js/stardust.js`、`hud/games.html`（删内联 physics/draw）、`hud/planet.html`（`#gmodal` + `__wbgame`）、`?token=` 落 localStorage | `R228_REPORT.md` | `scripts/r228_game_in_world.py`（13/13：弹层 1120×740 居中、按 WASD 星球坐标不变 `0,46`、弹层内结算 plays 2→3、关闭后 WASD 交回角色） |

| P2-合规 | 联盟链两节点真实互联：`chain_peers` 显式加入（读对端 node/info + 双向登记）、追块/推送同步、同高不同块记 `fork_conflict` 不重组；验签公钥表 = 本机节点 ∪ 已加入对端；3D 链页长出节点球与连线（R229） | `app/migrations/115_chain_peers.sql`、`app/chain_core.py`（`merged_pubmap`/`node_info`/`peer_*`/`peer_fork_report`）、`app/chain_api.py`（`/api/chain/node/info`、`/api/chain/peers`、`peer/add|remove`、`/api/chain/sync`）、`hud/js/chain3d.js`（`gNodes` + 节点页签） | `R229_REPORT.md` | `scripts/r229_federation.py`（12/12：两节点同高同头、`#3 conflict=[对端]`、硬塞对端块 `fork_conflict`、代币类仍 400、3D 标记 6 个） |
| P2-合规 | 联盟链出块权轮转：验证者名单按 `node_id` 字典序轮转出块，非轮次只排队不抢块（状态表回滚到上链前）、落后先同步（409 `out_of_sync`）；3D 链页「出块轮次」一栏与 disabled 出块按钮、节点页验证者排期（R230） | `app/chain_core.py`（`seal()` 轮次闸、`validators`/`proposer_schedule`/`turn_info`、`register_address`/`revoke_address` 排队回滚）、`app/chain_api.py`（`/api/chain/validators` 多返 `behind/sync_needed`、seal 403/409）、`hud/js/chain3d.js`（`S.turn` + 轮次行 + 验证者段） | `R230_REPORT.md` | `scripts/r230_rotation.py`（20/20：两端名单与轮次一致、非轮次排队且状态表不脏、五块 proposer 严格交替、两端 verify 通过、按钮禁用态） |
| P2-合规 | 联盟链角色分工：验证者 `validator` / 观察者 `observer`，观察者只同步不出块且不入验证者名单，登记交易排队；名单变更生效点 `#head+1` 写进页面；角色自报只作登记依据、不一致显式标 `role_mismatch`（R231） | `app/chain_core.py`（`self_role`/`set_self_role`/`validators` 角色取舍/`peer_set_role`/`seal` 的 `not_a_validator`/`turn_info.effective_from`）、`app/chain_api.py`（`/api/chain/node/role`、`/api/chain/peer/role`、peers 的 `peer_role`/`role_mismatch`）、`hud/js/chain3d.js`（节点页角色与按钮） | `R231_REPORT.md` | `scripts/r231_roles.py`（23/23：观察者不入名单/不出块/排队不脏库、`role_mismatch`、升级后 n=3 与生效点一致、三节点轮转、排队交易上链） |
| P2-合规 | 联盟链治理：改验证者名单走链上提案 + 过半投票 + 到生效高度自动落地；提案 payload 写死 quorum 使各节点算出同一通过高度；多节点下直接改名单一律 409 `use_governance`；verify 新增 `gov_state` 链上重放比对（R232） | `app/migrations/116_chain_gov.sql`、`app/chain_core.py`（`_gov_quorum`/`_gov_recount`/`gov_apply_due`/`gov_list`/`gov_propose`/`gov_vote`/`_replay_gov`/`_gov_status_norm`、`_apply_effect` 两分支、`seal`/`import_blocks` 调 `gov_apply_due`）、`app/chain_api.py`（`/api/chain/gov`、`/gov/propose`、`/gov/vote`、两处 `use_governance`）、`hud/js/chain3d.js`（节点页治理区与投票/提案） | `R232_REPORT.md` | `scripts/r232_gov.py`（20/20：409 闸、提案带 quorum 三端可见、观察者无票权、一票不过半不生效、过半 approved 且生效高度＝通过块+1、到高度自动落地三端 n=3 一致、反向提案仍 pending、三端 verify 含 gov_state 通过、治理区与投票按钮渲染） |
| P2-合规 | 治理提案生命周期：到期未过半自动作废、提案人可撤回、改主意可重提（nonce=将落入块高）；块边界先计票再判过期；投已定论提案 400 `proposal_closed`（R233） | `app/migrations/117_chain_gov_life.sql`、`app/chain_core.py`（`GOV_TTL`/`_gov_close_due`/`_gov_open_like`/`gov_revoke`/`_replay_gov` 逐块推进、`gov_apply_due` 的 `noop`）、`app/chain_api.py`（`/api/chain/gov/revoke`）、`hud/js/chain3d.js`（已过期/已撤回、剩余块数、撤回按钮） | `R233_REPORT.md` | `scripts/r233_gov_life.py`（19/19：ttl/过期高度三端一致、超期作废不动机角色、过期后投票被拒、同参数重提新 id、非提案人撤回被拒、撤回后投票被拒、第三次提案落地 n=3、三端 verify 含 gov_state、三种终态渲染） |
| P2-合规 | 轮次者缺席接管与活跃度：轮次者缺席时由名单里紧随其后的验证者接管（一步、不劈链），接管块 `expected_proposer`≠`proposer` 成为链上缺席证据；`/api/chain/liveness` 算应出/实出/缺席；`/api/chain/gov/penalty` 用**活跃验证者**过半提惩戒（R234） | `app/migrations/118_chain_liveness.sql`、`app/chain_core.py`（`MISS_WINDOW`/`MISS_LIMIT`、`seal(override=)`、`takeover_info`、`liveness`、`_gov_active_quorum`、`gov_propose(basis=)`）、`app/chain_api.py`（`_http_json_soft`、seal 探测、`/api/chain/liveness`、`/api/chain/gov/penalty`）、`hud/js/chain3d.js`（活跃度段、惩戒按钮、接管提示） | `R234_REPORT.md` | `scripts/r234_liveness.py`（20/20：真杀进程后 A 接管 #6/#8/#10、C 不能接管、missed 3≥2、乱惩戒 400、quorum=[A]、只提案不投票不生效、apply=#13 落地、A 名单剩自己、C 里 B 也变 observer、A/C verify 含 gov_state、C 追到 #13、页面渲染） |
| P2-合规 | 递推接管轮（carry ring）：接替顺序不再是「下一位」，而是按环序**跳过链上已证明缺席**的节点取第一个；缺席判据是「从它上次出块之后起算、被排到几次就缺席几次且≥2」，另加现场探测跳过后补的掉线者；`takeover_info` 多返 `candidates/skipped/absent`，节点页显示接替顺序与被跳过的人（R235） | `app/chain_core.py`（`_absent_by_chain`、`takeover_info` 重写）、`app/chain_api.py`（seal 按候选顺序探测、本机候选视为在线）、`hud/js/chain3d.js`（接替顺序行 + 跳过理由） | `R235_REPORT.md` | `scripts/r235_carry.py`（19/19：真杀 C 后 A/B 接管、C 进链上缺席集合；再杀 B 后 A 跳过 C 接 B 的轮次；#1–#16 连续、verify 含 gov_state、两种页面状态截图） |
| P4-宇宙 | 工作台主页屏：默认收起，点自己的飞船展开/再点收起，`Alt+Shift+H` 保留；收起时一句话提示「点自己的飞船」，开过一次即撤；底部提示条让位给「任务」「观测模式」两个面板（R236） | `hud/worldsite.js`（`shown=false`、`overShip` 射线打 `shipGroup`、外接框兜底、`window.WBSite`）、`hud/universe3d.html`（`.hint` left/right、`#siteScreenHint` 与样式） | `R236_REPORT.md` | `scripts/r236_site_screen.py`（9/9：默认收起、提示条与两面板零重叠、真点击展开/收起、点空白不误开、点卡片仍开主页、无 JS 报错） |
| P1-入口 | 默认落地即「我自己的世界」：`/` 307 → `universe3d.html?enter=1` 落到 `defaultWorldId` 出生点地表；主菜单首位「我的世界」并高亮它；首页退成二级页。左侧「其他页面」21 条平铺改为「世界 / 创作 / 业务与系统」三组两列，行高 26 px、整块 630→344 px，`#hudNav` 让出 26 px 底栏高度（R237） | `app/main.py`（`root()` 改 `RedirectResponse`）、`hud/universe3d.html`（`wantHome`、`LAND_FAST` 并入）、`hud/nav.js`（`MAIN` 加「我的世界」、`GROUPS` 三组、`isOn` 去 query、`.grp` 两列、`padding-bottom`） | `R237_REPORT.md` | `scripts/r237_nav_groups.py`（10/10：307 跳转、落到 `mode=ground`、菜单与高亮、三组 20 条无重名、组内真两列、列表不再压底栏、高度 ≤45%、跨页可达、无 JS 报错） |
| P1-入口 | 左侧菜单常驻：3D 世界页不再隐藏站导航（R112 的 `display:none` 撤掉），顶栏让位、页面左侧面板不重叠；浮窗内（iframe）点外链/`window.open` 转交父页面 `WBWin`，一律在工作台里开（R238）；「进入 3D 世界」三个入口 + 菜单「我的世界」改在工作台内容区开浮层，不整页跳、不弹浏览器窗口（R241） | `hud/universe3d.html`（删 `body.scene-shell #hudNav{display:none}`）、`hud/nav.js`（`loadWin` 嵌入模式装转发层，点击时才取 `window.top.WBWin`；`MAIN` 对 universe3d 项加 `data-wb3d`）、`hud/win.js`（`openWorld()` + `a[data-wb3d]` 委托）、`hud/home.html`、`hud/index.html`、`hud/composer.js`（`/世界`） | `R238_REPORT.md`、`R241_REPORT.md` | `scripts/r238_nav_always.py`（5/5：24 页导航都在且未被内容压住、世界页 `mode=ground` 仍有菜单、普通页点站外链接与浮窗内点站外链接都是 `.wbw` 且浏览器页面数不变、无 JS 报错）+ `scripts/r241_probe_3d_entry.py`（18/18：三入口 pages 1→1、opens=0、pathname 未变、浮层 src 是 universe3d、navW=208 gap=8、世界 `__uni3d` 在、关窗回原页、无 JS 报错） |
| P1-邮件 | 邮件页补成 Foxmail 级客户端：系统夹视图 + 自定义夹、会话折叠（References→msgid→`s:主题`）、批量已读/星标/移动/删除、草稿（5 s 自动保存 + 点回填 + 发出后 consume）、回复/全部回复/转发引用（带 In-Reply-To/References）、规则过滤器（4 类可逆动作 + 幂等 `rules_at`）、FTS5 中文全文（逐字插空格 + 短语查询）、`.eml` 导入导出、`send_rich` 走抄送/密送/附件（R240） | `app/mail_workbench.py`（`box/_group_threads/quote_for/draft_save/run_rules/import_eml/_seg`）、`app/mail_workbench_api.py`（19 端点）、`app/mail_api.py`（`_after_ingest`、`_smtp_send(bcc=)`）、`hud/mail.html`、`hud/mail.js` | `R240_REPORT.md` | `scripts/r240_ui.py`（18/18：侧栏 4 系统夹+3 视图+自定义夹、未读徽标 3、会话角标 2 与会话条 2 行、批量条 7 个目标夹且标已读后 3→1、写信框五项齐备、草稿 #6 回填、规则 dry-run 命中 1、搜「发票」命中、无 JS 报错）+ `pytest -k "chain or mail or addr or site or hud or nav"` 88 passed |
| P1-入口 | 左侧菜单收成三组 14 项（世界/创作/系统，每项带白话说明），商机·星图·驾驶舱·微观·加工仿真·意识体六页撤出菜单并加「这页搬去哪了」说明条；门牌号链补创世块 + 空态引导，`POST /api/chain/seal` 改走本机信任不再 401；插件市场恢复可装（`plugins_api`/`tenant_api` 导入失败导致 13 条路由未挂载）并加筛选/搜索/已装态；AI 学习页补白话说明（R242） | `hud/nav.js`、`hud/js/retired.js`、`app/local_trust.py`、`app/chain_core.py`（`seal`）、`app/chain_api.py`（`_uid`）、`app/tenant.py`（`tenant_or_local`）、`app/plugins_api.py`、`hud/chain3d.html`、`hud/js/chain3d.js`、`hud/market.html`、`hud/evolve.html` | `docs/R242_REPORT.md` | `scripts/r242_ui.py`、`r242_empty.py`、`r242_chain_flow.py`、`r242_installed.py`；`pytest -k "chain or mail or addr or site or hud or nav or plugin or tenant or group"` 149 passed（2 条既有 AI 回复用例改动前亦失败） |
| P2-合规 | 复权后缺席计数按「角色生效高度」截窗（`chain_core._role_since` + `liveness`/`_absent_by_chain`，节点页写「自 #N 起统计」）；探测超时按实测 RTT 自适应（`clamp(1.2 s, 2.5×RTT+0.6 s, 8 s)`，无样本升档封顶 2.5 s 保 R239 抗 hung），判缺席那一探二次确认，peers 回传 `rtt_ms`/`probe_timeout_ms`（R243） | `app/chain_core.py`（`_role_since`、`liveness`、`_absent_by_chain`）、`app/chain_api.py`（`_note_probe_ok`、`_probe_timeout`、`_http_json_soft`、`/api/chain/peers`）、`hud/js/chain3d.js`（活跃度「自 #N 起统计」、对端 RTT 行） | `docs/R243_REPORT.md` | `tests/test_r243_chain_fairness.py`（6 例）、`scripts/r243_shots.py`、`docs/screenshots/r243-b-node-liveness.png`；回归 155 passed（同上 2 条既有 AI 断言） |
| P1-入口 | CNC 加工仿真从工作台整体删除：页面 + 后端（材料/工艺/机床/刀路四条接口）一并移除，`/hud/machining.html` 留 307 → 首页，`retired.js` 六页改五页（R244） | `app/main.py`（`/hud/machining.html` 跳转）、`hud/js/retired.js`、`tests/test_hud_shell.py` | `docs/R244_REPORT.md` | `scripts/r244_audit.py`（全仓残留扫描 + 307/404 + 菜单全文）、`docs/screenshots/r244-a-home-nav.png`；`pytest -k "chain or mail or addr or site or hud or nav or plugin or tenant or group or model3d or viewer"` 159 passed（2 条既有 AI 断言） |
| P1-入口 | 状态页搬进工作台：新建 `hud/status.html`（深色外壳 + 左侧导航 + 六卡 + 刷新/自动刷新），`/status.html` 与 `/static/status.html` 307 过去，删旧 `web/status.html`；菜单「系统」组加「运行状态」；`pay.html`/`site.html` 补 nav；测试钉住「hud 每页必须有菜单」「写了 target=_blank 必须引 nav.js」（R245） | `hud/status.html`、`app/main.py`、`app/tickets_sla.py`、`hud/nav.js`、`hud/pay.html`、`hud/site.html`、`web/app.html`、`tests/test_hud_shell.py` | `docs/R245_REPORT.md` | `scripts/r245_status.py`（307 全通过、0 个 hud 页缺菜单、菜单 208 px、任务 9/9、通道 9 行）、`docs/screenshots/r245-a-status.png`；`pytest -k "chain or mail or addr or site or hud or nav or plugin or tenant or group or model3d or viewer or ticket"` 184 passed（2 条既有 AI 断言） |
| P1-清理 | 工单整套删除（页面/接口/后台任务/值班表/测试）：删 `app/tickets_sla.py`、`app/oncall.py`、`app/oncall_api.py`，六条 `/api/admin/tickets*` 与四条 oncall 接口随文件消失，后台任务 9→8；对账差异改记在 `settlement_reconciliations` 本身（diff + 站内信，批次去重），处置不再关工单（R246） | `app/admin_api.py`、`app/settlement.py`、`app/tasks_boot.py`、`app/notify.py`、`hud/status.html`、`web/app.html`、`web/admin.html`、`tests/test_r246_no_ticket_feature.py` | `docs/R246_REPORT.md` | `scripts/r246_audit.py`（七接口 404、任务 8/8、状态页无「工单」、导航 208 px）、`docs/screenshots/r246-a-status.png`；`pytest tests -q` 886 passed（38 条为 `git stash -u` 复跑同样失败的既有环境项） |
| P1-财务 | 财务国内/国外口径对齐：`app/tax_rules.py`（11 辖区税率/价内外/发票必备字段/单张限额，`split_tax` 钉死 net+tax==gross，EU 反向征收须 VAT ID、CN 出口零税率、超百万拒开）、`app/fx.py`（不晚于业务日取最近汇率）、`app/invoice_doc.py`（连续票号、负数红字票、退款复用）、`app/invoices_api.py` 重写、`app/refund.py` 改调同一内核（R247） | `app/tax_rules.py`、`app/fx.py`、`app/invoice_doc.py`、`app/invoices_api.py`、`app/finance_center.py`、`app/finance_center_api.py`、`app/refund.py`、`app/migrations/119_fin_tax_fx.sql`、`hud/finance.html`、`hud/nav.js`、`tests/test_r247_finance.py` | `docs/R247_REPORT.md` | `scripts/r247_seed.py`、`scripts/r247_shot.py`（8059 实拍：CN 938.05+121.95=1,060.00、EU 0% Reverse charge、对账平 + 七项合规全满足）、`docs/screenshots/r247-a-finance.png` 等四张；`pytest tests/test_r247_finance.py` 18 例全绿 |
| P2-合规 | 出块探测抗「只连不答」：`PROBE_TIMEOUT=1.2`、`_probe_many` 并发、`_http_json_soft` 1.5 s 短缓存（一块里对同一台只问一次）；观察者一键复权 `POST /api/chain/gov/promote` + `liveness.observers` + 节点页观察者段（R239） | `app/chain_api.py`（`PROBE_TIMEOUT`、`_PROBE_CACHE`、`_probe_many`、`/api/chain/gov/promote`）、`app/chain_core.py`（`observer_list`）、`hud/js/chain3d.js`（观察者段、`data-gov-promote`、`btnSelfRole` 自动提复权） | `R239_REPORT.md` | `scripts/r239_probe_promote.py`（24/24：黑洞对端下 seal 1.24–1.28 s、链 1→6、3 次 peer_unreachable 接管、降级 applied #11、观察者 403、promote 404/400 前置校验、quorum 只剩 A、复权 applied #15、B 恢复出块、页面两态） |


## R200 补了什么（P7 的两条断链）

1. **P7-1 表格预览以前是假的**：`view.sheet` 把 `.xlsx` 当文本读 → 二进制乱码，只能提示「请下载」。
   现在后端 `GET /api/files/{id}/sheet` 用 openpyxl 只读解析（blob 是 sha 名没扩展名，必须喂字节流），
   前端先要解析结果、拿不到才退回文本解析，并对 `.xls` 明确说「不支持，另存 xlsx 或下载」。
2. **P7 的能力在对话里用不了**：以前只有文件页上的按钮。现在副驾有三个技能
   `view.open`（协商该用哪个查看器）/ `org.scan`（只读出建议）/ `org.apply`（side_effect，先过确认条），
   三条路由规则：「打开 xx.xlsx」「帮我整理一下文件」「执行整理」。
3. **顺手修的口径 bug**：上传只认 `X-Tenant-Id` 头（落 default），预览却先按 Bearer 解析用户租户
   → 同一个用户在页面里传的文件点开 404（R200 界面自检就撞上了）。现在统一走
   `app/tenant_ctx.py::tenant_of()`：显式头 > Bearer > default，写和读永远同口径。

## 还没收口（如实列，不算「没做」）

| 项 | 现状 | 影响 | 代价/建议 |
|---|---|---|---|
| `.xls` 老二进制表格 | 明确拒绝并给下载兜底 | 老台账本看不了 | 装 `xlrd` 或让用户另存 xlsx；不建议引依赖 |
| doc/docx/ppt/pptx | 后端抽正文 + 只读预览，**不还原版式** | 版式要下载原文件看 | 真要版式得接 LibreOffice 无头转 PDF |
| 图片内文字检索 | 依赖本机 `tesseract`+`chi_sim` | 缺了图能看但搜不到图里字 | 装 tesseract 即自动生效 |
| org 的语义去重 | 只按 sha256 判重复内容 | 换说法/微改的同义文件不会归并 | 需要向量近重（接长记忆的编码器即可） |
| 整理/预览的租户口径 | 技能内固定 `default`（单机单人前提） | 多租户节点上技能只整理 default 的文件 | 要动就得把租户注入技能上下文（contextvar） |

## 怎么复验

```powershell
cd D:\wasily-work\ai-workbench
$env:PYTHONIOENCODING='utf-8'; $env:TEMP='D:\wbshots'; $env:TMP='D:\wbshots'
.\.venv\Scripts\python.exe scripts\r200_be.py     # 28 项：解析/接口/技能/路由/真执行留痕
.\.venv\Scripts\python.exe scripts\r200_ui.py     # 11 项：xlsx 真看成表 + 整理建议 → 确认 → 回执
```

`r200_ui.py` 要求服务带临时库启动，否则会往真实图书馆塞测试文件和整理记录：

```powershell
$env:WORKBENCH_WORKSPACE='D:\wbshots\r200uiws'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8013
```

### R249 · 文件管理器（资源管理器式 + AI 管文件 + 服务器导入）

- 诉求：页面要像 Windows 文件管理器；操作要现代完整；导入像 FTP 工具连过去拉；**不改变原始文件位置**；AI 能管文件。
- 结果：`hud/files.html` 整页重写（位置栏/面包屑/列表与图标视图/多选/右键/拖拽上传/属性/预览/回收站）；`app/files_manage.py`（20 个动作，删除只进回收站、目录可整棵还原、重名加 (2)）；`app/fs_conns.py`（FTP/FTPS/WebDAV/SFTP，只复制到本地）；`app/fm_ai.py`（一句中文 → 步骤计划 → 确认才执行）+ 副驾 4 个只读技能。
- 取证：`tests/test_r249_files.py` 19 passed、`scripts/r249_check.py` 34/34、`scripts/r249_ftp_check.py` 真 FTP 往返 9/9；`docs/R249_REPORT.md`。

### R250 · 邮件页对齐 Foxmail（日常可用级）

- 诉求：邮件页要「和 Foxmail 一样」，收件箱里的功能补齐。
- 结果：`hud/mail.html`+`hud/mail.js` 整页重写——富文本正文 + 工具栏、多份签名（默认签名自动插入）、收件人补全、排序与分页加载、右键菜单、快捷键、阅读窗格右/下切换、附件就地预览与「存到文件」（落 R249 授权根、留痕可追溯）、邮件头 12 行详情、垃圾箱还原/彻底删除/清空、打印（隐藏 iframe，不弹浏览器）。后端新开 `app/mail_client.py`+`mail_client_api.py`，`box()` 支持 sort/asc 与 has_more，发送落 body_html。
- 取证：`scripts/r250_check.py` 28/28、`tests/test_mail_workbench.py` 10 passed、八张截图 `docs/screenshots/r250-*.png`；`docs/R250_REPORT.md`。

### R251 · 浅色独立页收壳 + 商机整删除 + 本机信任开关 + 浮窗让 GPU

- 诉求：「工作台左侧菜单要一致存在，好多页面都没有」「都要在工作台里展示，不要弹浏览器」；上一轮留的 CRM 待决、本机信任开关、浮窗吃 GPU 三件也在这一轮收口。
- 结果：`web/` 只剩 login/reset/offline（统一暗色）；`app.html` + 6 个过渡 stub + `admin/inbox/invoices` 删除并按表 307 进工作台；审批与举报做成 `hud/admin.html`（菜单「系统」组）；商机页面与后端整套删除（`/api/crm/*` 404）；本机信任做成设置页开关（落 settings 表、环境变量兜底）；浮窗跑 3D 时宿主页让出 GPU（`hud-pause` + `window.__hudPaused()`）。
- 取证：`scripts/r251_check.py` 33/33、`tests/test_r251_shell.py` 20 passed、`tests/test_hud_shell.py`+`test_r246_no_ticket_feature.py` 45 passed、四张截图、`hudPaused 0→1→0` 实测；`docs/R251_REPORT.md`。
