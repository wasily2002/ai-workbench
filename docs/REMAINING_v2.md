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
## P2

- [x] **文件管理器（资源管理器式 + AI 管文件 + 服务器导入）** — R249 落地。`hud/files.html` 整页重写：
      位置栏/地址栏面包屑/后退前进/列表与图标视图/多选/右键菜单/拖拽上传/属性/预览/回收站；
      后端 `app/files_manage.py`（列表·改名·复制移动·回收站·搜索·类型统计·上传）+ `app/fs_conns.py`
      （FTP/FTPS/WebDAV/SFTP，**只复制到本地，远程不删不改不移动**）+ `app/fm_ai.py`（中文一句 → 步骤计划 → 确认才执行）
      + 四个副驾只读技能 `fm.list/search/stats/plan`。真 FTP 往返 9/9、单测 19 passed、脚本自检 34/34。
      未做：SFTP 递归、WebDAV Digest、SMB、彻底删除入口（刻意不做）。`docs/R249_REPORT.md`。


- [x] **邮件页对齐 Foxmail（富文本/签名/补全/排序分页/右键/快捷键/预览）** — R250 落地。`hud/mail.html`+`hud/mail.js` 整页重写：
      写信正文改 `contenteditable` + 工具栏（粗体/斜体/下划线/列表/引用/链接/字号/清格式），新写信自动插默认签名（回复转发不插，避免污染引用）；
      收件人补全（联系人 + 历史发件人频次）；列表支持排序（时间/未读优先/主题/发件人/大小）+ 60 封一页「加载更多」；
      右键 9 项菜单；快捷键 j/k/r/a/f/s/u/Delete/Ctrl+N/Ctrl+Enter/F5；阅读窗格「在右侧 ↔ 在下方」；
      附件就地预览（图片/PDF/文本）+「存到文件」落 R249 授权根并留痕；邮件头 12 行详情；垃圾箱行内「还原/彻底删除」+「清空」；打印走隐藏 iframe，不弹浏览器窗口。
      后端新增 `app/mail_client.py` + `app/mail_client_api.py`（10 路由）、迁移 122。自检 `scripts/r250_check.py` 28/28。未做：Foxmail 的「按会话聚合自动归档规则富编辑」「本地全文索引加速」。`docs/R250_REPORT.md`。

- [x] **浅色独立页收壳 + 商机整删除 + 本机信任开关 + 浮窗让 GPU** — R251 落地。
      `web/app.html`（旧外壳）与 6 个过渡 stub、`admin/inbox/invoices` 三页文件删除，旧地址按 `_LEGACY` 表 307 进工作台；
      审批与举报重做为 `hud/admin.html`（带左侧菜单，挂在「系统」组）；`login/reset/offline` 保留但统一到蓝黑主题；
      商机（`app/crm_api.py` + `hud/crm.html/js`）整套删除，`/hud/crm.html` 307 到邮件页；
      本机信任从环境变量改成设置页开关（`settings.local_trust.enabled` > 环境变量 > 默认开，`/api/local-trust`）；
      浮窗里跑 3D 时宿主页暂停渲染（`nav.js` 闸门 + `win.js` 400ms 轮询派发 `hud-pause`）。
      自检 `scripts/r251_check.py` 33/33、`tests/test_r251_shell.py` 20 passed、截图四张 + `hudPaused 0→1→0` 实测。`docs/R251_REPORT.md`。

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
- [x] **行星环改真环面几何（同一 GL 程序 + 同一深度缓冲）** — R213 落地。128×5 环面网格，
      `uTilt=-1.31` 倾斜；球后先画球后画环，`depthMask(false)` + 半透明混合 → 近半圈压球、远半圈被球挡，
      2D 矩形裁剪逻辑退为无 WebGL 兜底；环影改成从球面点沿光源反推与环面的**真交点**；
      云层从 2D 竖列投影搬进片元着色器（第三个纹理），消掉竖条噪点；画布尺寸不再随开关环变化。
      `scripts/r213_ui.py` 7/7（环竖向 P90 0.40r、横向 2.20r、环影最暗 −67.8、球内下半 26.2→88.1），连跑两次一致。
      `docs/R213_REPORT.md`。仍留：环的颜色/背光散射未做、球体自阴影（地形投影）未做。
- [x] **前景星际尘埃层（消光 + 红化）** — R214 落地。700×500 密度场（银盘斜带 × 大尺度云 × 细丝，按分位数映射，
      `cover=0.246`），颜色按乘性语义写（蓝端压 0.72 狠于红端 0.42）→ 一次 `multiply` 同时消光并红化；
      `drawBackground` 改三段顺序：远景星 → 尘埃 → 近景亮星（`mag>0.82`，77–90 颗），所以离我们最近的亮星不被挡。
      `scripts/r214_ui.py` 8/8（厚尘区亮度比 0.635、无尘区差 0.67、B/R 1.063→0.788、近景星 0.997），连跑三次一致。
      `docs/R214_REPORT.md`。仍留：尘埃只按一层平面叠，未做体积累积与视差分层。
- [x] **星团（球状 + 疏散）** — R215 落地。星不再均匀撒：球状星团 320/250 颗（`r=R·u^0.72` 核心陡密、
      色温 3500–5000K、星等集中在暗端）+ 疏散星团 66/50 颗（面积均匀、8000–15000K 蓝白）；
      成员并进同一个 `stars` 表（`cl/dx/dy`），超出现有尘埃消光与星芒逻辑；成员钉同一视差层，横移不散架；
      `drawClusterHaze()` 给球状星团叠一层 `lighter` 外晕（肉眼「解不开的亮核」）。
      `scripts/r215_ui.py` 8/8（核心/外圈 2.80、核心/场星 53.4×、B/R 0.897 偏红 vs 1.480 偏蓝、横移后 R 53.6 不变）。
      `docs/R215_REPORT.md`。仍留：团心未按银盘方向撒、成员无质量分层。
- [x] **星云前后分层** — R216 落地。`buildNebula` 末尾把 alpha（柱密度）降采样成 `nebAlpha`（2×2 平均，
      避免单点采样误判无云）；`drawBackground` 改成五段：银河 → 星团外晕 → 远景星 → **前层星云（multiply 遮蔽
      + screen 发射）** → 尘埃 → 近景亮星。云里远景星峰值 0.955、云外星 1.000、周围天光 1.182、空白处天光 1.137、
      近景亮星 1.001。新增 `__uni.setScan()`——扫描脉冲会扫过整幅画、污染任何 A/B 差分（R214/R215 的波动即此）。
      `scripts/r216_ui.py` 8/8，连跑三次一致。`docs/R216_REPORT.md`。仍留：气体按单层平面叠，无体积积分。
- [x] **行星环的背光散射与颜色分层** — R217 落地。环不再是一块同色的银盘：`RING_FS` 里按半径做颜色分层
      `fm = smoothstep(1.30,2.45,rr)`，内圈冰屑蓝白 `(0.90,0.94,1.00)`、外圈混进暗尘埃的暖灰 `(0.88,0.79,0.68)`
      （`mix(base,dust,fm*0.80)`）；并按视线方向与光向的夹角做前向散射 `surge = 0.62·|dot(light,view)|^2.5`，
      背光看环时内圈最亮。取证改为 **直接读 GL 离屏画布**（`__uni.ringSample()`），不再受黑天空蓝偏污染：
      内圈 B/R 1.118 vs 外圈 0.859、卡西尼缝 0.0 对两侧 126/132、开关前向散射亮度比 1.159 与 1.139（两次一致）。
      `scripts/r217_ui.py` 6/6。`docs/R217_REPORT.md`。仍留：环没有分环 A/B/C 的独立密度与粒子颗粒感。
- [x] **环的颗粒感与环缝** — R218 落地。环不再是光滑渐变带：沿半径叠 `floor+hash+smoothstep` 的伪随机细环
      （`ringlets()`，零均值起伏不改变整体厚度），频率**由屏幕像素预算反推**（`f = 20+22·detail`，
      第一版写 216/单位半径直接掉进亚像素、肉眼无感）；`detail = clamp((rS-26)/100)` 让行星 20px 时不上细纹、
      拉近 2.4× 才全开；角向密度波 `sin(vAng*11+rr*6)` 让细环保留弯弧；新增**恩克缝**（2.205–2.238，缝心 alpha 0 对两侧 74）
      与**基勒缝**（2.262–2.276，缝心 3 对两侧 163），球面环影（`GL_FS`）同步同一套公式。
      取证口径：`__uni.ringScan(n)` 沿半径单像素扫描 + 相邻点一阶差分均方根（不用总标准差，低频会盖住细纹）。
      `scripts/r218_ui.py` 9/9（高频起伏 18.30 vs 10.16 = 1.80×）。`docs/R218_REPORT.md`。
- [x] **大气散射在 GL 与 2D 两条路径上统一成同一条公式** — R219 落地。大气项收敛到唯一真源
      `ATMO_RIM_POW/ATMO_HAZE_K/SUN_V/atmoRim/atmoHaze/paintAtmo2D`：`GL_FS` 的 `uAtmo` 改用行星调色板、
      新增 `uAtmoAmt/uAtmoOnly`、法线改解析式（低模插值法线在球缘偏平会把 rim 放大）；2D 侧删掉叠在
      GL rim 之外的描边弧（切渲染路径跳档的元凶）、球外大气改同心渐变（偏移圆心会糊一层蓝雾）。
      `scripts/r219_ui.py` 7/7：Pearson 左 1.0000 / 右 0.9997、跨阈值归一化形状差 5.6%、白天侧 1.17 级。
      `docs/R219_REPORT.md`。仍留：2D 路径只在 r<10px 生效，绝对亮度无法比。
- [x] **夜侧城市灯光** — R220 落地。灯光贴图与 albedo/cloud/normal 一起生成：`pop^0.85 × (0.30+0.70·coast)`
      只长在陆地、贴海岸线、极冠与深海归零，99 分位归一 + 1/4 缩放再放回的软化（未软化时灯掉进亚像素，
      夜侧亮像素只有 3 个）；`GL_FS` 里 `night = 1-smoothstep(-0.24,0.12,ndl)` 只在背光侧叠暖色，云挡 72%。
      `scripts/r220_ui.py` 6/6：逐像素 A/B 差分最亮 5% 抬升 50.8 级、海面占比 10.9%、白天侧 1.17 级。
      `docs/R220_REPORT.md`。仍留：光源方向固定在视空间，可见夜半球只是球缘一条窄月牙。
- [x] **一切都在工作台里显示** — R221 落地。`hud/nav.js` 给全部 HUD 页注入 `win.js`（以前只有 home/universe3d
      有），`hud/win.js` 在 capture 阶段接管 `target="_blank"` 与跨源绝对链接、并垫掉 `window.open`，
      一律在工作台内浮窗打开；浮窗底栏去掉 URL（不再像浏览器地址栏），站内链接照旧本页跳转；
      浮窗内页面进「嵌入模式」（收掉重复侧栏与顶部让位）。`scripts/r221_ui.py` 8/8：浏览器页数 1→1、
      无地址栏、嵌入页 #hudNav 不存在。`docs/R221_REPORT.md`。
      仍留：外部站点设 `X-Frame-Options` 拒绝内嵌时浮窗只留白（浏览器层面无解，底栏给提示）。
- [x] **恒星钉在世界坐标（相机绕星球转相位）** — R222 落地。`SUN_BASE` 换成世界向量 + `sunOrbit` 方位角，
      绕竖直轴旋转得到视空间光向（`sunVec / sunV / sunScreen`），`SUN_V` 常量被删、`renderPlanetGL` 的 `L`
      与环的 `uLight` 都改吃现算值；`sunOrbit=0` 与 R219 那组常数逐位相同（零回归）。
      右键横向拖拽 / `[` `]` 绕星球转相位（左键仍是平移）。`scripts/r222_ui.py` 9/9：亮像素（≥90）
      27.4%→1.3%→1.1%，夜灯暖色占比 1.17%→4.72%（峰值/昼侧 4.0×），关灯时 0.00%。`docs/R222_REPORT.md`。
      仍留：只转方位角，没有俯仰（看不到从极地俯视的构图）。
- [x] **球体地形自阴影** — R223 落地。高程场烘成 `height` 贴图（海面恒 0），`GL_FS.terrainShadow`
      沿太阳切空间水平方向走 7 步做地平线遮挡，抬升量 = `uLight.z/水平分量 × uShadowK(25)`（日出日落长影、
      正午短影），只在受光面压暗 80%，太阳转到背面淡出。`scripts/r223_ui.py` 7/7：影覆盖 7.9%
      （0°）→ 13.8%（35°）→ 0.00%（90°），开影亮度降 3.5%、暗像素 35.7%→39.4%。`docs/R223_REPORT.md`。
      仍留：切空间近似（过经度接缝会截断），2D 兜底路径没有这一层。
- [x] **飞船左右转向方向（宇宙 3D）** — R224 落地。按坐标约定重算而不是凭手感：船头 `F=(sin h,0,cos h)`、
      相机在船尾 `yaw=h+π` ⇒ 屏幕右向 `R=(-cos h,0,sin h)`、`dF/dh=-R`，所以 **h 增大 = 机头向左偏**；
      原来 `A/←` 给的是负角速度，机器就把左右做反了。同时雷达箭头 `rotate(-h)` 一直指着船尾，改成 `π-h`。
      `scripts/r224_ui.py` 6/6：A 键 Δh +1.02 rad、船头投影 −175.5 px（左）；D 键 Δh −2.06 rad、+175.5 px（右）；
      雷达箭头「尖−重心」方向与 `(sin h,cos h)` 点积 +0.99/+1.00/+1.00（原来恒为负）。`docs/R224_REPORT.md`。
      仍留：跟船机位的 `cam.yaw` 只在归位时对齐船头，转大角度后船会侧着飞（训练用的固定机位，要不要改成追尾跟转另议）。
      **R226 已处理**：机位默认追尾跟转（`camFollow`，tau 0.35 s），船头恒朝屏幕上方，机身按转向侧倾 ±17° 补回姿态反馈；
      拖拽立刻释放成自由视角、`H` 归位重新接管。`scripts/r226_cam.py` 14/14（含 A/B 对照：固定机位 −456.9 px 侧着飞 → 追尾 −4.3 px），
      `scripts/r224_ui.py` 7/7 回归。`docs/R226_REPORT.md`。
      仍留：只有方位角跟随（俯仰/距离仍归玩家），侧倾限幅 ±17° 不做街机大坡度，自由视角不回自动回位。
- [x] **门牌号 + 区块链存证（邮件）** — R225 落地。`name@wb` 当世界地址（独立 Ed25519 密钥、登记即入块、
      撤销为终态）；站内信只把 `subject_digest/body_digest/att_count` 锚进链，正文与附件原文只留本地
      `mail_addr_msgs`，收件人可自算 SM3 与链上摘要比对。链是 6 种登记类交易的联盟链（`ASSET_LIKE`
      在 `_payload_ok` 直接拒，无余额/转账/代币/挖矿），摘要 SM3、签名 Ed25519，块头哈希链 + Merkle 根 +
      节点签名，`verify_chain` 10 项。合规 9 项逐条由代码事实推出（未备案 8/9 → 回填备案号 9/9，写链留痕）。
      `hud/chain3d.html` 三维看链：块沿 +X 排开 + Z 正弦摆动、块高随交易数放大、点块在正上方长 Merkle 树。
      `scripts/r225_chain.py` 22/22（含篡改一字节被 `tx_digest` 抓到后还原）、`tests/test_chain_core.py` 6 passed。
      `docs/R225_REPORT.md`。
      仍留：多节点真实组网与 NAT 穿透只有 `node_join` 登记 + 手工 `export/import`（`nodes=1`）；门牌号固定后缀
      `@wb`，自有域名后缀与密钥导出迁移未做；备案号是演示值；与既有外部 IMAP/SMTP（`app/mail_api.py`）
      尚未打通「同一封信本地留档 + 链上锚定」的自动流程。
- [x] **宇宙页的对抗玩法整块拆掉，游戏只建在自己的世界里** — R227 落地。宇宙页是公共视图，摧毁类玩法不该污染它：
      `hud/universe3d.html` 删掉敌方单位生成/移动、开火判定、雷达红点、`interact()` 的敌人分支、`stats.kills`
      与任务里的「击落 1 架无人机」，`X` 键改 `G` 进「我的游戏」，`__uni3d.fire` 移除（`enemies` 留空数组避免老脚本报错）。
      游戏改成世界的附属物：`world_games` / `world_game_runs`（`world_id` + `owner_id`，别人看不见、别人删不掉），
      模板只有 `collect`「星尘收集」（30 s / 18 颗，纯收集无对抗），`BANNED_WORDS` 让「击落无人机大赛」这类名字直接
      400 `war_not_allowed`，分数上限 5000 且排行榜按「每人最好一局」聚合。`hud/games.html` 三栏、纯 canvas 可玩，
      nav 与「我的星球」顶栏都有入口。`scripts/r227_games.py` 19/19（残留词 `[]`、按 X 前后 stats 不变、A/B 世界隔离 1/0、
      他人删 403、越界分 400、点开始非背景像素 4.7%、无 JS 报错）。`docs/R227_REPORT.md`。
      仍留：模板只有收集一种，是否再加计时/收集类未定；游戏只在 `hud/games.html` 里玩，还没嵌回宇宙页的世界卡片。
- [x] **游戏回到世界里：星球页弹窗直接玩，引擎抽成一份** — R228 落地。引擎抽到 `hud/js/stardust.js`（`WBStardust`，
      画布跟宿主实测尺寸走、只在开局时吃键且走捕获阶段拦下，避免在弹窗里玩游戏把星球角色也开走），
      游戏工作台 `hud/games.html` 的旧内联 `physics/draw` 全删、改为 `ENG.start(...)`；`hud/planet.html` 顶栏
      「本世界游戏」从跳页改成屏幕居中弹层（`min(1120,88vw)×min(740,82vh)`），内含本世界游戏列表 + 排行榜
      + 可玩画布，「开始」进局、「×/Esc」关闭并交回 WASD，世界里没游戏时禁用开始并引导到游戏工作台。
      `scripts/r228_game_in_world.py` 13/13（弹层居中 1120×740、按 WASD 星球坐标 `0,46` 不变、弹层内结算 plays 2→3、
      关闭后 WASD 交回角色 `0,46`→`-25,46`、全程无 JS 报错）。`docs/R228_REPORT.md`。
      顺手修 R227 的真 bug：`games.html` 没像其它工作台页那样把地址上的 `?token=` 落进 localStorage，
      页面自己提交成绩一直是 401 `login_required`（R227 只验到「能进局、有画面」，没验页面入库，所以漏了）。
      仍留：弹层里没有「在这个世界里新建」表单（引导到游戏工作台，避免两处各写一套新建逻辑）；模板仍只有收集一种。
- [x] **联盟链两个真节点互联（追块成真、分叉不重组）** — R229 落地。两个独立 uvicorn 实例 / 两套 workspace /
      两把节点密钥；`chain_peers` 表 + `POST /api/chain/peer/add`（读对端 `node/info` 拿 id+公钥、带对端 token 做
      **双向登记**）、`POST /api/chain/sync`（拉 `export?from=本地高+1` + 可选推送）、`GET /api/chain/peers`（每次顺手问
      对端 info 再算分叉）。验签公钥表改 `merged_pubmap`（本机节点 ∪ 已显式加入的对端，TOFU），`verify_chain` 同步改；
      `import_blocks` 遇同高不同块从 skipped 改成 `rejected: fork_conflict`，**不做最长链重组**（登记类链重组会让已发回执失效）。
      `hud/chain3d` 新增「节点」页签 + `gNodes` 层（节点球 + 连到链头的线，一致绿/不一致琥珀），链页补「联盟对端」计数。
      `scripts/r229_federation.py` 12/12（A #1 4a29fe→B 同高同头、B 出块 A 拉回同头、`#3 conflict=[对端]`、
      硬塞对端块 `fork_conflict` 本地头不变、代币类仍 400、合规 8/9 基线、3D 标记 6 个、无 JS 报错）。`docs/R229_REPORT.md`。
      仍留：出块权没有共识轮转（谁点谁出）；对端公钥只做 TOFU，无证书链；跨机部署需 HTTPS + 已备案域名；
      门牌号自有域名后缀与密钥导出迁移仍未做。
- [x] **联盟链出块权轮转（验证者按 node_id 轮转出块、非轮次只排队不抢块）** — R230 落地。
      验证者名单 = 本机节点 ∪ `chain_peers` 里 `role='validator'` 的对端，**按 `node_id` 字符串序**排序（纯字典序，
      不含本地时间/插入序，两端必然算出同一答案）；第 h 块由 `vs[(h-1) % n]` 出。`seal()` 在 `n>1` 且不是自己轮次时
      返回 `not_your_turn`（API 层 403 + detail 写明该谁出）；单节点 `n=1` 不受限，避免把单机使用锁死。
      非轮次时**不抢着出块而是排队**：`register_address/revoke_address` 发现这笔交易没进块就把状态表回滚到上链前的样子
      （状态表只反映链上状态，否则整链校验报「物化视图与链上重放不一致」），返回 `queued:true / height:null`；
      交易留 pending，等本机轮次随块上链（#2 实测块内 2 笔 = 排队的旧交易 + 新交易）。本机落后对端时 `/seal` 先回
      409 `out_of_sync`（拿旧链头出块必然 prev 对不上，等于自己造分叉）。
      `GET /api/chain/validators` 多返回 `local_height / peer_height / behind / sync_needed`；`hud/chain3d` 链页加
      「出块轮次」「本机落后 N 块」两行 + 非轮次时出块按钮 disabled、节点页加验证者名单与「下一块 #h 该谁出」。
      `scripts/r230_rotation.py` 20/20（单节点 C 不受限、两端名单/轮次一致、非轮次排队且状态表不脏、403 not_your_turn、
      排队交易随轮次上链、五块 proposer 严格交替并与 schedule 对齐、两端 verify 通过、按钮禁用态与三项截图、无 JS 报错）。
      `docs/R230_REPORT.md`。仍留：轮转不加白名单/权重（等权一人一块）；对端公钥只做 TOFU，无证书链；
      跨机部署需 HTTPS + 已备案域名；门牌号自有域名后缀与密钥导出迁移仍未做。
- [x] **联盟链角色分工（验证者 / 观察者）与名单变更生效点** — R231 落地。
      本机角色记 `chain_nodes.role`（`validator` / `observer`，老库 `full` 一律按 validator 对待），对端角色记
      `chain_peers.role`；验证者名单 =（本机是 validator 时算上本机）∪ `role='validator'` 的对端，按 `node_id` 字典序。
      **观察者不把自己算进名单**，于是它算出的 n 与验证者一致（否则两端对「谁该出块」立刻吵架）；谁都没连的单机例外，
      仍把自己算进去。观察者 `seal()` 返回 `not_a_validator`（403），登记类交易排队等自己升为验证者并轮到再上链。
      名单一变，排期从 **#head+1** 起整体平移，`turn_info` 多返回 `self_role` 与 `effective_from`，页面写「从 #h 起」；
      历史块 proposer 记在块自己身上，不受影响。角色是治理决定：`peer_add` 按对端 `node/info.role` 一并登记，
      但**不自动跟随自报**——`GET /api/chain/peers` 多返 `peer_role` / `role_mismatch`，页面照实显示差异并给显式按钮
      （`POST /api/chain/node/role`、`POST /api/chain/peer/role`）。顺手修：门牌号详情页交易 LIKE 兼容 canonical 紧凑 JSON
      （原先 `"addr": "x"` 带空格永远匹配不上，任何门牌号详情都看不到自己的交易）。
      `scripts/r231_roles.py` 23/23（三节点全互联：角色随自报登记、观察者不入名单/不出块/登记排队且状态表不脏、
      `role_mismatch` 可见、升级后 n=3 与生效点一致、`#1→#2→#3→#4` 三节点轮转 C 也出块、排队交易在 C 的块上链、
      三端 verify 通过、三项截图、无 JS 报错）。`docs/R231_REPORT.md`。仍留：角色变更没有投票门槛（本机决定 + 对端各自确认）；
      无验证者权重、无坏节点惩罚；对端公钥仍 TOFU；门牌号自有域名后缀与密钥导出迁移仍未做。
- [x] **联盟链治理：改名单要链上提案 + 过半投票 + 到生效高度自动落地** — R232 落地。
      改名单不再「本机点一下就生效」，而是走两笔链上交易：`gov_proposal`（payload 写死 `proposal_id`、
      `target`、`value`、`quorum`＝提案时刻按 `node_id` 排序的验证者名单）与 `gov_vote`（`proposal_id`、`vote`、`voter`）。
      **门槛按提案里写死的 quorum 严格过半**（`yes*2 > n`），生效高度＝投出决定性一票那一块 +1；反对过半记 `rejected`。
      把名单写进链上 payload 的好处：任何节点只用链就能算出同一个通过高度，不看本地对端配置——否则两端阈值不同会分叉。
      `gov_apply_due()` 在 `seal()` 封块后与 `import_blocks()` 有新块后各跑一次（幂等）：target 是本机改
      `chain_nodes.role`、是本地对端改 `chain_peers.role`、不认识记 `scope='not_local'`，然后 `status='applied'` 并写审计。
      护栏：多节点下 `POST /api/chain/peer/role`、以及把本机升 validator 的 `POST /api/chain/node/role` 一律 409
      `use_governance`（降为观察者仍可自主）。`GET /api/chain/gov`、`POST /api/chain/gov/propose`、`POST /api/chain/gov/vote`；
      节点页加「治理（改名单要过半同意）」段：提案行＋票数/门槛＋状态中文＋生效高度＋投票按钮＋提案表单。
      verify 新增 `gov_state`：只按链上 `gov_proposal`/`gov_vote` 交易重算命票（一人一票、后投覆盖前投），与表里
      `status`/`apply_height` 比对（`applied` 归一为 `approved` 再比）。
      `scripts/r232_gov.py` 20/20（三节点全互联、直接改名单 409、提案带 quorum 且三端可见、观察者投票被拒 not_in_quorum、
      一票不过半不生效、过半 approved 且生效高度＝通过块+1、到高度自动落地 C 升验证者且三端 n=3 一致、反向提案 1 票仍 pending、
      三端 verify 含 gov_state 通过、治理区与投票按钮渲染、无 JS 报错）。`docs/R232_REPORT.md`。仍留：提案没有过期/撤销、
      验证者无权重、坏节点无惩罚；R231 的「自报升验证者 + 对端各自确认」流程已被本规则取代（重跑 `r231_roles.py`
      会在那步拿到 409，属预期）。
- [x] **治理提案的生命周期：会过期、可撤回、改主意可重提** — R233 落地。
      提案交易 payload 多写 `ttl`（默认 12 块，`WB_CHAIN_GOV_TTL` 只改默认值），`expires_height = created+ttl`，
      过期高度只依赖链高、不依赖墙钟，因此各节点算出来的作废高度一致；`expires_height < head` 且仍 pending、
      未到生效高度 → `expired`（`_gov_close_due()` 幂等，在 `gov_apply_due()` 开头批量做）。
      **块边界上先计票再判过期**：同一块里既有决定性一票又刚好到期时，票有效。
      新增第三类治理交易 `gov_revoke`（`proposal_id` / `revoker`），只有提案人、只在 pending 时有效，
      通过/否决/过期后不可撤回；投已定论提案一律 400 `proposal_closed`。
      `proposal_id` 加入 `nonce = 提案将落入的块高`：旧的过期/撤回后同参数能重新提，同一高度重复提交仍去重
      （另外「同内容还有 pending」时 `gov_propose` 直接返回 `existed:true` 指向那一份）。
      落地时目标本来就是这个角色记 `scope='noop'`。`POST /api/chain/gov/revoke`；节点页状态加「已过期/已撤回」、
      pending 提案显示「还能投到 #h（剩 N 块）」、提案人看到「撤回」按钮。
      `scripts/r233_gov_life.py` 19/19（ttl 与过期高度三端一致、超期自动作废且不动机角色、过期后投票 proposal_closed、
      同参数重提拿到新 id、非提案人撤回 not_proposer、撤回后投票 proposal_closed、第三次提案两票过半到高度落地
      C 升验证者且三端 n=3 一致、三端 verify 含 gov_state 通过、治理区三种终态与剩余块数渲染、无 JS 报错）。
      `docs/R233_REPORT.md`。回归 `r232_gov.py` 仍 20/20。仍留：验证者无权重、坏节点无惩罚；
      对端公钥 TOFU；门牌号自有域名后缀与密钥导出迁移未做。
- [x] **轮次者缺席的接管 + 缺席进链 + 按活跃名单过半惩戒** — R234 落地。
      R230 的轮转有个硬伤：轮到的那台掉线，链就停了（谁都不能出块）。现在：轮次者确实缺席时，
      由名单里**紧随其后的下一个**验证者接管（谁算都是同一人，所以同一高度不会两台同时接管而分叉）；
      证据两种——连不上（`peer_unreachable`）或报回高度落后两块以上（`peer_behind`），落后一块不抢（可能正在封块）。
      接管块 `proposer`=本机、`expected_proposer`=本该出块者、`override_reason`=原因，
      **两列不进块头哈希**（`_block_header` 未改），老块 NULL 视为无缺席。
      只做一步接管：接替者也掉线时宁停不劈（多跳要靠各端不一致的本地判断，正是分叉来源）。
      `GET /api/chain/liveness?window=24` 从块上算每人应出/实出/缺席（`WB_CHAIN_MISS_WINDOW` / `WB_CHAIN_MISS_LIMIT`）；
      `POST /api/chain/gov/penalty {node_id}` 提惩戒提案，**门槛的 quorum 用近期真出过块的验证者**
      （`basis="active"`，否则掉线那台自己的一票会否决「把它请出去」），payload 带
      `basis/reason/evidence{window,from,to,missed,limit}`；缺席未到阈值直接 400 `not_enough_misses`；
      落地仍走 R232/R233 的提案→过半→生效高度自动落地。顺手修：`_http_json` 会把「对端死了」升级成整条接口 502，
      新增 `_http_json_soft`，`_peer_heights` 与接管探测改用它（一台死机不再让别人的页面白）。
      节点页加「出块活跃度（最近 N 块 · 缺席 k 次建议降级）」+ 逐人应出/实出/缺席 + 「提议降为观察者」按钮 +
      「最近的接管出块：#h 本该 X 出（连不上）」。
      `scripts/r234_liveness.py` 20/20（真杀 B 进程：正常阶段 expected==proposer、轮到 B 的块由 A 接管且 C 不能接管、
      缺席 3≥2 进 suggest、乱惩戒被拒 400、quorum=[A] 活跃名单、只提案不投票 B 仍是验证者、过半后 `apply=#13 applied=#13`
      落地、A 名单只剩自己且 C 记录里 B 也是观察者、A/C 整链含 gov_state 通过、C 追到 #13、页面与无 JS 报错）。
      `docs/R234_REPORT.md`。回归 `r232_gov.py` 20/20、`r233_gov_life.py` 19/19。仍留：验证者无权重；
      接管只有一步（接替者也掉线时链仍停）；hung 但端口在听的节点会一直占轮次；被降级节点恢复后要重新提案升回；
      对端公钥 TOFU；门牌号自有域名后缀与密钥导出迁移未做。
- [x] **接管不是「下一位」而是「按环序跳过链上已证明缺席的人」** — R235 落地。
      R234 只做一步：三节点掉两台、或接替者本身也掉线时，链照样停。现在接替顺序改成
      **从轮次者往后数、跳过「链上一直没出块」的节点，取第一个**：`_absent_by_chain()` 以
      「从它上次出块之后起算，被排到几次就缺席几次、且至少 2 次」判缺席（不看心跳——各端看到的心跳不一样，
      拿它当依据就是拿分叉当结果；链上 `expected_proposer/proposer` 全网同一份，各端算出的接管者才会是同一台）。
      `takeover_info()` 多返 `candidates / skipped / absent`；`/api/chain/seal` 先探轮次者，确认不在后
      **按候选顺序继续探**，跳过「掉线但还不够格进链上缺席集合」的第二台，接替者仍是本机才接管
      （两套证据都要：只看链会在「第二台刚死」时卡住——没有新块，缺席次数就永远攒不出来）。
      节点页「出块活跃度」段加「下一块 #h 他不来时接替顺序 cand → cand」与
      「跳过 X、Y：最近窗口里它们一直没出块（链上证据）」。
      `scripts/r235_carry.py` 19/19（三验证者 → 真杀 C → A/B 接管 C 的轮次、C 进链上缺席集合 → 再杀 B →
      A 跳过 C 接下 B 的轮次、链 #1–#16 连续无缺口、整链含 gov_state 通过、页面两种状态各截一张）。
      `docs/R235_REPORT.md`。回归 `r232_gov.py` 20/20、`r233_gov_life.py` 19/19。仍留：验证者无权重；
      接管证据仍以本机探测为准（分区时两台可能都觉得自己该接，但链上没有分叉裁决）；hung 但端口在听的节点会一直占轮次；
      被降级节点恢复后要重新提案升回；对端公钥 TOFU；门牌号自有域名后缀与密钥导出迁移未做。
- [x] **工作台主页屏默认收起，点自己的飞船才展开** — R236 落地。
      原来一进宇宙页那块屏就挂在相机右前 3.6 m，挡住航线（用户：「这个应该是点击我自己的飞船才显示，默认不显示」）。
      现在默认 `grp.visible=false`；左键点自己的船展开、再点收起，`Alt+Shift+H` 保留；
      收起时下方留一句「点自己的飞船 · 展开工作台主页屏」，开过一次就撤掉（`sessionStorage.wbSiteSeen`）。
      船不在 `targets` 里，`pick()` 打不到，所以自己发一条射线打到 `U.shipGroup()`，只认 `isMesh`（尾焰光晕是 Sprite）；
      船在远处只有二十几像素，射线没中时用船的外接框投影兜一层（35%/18px 余量，且船必须在相机前方、框不超 1.3 NDC）。
      顺手修底部提示条：`.hint` 由 `left:330/right:220` 改为 `left:340/right:500`，
      不再被「观测模式」（`right:218;width:262`）压住右 258 px，也不再贴住「任务」卡。
      `scripts/r236_site_screen.py` 9/9（默认收起、两面板零重叠、真派发点击展开/收起、点空白不误开、点卡片仍开主页、无 JS 报错）。
      `docs/R236_REPORT.md`。仍留：屏仍是相机相对固定位；屏没有缩略预览；访客是否也该默认收起待定。
- [x] **左侧「其他页面」改成三组两列；根路径直接落到「我自己的世界」** — R237 落地。
      用户三句话：「左侧红框里边是不是要调整下，太乱了」「默认情况下是不是应该直接在我自己的世界里」「这个是不是没啥用」。
      结论：这块 20 条里有 12 条只此一处能进，不是没用，是没归类 ——「世界 / 创作 / 业务与系统」三组、组内两列，
      行高 30→26 px，整块 630→344 px；`.morebox` 加 `max-height:calc(100vh-320px)` 自滚动；
      `#hudNav` 加 `padding-bottom:26px`（底栏也 fixed，不加列表末行被压 20 px）；`.grow` 挪到列表之后，删掉「设置」下面的空洞。
      `app/main.py::root()` 由返回 `home.html` 改为 307 → `/hud/universe3d.html?enter=1`；
      `universe3d.html` 新增 `wantHome`，落在 `defaultWorldId` 的出生点地表（世界没建好就留星图），并把 `wantHome` 并进 `LAND_FAST`（下潜 0.05 s，秒到地面）；
      `nav.js` 主菜单首位加「我的世界」、`isOn()` 按 `href.split('?')[0]` 比文件名。首页退成二级页（菜单第二项仍可进）。
      `scripts/r237_nav_groups.py` 10/10；`pytest -k "chain or mail or addr or site or hud or nav"` 78 passed。
      `docs/R237_REPORT.md`。仍留：若「这个」指的是某一条（最像「工作台概览」），下一轮摘掉；落点是否改成「我的星球」待定。
- [x] **左侧菜单常驻（连 3D 世界页也不隐藏）+ 浮窗内点外链不再弹浏览器** — R238 落地。
      用户原话：「工作台页面左侧菜单要保持存在，现在好多页面都是不显示左侧菜单栏」「都要在这个工作台中展示内容不要弹出浏览器」。
      ① 24 个一级页里只有世界页把导航干掉了（R112 的 `body.scene-shell #hudNav{display:none!important}`），
      R237 之后默认落地正是这页，所以每次打开都点不到菜单 —— 删掉该规则，顶栏由 `shiftEdgeLayers()` 让位，
      页面自己的左侧面板起于 left:224 不与 208 px 导航打架。
      ② R221 的外链接管只在非嵌入页加载，浮窗内（iframe）点 `target=_blank`/站外链接仍会弹真浏览器标签 ——
      `nav.js::loadWin` 在嵌入模式改为装一层转发：点击/`window.open` 统一转交父页面 `WBWin.openUrl()`，
      父页 win.js 是 defer 所以到点击时才取 `window.top.WBWin`；浮窗内仍不造第二份侧栏。
      `scripts/r238_nav_always.py` 5/5（24 页导航在、无遮挡、世界页落地仍有菜单、普通页与浮窗内点外链均不出浏览器）；
      `pytest -k "chain or mail or addr or site or hud or nav"` 78 passed。`docs/R238_REPORT.md`。
      仍留：`/static/app.html` 是另一套浅色外壳（是否退出菜单待定）；世界页窄屏让位未验。
- [x] **出块探测不被 hung 对端拖住 + 观察者一键复权** — R239 落地。
      ① `PROBE_TIMEOUT=1.2` + `_probe_many` 并发探 + `_http_json_soft` 1.5 s 短缓存，
      一块里对同一台只问一次；黑洞对端（端口在听、不回包）下 `POST /api/chain/seal` 实测
      1.24–1.28 s，链 1→6 照常长高，3 次 `expected=B` 全被 A 接管（`peer_unreachable`）。
      ② 新端点 `POST /api/chain/gov/promote`（404 `unknown_node` / 400 `not_an_observer`），
      `liveness` 多返 `observers`，节点页出「观察者」段与「提议升回验证者」按钮，
      本机角色按钮被 409 挡住时自动替用户提复权提案。降级→复权全流程 applied #11 → #15 落地。
      `scripts/r239_probe_promote.py` 24/24 ALL PASS；`pytest -k "chain or mail or addr or site or hud or nav"`
      78 passed。`docs/R239_REPORT.md`。
      仍留：复权不清零 miss 计数（刚复权就可能被建议再降级）；1.2 s 探测只在本机 loopback 验过，
      跨公网要按 RTT 自适应；无自动复权策略。
- [x] **邮件工作台补成 Foxmail 级客户端** — R240 落地。
      ① 后端 `app/mail_workbench.py`（≈700 行）：系统夹做视图（收件箱/已发送/草稿/垃圾箱/星标/带附件/全部），
      只有自定义夹落 `mail_folders`；会话 id 三级退回（References 根 → msgid → `s:<规范化主题>`）；
      `mail_msgs` 补 `folder_key/starred/thread_id/draft_json/in_reply_to/refs/deleted_at/rules_at` 并灌 FTS5。
      中文搜索按「汉字逐字插空格 + 短语查询」切词，`对账单`/`工时费`/`bill` 均命中（`unicode61` 把整串中文当一个词是坑）。
      ② `app/mail_workbench_api.py` 19 个端点：folders / box（folder+q+unread+starred+has_att+threads）/ thread /
      flags / move / batch / trash / purge / quote / eml 导出 / unread / drafts(+send) / rules(+run,dry_run) /
      import(+import_json) / **send_rich**（抄送+密送+附件+HTML）。`mail_api._after_ingest` 在 IMAP/POP3/SMTP
      落库后统一补 folder_key + 线程 + FTS；`_smtp_send` 加 `bcc`（只进信封不进头）。
      ③ 前端 `hud/mail.html` + `hud/mail.js` 重写：三栏（218/376/1fr），左文件夹树（含「新文件夹」内联输入、自定义夹 ✕），
      中列表（未读/星标/附件三 chip + 会话开关 + 搜索 + 批量条），右正文（会话条 + 回复/全部回复/转发/星标/移到/删除/导出 .eml），
      写信框（抄送/密送/附件/存草稿/5 s 自动草稿/Ctrl+Enter），规则弹窗（条件×动作 + 看命中 + 立即执行）。
      `scripts/r240_ui.py` 18/18 ALL PASS（导入 4 封 .eml 造数据后逐条断言）；`pytest -k "chain or mail or addr or site or hud or nav"`
      88 passed。`docs/R240_REPORT.md`。
      仍留：真机 IMAP 多文件夹树 / IDLE 推送 / 服务器端已读·移动回写 / 垃圾判定未做（现在全为本地视图，不同步回服务器）；
      导入逐文件串行；无按账号多套签名。
- [x] **「进入 3D 世界」在工作台里开，不再弹浏览器窗口** — R241 落地。
      ① `hud/win.js` 新增 `openWorld()`（并导出 `WBWin.openWorld`）：按 `--wb-side-w`(208) 算几何，
      世界铺在内容区（左 216 / 上 8 / 右·下各留 10·26），左侧站导航照旧可见；同一时刻只留一个世界，
      再点就升到最前并换 `iframe.src`。`open()` 对新窗有 `innerHeight-80` 夹取，算完尺寸要再写一次
      `style.width/height`，否则底部漏出原页面一截。
      ② 全局点击委托里 `a[data-wb3d]` 最优先接管（排在 `target=_blank`/跨源判断之前）；
      `home.html`、`index.html`（三个入口）标上该属性，`nav.js` 的 `MAIN` 渲染时对 `universe3d` 开头项自动加，
      `composer.js` 的 `/世界` 命令改走 `WBWin.openWorld()`（无 WBWin 才退回整页跳）。
      浮层内仍走嵌入模式（子页摘掉自己的 `#hudNav`），不会套第二层导航；关窗不触发导航、原页状态保留。
      `scripts/r241_probe_3d_entry.py` 18/18 ALL PASS（三入口各：pages 1→1、`opens=0`、pathname 未变、
      `wins=1` 且 src 是 universe3d、`navW=208 gap=8`；首页那次等到 `__uni3d` 在，关窗后 wins=0 回原页）；
      `scripts/r238_nav_always.py` 仍 5/5；`pytest -k "hud or nav or site or chain or mail"` 87 passed。`docs/R241_REPORT.md`。
      仍留：浮层与宿主页同时吃 GPU（老机器掉到 ~5 fps，没做「进世界时父页降载」）；
      无「在整页打开世界」按钮；`site.html` 公开页独立打开时仍是整页跳（不在工作台里，保持不变）。
- [x] **左侧菜单收成三组 14 项 + 撤下六页 + 门牌号链看得见 + 插件市场真的能装** — R242 落地。
      ① `hud/nav.js`：`GROUPS` 换成「世界 6 / 创作 4 / 系统 4」，每项带第三列白话说明（悬停 `title`），
      商机(crm)、星图(universe)、驾驶舱(index)、微观(micro)、加工仿真(machining)、意识体(entity) 一并撤出菜单；
      底栏「未登录」改「本机操作者」（本机信任下链/市场本来就能用，写"未登录"是错的）。
      ② 新增 `hud/js/retired.js`：撤下的六页保留可达（老书签不 404），但页顶压一条「这页是什么、搬去哪了 →」；
      `hud/` 目录地址（static `html=True` 兜到 index.html）按 index 认。
      ③ 门牌号链「什么都看不到」的真因是两个：`POST /api/chain/seal` 无登录回 401 `login_required`；
      且池子空时 `seal` 只回 `nothing_to_seal`，链高永远 0。改法：`app/local_trust.py`（回环地址 + `WB_LOCAL_TRUST!=0`
      → 固定本地账号 `local`），`chain_api._uid` 走它；`chain_core.seal` 在「链高 0 且池子空」时封**创世块**，
      内容是本节点合规备案（`ensure_filing`：服务名/运营者/地域/留存天数，真实登记，不是演示数据）。
      `hud/chain3d.html` + `hud/js/chain3d.js` 新增空态引导卡（铸第一块 / 去邮件页 / 登记门牌号）与 `toggleEmpty()`；
      `api()` 补 `Authorization: Bearer`，登录态下不再 401。
      ④ 插件市场空白同样是两个真 bug：`app/plugins_api.py` 与 `app/tenant_api.py` 一起 **import 失败**
      （`current_user_or_local` 未定义 → `_autoload_routers` 静默跳过 → 13 条插件路由全没挂上）；
      `tenant.py` 补 `current_tenant_or_local`→`tenant_or_local` / `require_role_or_local`，无会话时自动给本机操作者
      建个人租户（走既有 `ensure_free_tenant`，`data_residency='cn'`）。`hud/market.html` 加类型筛选、搜索、
      已装/可更新状态、审计跳转。
      取证：`scripts/r242_ui.py`（导航三组文本 + 链 1 块 + 市场 1 行可装）、`scripts/r242_empty.py`
      （空态 flex → 点按钮 → 块 1 → 空态 none；`/hud/` 撤下说明条）、`scripts/r242_chain_flow.py`
      （#1 备案 / #2 门牌号 wasily@wb / #3 邮件锚定，3D 三个方块）、`scripts/r242_installed.py`
      （已装页显示 sim.demo + 审计 `registry_install`）；`pytest -k "chain or mail or addr or site or hud or nav or plugin or tenant or group"`
      149 passed / 2 failed（`test_r52_group_chat`、`test_r94_group_reply` 两条 AI 回复断言，**改动前 stash 复跑同样失败**，
      属既有环境问题）。`docs/R242_REPORT.md`。
      仍留：链上「创世块」只在链高 0 且池子空时补；`WB_LOCAL_TRUST=0` 可退回纯 Bearer 鉴权但没做开关 UI。

- [x] **复权后不清零缺席 + 探测超时按 RTT 自适应** — R243 落地。① `chain_core._role_since()` 取每个节点最近一次
      角色生效高度（`chain_gov_proposals.applied_height`），`liveness()` 与 `_absent_by_chain()` 的统计起点改为
      `max(窗口下界, 该高度+1)`，复权前的缺席不再算到它头上，节点页显示「自 #N 起统计」；② `chain_api` 按
      `scheme://host` 记 RTT 指数滑动平均，单次探测超时 = clamp(1.2 s, 2.5×RTT+0.6 s, 8 s)，失败升档（无样本封顶 2.5 s，
      保住 R239 的 hung 保护），「判缺席」那一探带 `confirm=True` → 首次失败再用 3 倍超时确认，两次都空才判不在；
      peers 接口回传 `rtt_ms`/`probe_timeout_ms`，节点页显示「来回 N ms · 探它最多等 N ms」。
      取证：`tests/test_r243_chain_fairness.py`（6 例）、`scripts/r243_chain_demo.py`、`scripts/r243_shots.py`、
      `docs/screenshots/r243-a-chain-12.png`、`r243-b-node-liveness.png`；回归 155 passed / 2 failed（同上两条既有 AI 断言）。
      `docs/R243_REPORT.md`。

- [x] **CNC 加工仿真从工作台整体删除** — R244 落地。删 `hud/machining.html`、`hud/machining.js`、`app/machining.py`、
      `app/machining_api.py`（`/api/machining/catalog|plan|check|path` 四条接口）与三个只服务它的旧取证脚本；
      `/hud/machining.html` 保留一条 307 → 首页的路由，老书签不撞 404；`hud/js/retired.js` 去掉「加工仿真」条目
      （六页撤下口径改五页）。`tests/test_hud_shell.py` 新增 `test_machining_is_gone_not_just_retired`
      （文件不存在 + 307 + 两接口 404）。取证：`scripts/r244_audit.py`、`docs/screenshots/r244-a-home-nav.png`；
      回归 159 passed / 2 failed（既有 AI 断言）。`docs/R244_REPORT.md`。

- [x] **状态页搬进工作台 + 左侧菜单全站补齐** — R245 落地。新建 `hud/status.html`（深色外壳、左侧导航、
      六张卡：服务本身/后台任务/外部通道/实时通道/二次验证/工单 SLA，每卡一句白话说明，刷新 + 15 s 自动刷新，
      原始 JSON 折进 details）；`/status.html` 与 `/static/status.html` 两条 307 → `/hud/status.html`；
      删 `web/status.html`，`web/app.html` 三处链接改指新址，`app/tickets_sla.py` 工单 link 改 `#ticket-N`；
      `hud/nav.js` 系统组新增「运行状态」；`hud/pay.html`、`hud/site.html` 补 `<nav id="hudNav">` + nav.js
      （此前是仅有的两个没菜单的 hud 页）。测试：`test_hud_shell.py` PAGES 14→25，新增「老地址 307」「hud 每页必须有菜单」
      「写了 target=_blank 必须引 nav.js」三条；40 passed。取证：`scripts/r245_status.py`（0 个 hud 页缺菜单、
      307 全通过、菜单宽 208 px、任务 9/9、通道 9 行）、`docs/screenshots/r245-a-status.png`；回归 184 passed / 2 failed（既有 AI 断言）。
      `docs/R245_REPORT.md`。仍留：`web/` 下 app.html/admin.html/inbox.html/invoices.html 等浅色独立页尚未收壳。

- [x] **工单整套删除（真删，非撤下）** — R246 落地。用户口径「工单没意义」。删 `app/tickets_sla.py`、
      `app/oncall.py`、`app/oncall_api.py` 与三份测试（`test_ticket_sla/test_notify/test_oncall`）+ `scripts/r203_be.py`；
      `admin_api` 六条 ticket 路由与 `tasks_boot` 的 `ticket_sla_sweep` 一并移除（后台任务 9→8）；
      前端删 `web/app.html` 工单入口与整页、`web/admin.html` 工单面板、`hud/status.html` 「工单 SLA」卡与 `loadSla()`。
      对账差异改记在 `settlement_reconciliations` 本身（状态 `diff` + `ref_type=settlement_recon` 站内信，
      批次级去重），处置不再关闭工单；统计键 `open_reconcile_tickets` → `open_diff_recons`，列表 `priority` 由差异幅度现算。
      新增 `tests/test_r246_no_ticket_feature.py`：模块不存在 / 七个老接口 404 / 无 ticket 后台任务 /
      hud 与 web 无「工单」字样 / 差异仍记录不建单（5 例全绿）。取证 `scripts/r246_audit.py`（8057：五接口全 404、
      任务 8/8、状态页六卡无「工单」、导航 208 px）、`docs/screenshots/r246-a-status.png`。
      全量 `pytest tests -q` 886 passed / 38 failed，`git stash -u` 复跑同样 38 failed（均为环境依赖的既有失败，与本轮无关）。
      `docs/R246_REPORT.md`。库表 tickets/ticket_replies/ticket_events/oncall_roster 与历史迁移保留（死表，未 DROP，待用户点头）。

- [x] **财务国内/国外口径对齐** — R247 落地。新增 `app/tax_rules.py`（11 辖区税率表/是否价内/发票必备字段/单张限额、
      `split_tax()` 用 assert 钉死 `net+tax==gross`，跨境 B2B 反向征收须填买方税号、中国跨境零税率、超百万拒开）、
      `app/fx.py`（`fx_rates` 取「不晚于业务日」最近一条、反向报价取倒数）、`app/invoice_doc.py`（票号走 `invoice_seq`：
      中国 8+8、国际 `INV-YYYY-000001`、红字加 R；红冲开**负数红字票**并兼容历史票）。
      `app/invoices_api.py` 重写（价税分离/币种/红冲/验真 8 字段 digest），`app/refund.py` 与 `redflush_retry_task`
      改调同一内核（退款真出红字票，不再只改状态）。新增 `app/finance_center.py` + `finance_center_api.py`
      （overview / tax rules / tax quote / fx 读写与换算，写汇率走 `finance:settle`+step-up）与
      `hud/finance.html`（现金头寸 / 发票与红冲 / 税率试算器 / 汇率 / 对账与合规清单），导航新增「经营 › 财务、收银台」。
      迁移 `119_fin_tax_fx.sql`（invoices +18 列、`invoice_seq`、`fx_rates` + 9 条种子汇率）。
      新增 `tests/test_r247_finance.py`（18 例），`tests/test_refund_idempotent.py` 按新口径改写，
      `tests/test_hud_shell.py` PAGES + `finance`。取证 8059：`docs/screenshots/r247-a-finance.png`、
      `r247-b-tax-eu.png`（0% + Reverse charge）、`r247-c-tax-cn.png`（938.05+121.95=1,060.00）、
      `r247-d-compliance.png`（对账平 + 七项全满足）。`docs/R247_REPORT.md`。
      未接：税号正则校验、真实税局/Peppol/Fatoora 上报、真实汇率源、出口免抵退计算。

- [x] R248 邮箱驱动对话：往来邮件即对话（`mail_convs`/`mail_conv_msgs` 只存索引，正文永远指向 `mail_msgs`）；AI 回信走真 SMTP 并落「已发送」，发失败也留痕；默认只回主题带 `[WB]` 的信，白名单为空则谁都不回，同一对话到 `max_turns` 停（防机器人互回）；后台 `mail_driver_sweep` 按 `interval_sec` 节流。设置页「邮件账号」升级为可增删检测收信，「外观」加「打开工作台先到」，新增「邮箱驱动对话」卡；新页 `hud/mailchat.html`（导航新分组「沟通」）。
  未接：真公网 SMTP（需用户授权码）、多账号分流、附件不进 AI 上下文、设置页「服务」卡仍只读。

- [ ] WebRTC 串流（`aiortc`）替代 WebSocket 中继
- [ ] 世界编排器（多 world 传送门、结算/掉落物）
- [ ] Rapier 物理与 LOD 联调、移动端性能预算
- [ ] 多节点 DHT 真实路由与 NAT 穿透


