# API 索引

统一前缀 `/api`。鉴权：`Authorization: Bearer <session token>` 或 `X-Workbench-Token: <WORKBENCH_API_TOKEN>`；
开发模式（`WORKBENCH_API_TOKEN` 为空）不校验。

## 系统
| 方法 | 路径 | 说明 |
|---|---|---|
| GET | /api/health | 健康检查（files / chunks / schema_versions） |
| GET | /node/info | P6-3 节点自述（protocol / capabilities / counts / schema） |
| GET | /node/peers | 邻居列表（DHT 登记 + NEIGHBOR_NODES 配置） |
| GET | /node/fetch?cid= | 按 sha256 内容地址取 blob（ETag / X-Content-SHA256） |
| POST | /node/announce | 邻居登记（别名 /api/dht/announce，附世界公告转发） |
| GET | /node/world/{id}/events | P6-5 导出可验证事件链（body_json 供对端重算） |
| GET | /node/world/{id}/verify | P6-5 本节点校验结论 + 分叉列表（仅供参考） |
| GET | /api/worlds/{id}/ledger | 账本头指针 + 校验结论 + 分叉（成员/同租户/public 可读） |
| GET | /api/worlds/{id}/ledger/events | 按 seq 增量导出账本事件 |
| GET | /metrics | Prometheus 指标 |
| GET | /api/providers/status | 服务商通道状态（provider / mode / configured / ready，9 个通道） |
| GET | /api/tasks/status · /api/tasks/registered | 后台任务计数 / 注册表（name / target / started） |

## 知识库
| 方法 | 路径 | 说明 |
|---|---|---|
| POST | /api/files/import | 导入单个文件并索引 |
| GET | /api/files/list | 文件列表 |
| GET | /api/files/{id}/versions | 版本列表 |
| GET | /api/files/{id}/versions/{vid}/chunk?chunk=n | 引用定位 |
| DELETE | /api/files/{id} · POST /api/files/{id}/restore | 软删除/恢复 |
| GET | /api/trash | 回收站 |
| POST | /api/import/scan · /api/import/directory | 目录扫描/批量导入 |
| GET | /api/search · /api/search/files · /api/search/diagnose | 全文/文件名/诊断 |
| POST | /api/ask | 带引用问答（必带 ai_label） |
| GET/POST/DELETE | /api/tags · /api/files/{id}/tags | 标签 |
| GET/POST | /api/collections | 集合 |

## 交易
| 方法 | 路径 | 说明 |
|---|---|---|
| POST | /api/commerce/orders | 创建订单（返回 out_trade_no） |
| GET | /api/orders · /api/orders/{id} | 订单查询 |
| POST | /api/payments/callback/alipay · /wechat | 支付回调（幂等） |
| POST | /api/invoices/issue · /api/invoices/{id}/red-flush | 开票/红冲（R247：按辖区规则价税分离、连续票号、红冲开负数红字票；中国红冲必须带 reason） |
| GET | /api/invoices · /api/invoices/{id}/verify | 发票查询/校验（verify 的 digest 覆盖 8 字段，只证库内未改动） |
| GET | /api/finance/overview | 财务总览（现金头寸/未开票已收款/发票汇总/对账/汇率缺口/合规清单） |
| GET | /api/finance/tax/rules · /api/finance/tax/rule?jurisdiction= | 辖区税率规则（11 辖区 + 14 币种） |
| POST | /api/finance/tax/quote | 税额试算（价内/价外、跨境 B2B 反向征收） |
| GET | /api/finance/fx · POST /api/finance/fx | 汇率查询 / 写入（RBAC `finance:settle` + step-up） |
| POST | /api/finance/fx/convert | 币种换算（不晚于 as_of 的最近一条汇率） |
| POST | /api/finance/refund · /api/finance/settle | 退款 / 分账（RBAC：`finance:refund` / `finance:settle`，无权限 403；开启 2FA 后需 body 带 `totp` 或 `backup_code`） |
| GET | /api/mail/driver · POST /api/mail/driver | 邮箱驱动对话配置（启用/触发方式/主题标记/白名单/间隔/轮数/签名） |
| GET | /api/mail/conv/list | 邮箱对话列表（含每条的「该不该自动回」判定与原因） |
| GET | /api/mail/conv/{id} | 一条对话的全部邮件（in/out + 是否 AI 写）+ 旁挂的 AI 会话 |
| POST | /api/mail/conv/{id}/reply · /ai | 人工回信 / 让 AI 回信（都走真 SMTP 并从「已发送」留痕） |
| POST | /api/mail/conv/{id}/toggle | 单条对话的 AI 开关 |
| POST | /api/mail/conv/ingest · /run | 归集新信（幂等）/ 立即跑一轮驱动（最后一封是来信才回） |
| GET | /api/ui/prefs · POST /api/ui/prefs | 界面偏好：打开工作台先到哪一页（world/home/mailchat），/ 的 307 按它走 |

## 合规
| 方法 | 路径 | 说明 |
|---|---|---|
| GET | /api/compliance/gate/order/{id} | 下单合规闸门 |
| POST | /api/compliance/packs · /packs/verify · /packs/{order_id}/build | 证据包 |
| GET | /api/snapshots/{id} · /verify | 快照查询/验签 |
| POST | /api/snapshots/{id}/anchor | 锚定 |
| POST | /api/esign/contracts · /{id}/sign · GET /{id}/verify | 电子签 |

## 数据集与算力
| 方法 | 路径 | 说明 |
|---|---|---|
| POST/GET | /api/datasets | 数据集 |
| POST | /api/compute/providers · /jobs · /jobs/{id}/schedule · /tasks/{id}/run | 算力市场 |
| GET | /api/compute/jobs · /tasks · /disputes | 查询 |
| POST | /api/compute/jobs/{id}/dispatch | 派发并跑完该 job 的 queued 任务（幂等，返回报告） |
| GET | /api/compute/jobs/{id}/report | 算力报告（任务明细 / 成功失败数 / units / 金额 / 结果 hash） |
| POST | /api/compute/disputes · /{id}/resolve | 争议 |

## 世界与串流
| 方法 | 路径 | 说明 |
|---|---|---|
| GET/POST | /api/worlds · /api/worlds/{id} · /api/universe/worlds | 世界 |
| POST | /api/stream/sessions · /{token}/close | 串流会话与计费 |
| GET | /api/stream/webrtc/capability · POST /offer | WebRTC 能力/协商 |
| WS | /ws/world/{world_id} | 世界实时通道（join / leave / state 广播；`?token=` 或 `?session=` 校验） |
| GET | /api/ws/rooms | 当前房间与在线连接数 |
| GET | /api/chain_snapshots | 已发布的链上快照（星体发布图，匿名可读，`limit`≤1000，按块高倒序） |
| GET | /api/worlds/{id}/chain_snapshot | 单个世界的链上快照；未发布 404 并返回 `derived` 描述符供客户端兜底 |
| POST | /api/worlds/{id}/chain_snapshot | 发布/刷新快照（需登录），写 `chain_snapshots` + 世界账本 `chain_snapshot_published` |
| GET | /api/worlds | 世界列表；每项含派生字段 `radius_km`（来自 `manifest.planet.radius_km`，缺省私有 2100 / 公开 3000）与 `radius_source`（`manifest`/`default`） |
| POST | /api/worlds/{id}/planet | 引擎提供者设置星体参数（`radius_km` 50–200000，可选 `gravity_ms2`/`atmosphere`/`ring`/`name`）；需 owner，写 `manifest.planet` + 账本 `planet_configured` |

## 账号与治理
| 方法 | 路径 | 说明 |
|---|---|---|
| POST | /api/auth/register · /login · /logout · /reset-request · /reset-confirm | 认证 |
| GET | /api/auth/me | 当前用户与角色 |
| POST | /api/auth/2fa/enroll · /verify · /disable | 两步验证 |
| GET | /api/auth/2fa/status | 2FA 状态 + 备份码剩余 + 是否需要 step-up |
| POST | /api/auth/2fa/backup-codes | 签发 8 枚一次性备份码（已开启 2FA 时需同时给 totp；轮换作废旧码） |
| POST | /api/auth/password | 改密（校验旧密码 + 二次验证，成功吊销全部会话） |
| GET/POST | /api/admin/approvals · /{id}/decide | 审批 |

## 站内通知
| 方法 | 路径 | 说明 |
|---|---|---|
| GET | /api/notifications · /api/notifications/count | 我的通知列表（`limit` / `unread_only`）/ 未读数 |
| POST | /api/notifications/{id}/read · /api/notifications/read_all | 单条已读（重复读 `changed:false`）/ 全部已读 |
| GET/POST | /api/admin/reports · /{id}/resolve | 举报 |

## 文件查看与 AI 整理（P7）
| 方法 | 路径 | 说明 |
|---|---|---|
| GET | /api/files/{id}/raw | 原始字节（inline，带 `X-Content-SHA256`、RFC5987 中文名）；`?download=1` 转 attachment |
| GET | /api/files/{id}/text | 已抽取正文（chunks 拼接，`limit` 默认 200000） |
| GET | /api/files/{id}/view-plan | 只协商：`viewer/installed/enabled/needs_install/alternatives`，无副作用 |
| POST | /api/files/{id}/view?auto_install=true | 缺查看器插件就装 + 授 `ui:mount` + 启用 |
| GET | /plugin-assets/viewer_client.js | 查看器客户端渲染器（插件清单 `client_entry`） |
| POST | /api/ai/organize/analyze | 只读扫描，返回带 `reason`/`confidence` 的整理建议 |
| POST | /api/ai/organize/apply | 按勾选的 `decisions` 执行，`dry_run` 可预演；写 `ai_organize_runs` |
| GET | /api/ai/organize/runs | 整理/自动装插件的可回溯历史（按租户隔离） |

> 上线提醒：以上四个文件接口均按租户校验，**跨租户一律 404**；详见 `docs/FILE_VIEWER.md`、`docs/AI_ORGANIZE.md`。

## 同步与备份
| 方法 | 路径 | 说明 |
|---|---|---|
| GET | /api/sync/pull · POST /api/sync/apply | 增量同步 |
| GET/POST | /api/nodes · /api/nodes/register | 节点 |
| POST | /api/backups · /api/backups/encrypted | 备份 |

## 本机文件编辑（R27）
| 方法 | 路径 | 说明 |
|---|---|---|
| GET | /api/fs/roots | 授权根目录 + 统计（edits / files_touched / bytes_written） |
| GET | /api/fs/list?path= | 列目录（目录在前，带 size 与 parent） |
| GET | /api/fs/read?path= | 读文本（上限 512 KB，二进制 415）：text / bytes / encoding / digest / truncated |
| POST | /api/fs/write | `{path, content, expect_digest?, actor?}`，先备份再写 + 审计；旧摘要 409 |
| POST | /api/fs/mkdir | 建目录（幂等） |
| GET | /api/fs/history?path= | 该文件编辑审计（倒序） |
| GET | /api/fs/find?name=&limit= | 按文件名在授权根里找（精确优先、mtime 倒序，带 `rel` 相对路径） |
| POST | /api/fs/rename | `{path, name}` 同目录改名；目标已存在 409、名字非法 400 |
| POST | /api/fs/move | `{path, dest_dir}` 换目录；同名已在 409 |
| POST | /api/fs/delete | `{path}` 软删进 `~/.ai-workbench/filedelete/`，返回 `trash` 与 `edit_id` |
| POST | /api/fs/restore | `{edit_id}` 从回收站放回；原路径被占 409、非删除记录 400 |
| POST | /api/ai/sessions/{id}/messages | 副驾含 `file.read` / `file.write` 技能（后者需确认） |
| GET | /api/ai/sessions?limit=&q= | 会话列表；`q` 同时搜标题与消息正文（R37） |
| PATCH | /api/ai/sessions/{sid} | `{title}` 改会话标题；空标题 400、不存在 404（R37） |
| DELETE | /api/ai/sessions/{sid} | 删会话（连消息与动作记录），返回删除条数；不存在 404（R37） |
| PATCH | /api/ai/sessions/{sid}/pin | `{pinned}` 置顶/取消；列表按 pinned 优先（R38） |
| POST | /api/ai/sessions/{sid}/truncate | `{after_id}` 删掉这条之后的全部消息（改问重发用）（R38） |
| POST | /api/ai/messages/{mid}/feedback | `{score: 1/-1/0}` 点赞/点踩/取消，落 `ai_messages.feedback`（R38） |
| POST | /api/ai/upload | multipart `session_id`+`file`，存 `~/.ai-workbench/ai_uploads/<会话>/`，上限 10 MB（R38） |
| POST | /api/ai/sessions/{sid}/stream | SSE：`plan/tool/delta/pending/done`；`{regen:true}` 重新生成（沿用上条提问、替换旧答案） |

## 自我进化（R28）
| 方法 | 路径 | 说明 |
|---|---|---|
| GET | /api/evolve/stats | 样本/成功/说法数、路由数、数据集行数、上次基准 |
| POST | /api/evolve/capture | 手工喂一条样本（外部 agent 也能喂） |
| POST | /api/evolve/scan?limit= | 从 ai_actions 回填历史样本 |
| POST | /api/evolve/demo-seed | 灌基准集说法（source=demo，演示管线） |
| POST | /api/evolve/learn | 重建路由 |
| POST | /api/evolve/eval | {learn:true} 先重学再跑基准，返回逐例对比与 digest |
| GET | /api/evolve/runs | 历史基准 |
| GET | /api/evolve/learning-set | JSONL（X-Dataset-Rows / X-Dataset-Digest） |

R28 补充（R29）：
| POST | /api/evolve/vectors?force= | 给路由建/刷新句向量索引（本机 GGUF） |
| GET | /api/evolve/vectors/status | 路由数 / 向量数 / embed 运行时状态 |

R30 补充：
| POST | /api/evolve/calibrate | 用 dev 10 例标定各工具 floor/margin，返回 global + tools + 表 |
| GET | /api/evolve/calibration | 当前标定表（`*` 为全局兜底） |
| POST | /api/evolve/eval | 追加 `cal_hits` / `clean_hits` / `splits{dev,test}` / 逐例 `cal_rejected` |

R31 补充：
| GET | /api/evolve/gaps | 缺口清单（status=open 默认，按撞见次数倒序） |
| POST | /api/evolve/miss | {text, guess_tool?, score?} 手工记一条缺口（同一句只累计 n） |
| POST | /api/evolve/gaps/{id}/expand | {tool?, n=3, apply=true} 先槽位化扩写（`slot:true`，参数随路由存下），失败退回纯文本并沿用原句参数（`degraded:true`）；返回 texts/added/slot/degraded/args/passes/ms |
| POST | /api/evolve/gaps/{id}/dismiss | 丢弃这条缺口 |
| GET | /api/evolve/gaps/{id}/triage | R33：判定该缺口是「该扩写(tool)」还是「该问人(ask)」，ask 带候选与问句 |
| POST | /api/evolve/gaps/{id}/assign | R33：{tool} 把缺口钉到用户选定的技能，triage 转 tool |
| POST | /api/evolve/gaps/{id}/expand | R33：自检全拒时返回 200 + ok:false + dropped[{text,score,best,why}]，缺口退回 ask |


R34 补充：
| GET | /api/evolve/hints?tool= | 词表：`seeded`（手写出厂）+ `hints[]`（从库学到的独有词，带 n/weight） |
| POST | /api/evolve/hints/learn?min_n=2 | 重学词表：扫路由库按工具统计「别的工具没有」的字与二元组，返回总数与 by_tool |
| GET | /api/evolve/triage/eval | 分级口径：`overall{right,wrong,ask}` + `splits{dev,test}` + 逐例 `verdict` |
| POST | /api/evolve/gaps/{id}/assign | R34：增 `learn`（默认 true），点选后把该句作为真样本入库并重建路由，返回 `filled`/`args` |

R35 补充：
| GET | /api/pc/roots | 控制台可访问根 + 是否来自默认值 + 允许的命令（未配 `PC_CONTROL_ROOTS` 时默认放开本仓库目录） |
R39 补充：
| GET | /api/ai/models | 本机权重清单：`models[{name,gb,current,vision}]` + `current` |
| POST | /api/ai/models/use | {name} 切换模型（模糊匹配；只改选择、下一条消息重载；找不到 404 `model_not_found`） |
R40 补充：
| POST | /api/ai/messages/{mid}/feedback | R40：body 增 `learn`（默认 true）。👍 → 记 `source=feedback` 样本并重建路由（已存在则把来源升级为 feedback）；👎 → 记负样本，无规划时补缺口；返回 `learn{captured,confirmed,tools,routes?,gap?}` |
| （配置） | OCR_WARMUP=0 | 关掉启动时的 OCR 预热线程（默认开） |
R41 补充：
| POST | /api/indoor/from_world | 宏观→中观：{world_id,building_key,label,kind,x_m,z_m} → 这栋楼的室内场景。同 (world,building,label) 复用同一 scene；`anchor{lat,lon,text,anchor_name}`、`geo{dist_m,bearing_text}`、`building{key,label,kind}`；`x_m/z_m` 非数字 400 `bad_offset` |
| GET | /api/indoor/nearest?lat=&lon=&limit= | 中观→宏观反查：库里带经纬的室内场景按距离排序（`dist_m`）；`|lat|>89.9` 或 `|lon|>180` → 400 `bad_latlon` |
| GET | /api/indoor/scenes/{id} | R41 起返回 `anchor` 与 `building`（手工建的楼是 null） |
R42 补充：
| POST | /api/worlds/{id}/planet | 增 `lat`/`lon`（成对，否则 400 `lat_lon_both_required`；超范围或非数字 400 `bad_latlon`）与 `anchor_name`（截 24 字），写 `manifest.planet` |
| POST | /api/indoor/from_world | R42：`plan` 增 `entry{cell,inside,outside,room,facing}` 与 `lift{x,y,floors,label}`；命中 R41 旧场景时按该楼自己的 seed/尺寸/层数补生成（不套默认 footprint） |
| POST | /api/indoor/scenes/{id}/route | R42：`from` 可用 `{"entry": true}` 表示「从南门进」，返回体带 `entry`/`lift` |
R42 副驾：
| （技能） | bldg.enter | 「进 main:3 号楼」→ 建/开这栋楼室内，kv 卡 + 可点 `/hud/indoor.html?...` 链接；`plan_any` 对 `bldg.enter`/`file.write` 走 `rules:strong`（进化路由尚无这类样本） |
R43 补充：
| POST | /api/micro/benches | {scene_id, room, floor?} → 幂等钉工位（`(scene_id, room)` 唯一）；400 `bad_scene_id`/`room_required`，404 `scene_not_found` |
| GET | /api/micro/benches?scene_id=&limit= | 列工位 |
| GET | /api/micro/benches/{id} | 工位 + `scene{...}` + `geo{text,anchor_name}`，供微观页面包屑 |
| POST | /api/micro/pick | 增 `bench_id`（404 `bench_not_found` / 400 `bad_bench_id`），任务表记 `bench_id` |
R43 副驾：
| （技能） | bench.pin | 「在房间5钉一张工位」→ 钉工位 + `/hud/micro.html?bench=` 深链；强意图走 `rules:strong` |

R44 补充：`GET /api/indoor/scenes` 每行多了 `dist_m`/`bearing_text`/`in_view`（距世界锚点，
`in_view = dist_m <= IN_VIEW_M`），返回体多 `in_view_m`（2 000 m）；无经纬的行三者均为 `null`。
室内页侧栏「最近进过的楼」用它做换楼与「视野外」标记。

R45：`GET /api/evolve/stats` 增 `negatives`（ok=0 样本数）、`neg_tools`（覆盖技能数）、
`neg_max`（单次最多扣分，0.35）。`POST /api/evolve/eval` 的行里 `how` 可能为 `vector-neg` /
`fuzzy-neg`，表示这条结论被负样本降过权；行内附 `penalty` 与最像的那句 `neg`。
| PATCH | `/api/ai/sessions/{id}/model` | R51 会话级模型：只改这条会话用的权重，`""` = 跟随默认 |
| GET/POST | `/api/group/groups` | R52 群聊：群列表 / 建群（自带「我」+ AI 助手） |
| POST | `/api/group/groups/{id}/messages` | R52 发群消息，只有被 @ 的 AI 成员回答 |
| `POST /api/group/groups/{gid}/stream` | R53 流式发消息（SSE：human/start/plan/tool/delta/pending/msg/end/done） |
| `POST /api/group/groups/{gid}/members/{mid}/confirm` | R53 确认执行上一次待确认的副作用（非待确认 → 409 nothing_pending） |
| `GET /api/group/presets` | R54 岗位花名册（7 个角色的职责与技能）；加人时 `preset` 优先 |
| `PATCH /api/group/groups/{gid}` | R56 改群名 / 话题 / 公告 |
| `PATCH /api/group/groups/{gid}/members/{mid}/rank` | R56 设 / 收回管理员（群主锁定 409） |
| `POST /api/group/groups/{gid}/upload` | R56 上传图片/文件，返回 media（图片带缩略图） |
| `GET /api/group/groups/{gid}/media/{name}` | R56 取群内媒体（限本群目录） |
| `GET /api/group/groups/{gid}/events` | R56 实时订阅该群（SSE：message / members / group_updated） |
| `PATCH /api/group/groups/{gid}/join-code` | R56 设 / 清面对面建群口令 |
| `POST /api/group/groups/join` | R56 面对面建群：同 4 位数字进同一个群 |
| `POST /api/group/groups/{gid}/messages/{mid}/revoke` | R57 撤回（本人 2 分钟 / 管理员 2 小时，留痕不删除） |
| `GET /api/group/groups/{gid}/unread` | R57 未读与 @ 我的数量 |
| `POST /api/group/groups/{gid}/read` | R57 已读位置（只进不退） |

### R59 群任务卡
- `POST /api/group/groups/{gid}/tasks` 建卡
- `GET /api/group/groups/{gid}/tasks` 列表
- `GET /api/group/groups/{gid}/tasks/{tid}` 详情 + 时间线
- `PATCH /api/group/groups/{gid}/tasks/{tid}` 改状态/负责人
- `POST /api/group/groups/{gid}/tasks/{tid}/claim` 让 AI 接手
- `POST /api/group/groups/{gid}/tasks/{tid}/notes` 随手记
- `GET /api/group/groups/{gid}/tasks/{tid}/prompt` 催办话术

### R60 搜索 / 待办我
- `GET /api/group/search` 搜群消息（q/gid/mid/kind/since/until/task_id）
- `GET /api/group/inbox` 待办我：我负责的任务 + 点了我的名
- `GET /api/group/groups/{gid}?around=<mid>` 只载入某条周围的历史片段

### R61 AI 成员设置 / 语音视频 / 群二维码 / 摘要
- `GET /api/group/groups/{gid}/members/{mid}/profile` 读 AI 成员设置（含可选模型与技能目录）
- `PATCH /api/group/groups/{gid}/members/{mid}/profile` 改名字/岗位/人设/技能/模型/温度/长度
- `GET /api/group/groups/{gid}/summary` 最新群纪要
- `POST /api/group/groups/{gid}/summarize` 立刻压一次（`use_model:false` 走抽取式）
- `GET /api/group/groups/{gid}/qrcode?base=` 群二维码 SVG + 口令 + 目标链接
- `POST /api/group/groups/{gid}/upload?kind=voice|video` 语音/视频（60MB 上限，hint 优先、后缀兜底）
### R62 真 LoRA
- `GET /api/lora/stats` 语料统计 + 训练栈 + 基座 + 适配器 + 最近任务
- `POST /api/lora/dataset` 重新构图 SFT 集（limit 8–5000）
- `GET /api/lora/dataset` 抽样预览
- `POST /api/lora/jobs` 开训（base_model/steps/lr/r/limit/name）
- `GET /api/lora/jobs` `GET /api/lora/jobs/{id}` 列表 / 详情（含日志）
- `POST /api/lora/jobs/{id}/cancel` 取消
- `GET /api/lora/adapters` 适配器列表
- `POST /api/lora/adapters/{name}/use` 设为当前模型
- `POST /api/lora/adapters/{name}/smoke` 真跑一句
- `DELETE /api/lora/adapters/{name}` 移除
### R63 AI 对话层四项
- `GET /api/ai/sessions/{sid}/usage` 上下文用量（chars / est_tokens / ctx_limit / pct / level）
- `GET /api/ai/sessions/{sid}/export?fmt=md|json` 会话导出（含工具调用、耗时、模型、来源；中文文件名）
- `GET /api/lora/eval/holdout` 固定留出集现状（条数 / 是否冻结 / 按来源分布）
- `POST /api/lora/adapters/{name}/eval` 在留出集上逐条真推理打分（body `{"limit":0}` 表示全量）
- `GET /api/lora/adapters/{name}/evals` 历史评测记录

### R64 支付接入层 / 路由提分 / 评测趋势
- `POST /api/pay/topup` 下充值单（group_id/member_id/cents/provider），余额此时不动
- `GET /api/pay/orders/{no}` 查单（状态机 created|paid|refunded|failed）
- `POST /api/pay/notify` 第三方回调，`X-Pay-Signature` HMAC-SHA256 验签，幂等入账
- `POST /api/pay/mock/pay` 沙箱收银台（走同一条回调；provider≠mock 时 403）
- `POST /api/pay/orders/{no}/refund` 退款（余额不足 409 balance_low，重复退 409 already_refunded）
- `GET /api/pay/ledger?group_id=&member_id=&limit=` 钱包流水
- `GET /api/pay/recon?day=YYYY-MM-DD` 对账（默认 UTC 当天；diff_cents 必须为 0）
- `GET /api/lora/adapters` 现在每个适配器附 `evals`（最近 6 次）与 `last_eval`
- `GET /api/lora/stats` 同上，另含 `evolve_samples` / 数据集行数
- `POST /api/lora/jobs` 新增 `init_adapter`：从这个适配器继续训（分段训练用）

### R64.1 分段训练（外部 runner + 断点续训）
- `GET /api/lora/runs?limit=` 分段训练进度（`lora_runs`：done_steps/seg/adapter_dir/last_loss/status/log）
- `GET /api/lora/runner/task` 计划任务是否已注册（`installed` 布尔 + `raw` 原始查询）
- `POST /api/lora/runner/install` 注册每分钟触发的 Windows 计划任务（落 `run_once.cmd`，绕开 /TR 261 字符上限）
- `POST /api/lora/runner/uninstall` 撤销计划任务
- `POST /api/lora/runs/{name}/once` 手动推一段（body `{target,steps,budget,base_model,lr,r,limit}`；锁被占返回 `skipped:"locked"`）
- `POST /api/lora/runs/{name}/pause` 暂停该 run（runner 看到 `paused` 即退出）

### R65 物理内核 + 意识体（存在 ≠ 被描述）
- `GET  /api/physics/planets` 行星预设（earth/moon/mars/giant/blackhole：g、大气密度、半径、辐照度、extreme）
- `POST /api/physics/scenes` 建场景（`planet` / `dt` / `weather{wind,rain_mm_h,g,air_density,sun_wm2}` / `bodies[]`），返回初态 hash
- `GET  /api/physics/scenes?planet=&limit=` 场景列表
- `GET  /api/physics/scenes/{id}` 场景 + 环境 + 当前 bodies
- `POST /api/physics/scenes/{id}/step` 推进 N 帧（body `{ticks,dt}`），返回 `state_hash/lowest_m/fastest_ms`，进度落库
- `DELETE /api/physics/scenes/{id}` 删场景
- `POST /api/physics/replay` 不落库直接跑（body 带 `ticks`，1–3600；0/超界 → 400），给"别人复算我的结果"用
- `GET  /api/entity/whoami` 我在这张存在图上的身份（`actor` = `did:wb:…` 或 `user:<id>`）
- `GET  /api/entity?world_id=` 我拥有的意识体
- `POST /api/entity` 注册/更新（同名 = 同一个 DID：`did:wb:e:<sha256(owner|name)[:24]>`）
- `GET  /api/entity/{did}/exists` **无需登录**：只回答在不在，不泄露 kind/name/owner
- `GET  /api/entity/{did}/observe?as=` 观察：public 放行 / owner 放行 / 有 active 链放行，否则 `403 not_observable:not_linked|private`；返回体带 EC-P256 `proof`
- `POST /api/entity/{did}/link` 建链（只有 owner；不能自链；写 `world_events` 的 `entity.link.granted`）
- `POST /api/entity/links/{id}/revoke` 撤链（写 `entity.link.revoked`）
- `GET  /api/entity/{did}/links` 链列表（含 `ledger_seq`）
- `GET  /api/entity/{did}/observations?limit=` 谁看过我 / 谁在未授权试探（被拒也留痕）
- `POST /api/entity/{did}/state` 改它自己的状态（仅 owner；观察方拿到的描述随之变化）
- 迁移：`096_physics.sql`（`physics_scenes`）、`097_entity.sql`（`entities`/`entity_links`/`entity_observations`）、`098_system_world.sql`（把 `w_default` 补成真实公开世界，否则建链的账本无法按世界校验）


### R249 文件管理器（Windows 资源管理器式 + AI 管文件 + 服务器导入）
> 前缀 `/api/fm`：这是「管一批条目」；`/api/fs` 仍是「改一个文件」（摘要校验/备份/审计），`/api/files` 仍是「传到图书馆」。

- `GET  /api/fm/roots` 授权根列表（含 `free/total` 与 `home`）
- `GET  /api/fm/list?path=&sort=&asc=&hidden=` 目录内容；返回 `entries[]`（name/path/dir/size/size_text/mtime/mtime_text/ext/kind/readonly）+ `breadcrumbs` + `counts{dirs,files,bytes}`
- `GET  /api/fm/stat?path=&deep=` 属性；目录给 `deep{bytes,files,dirs,partial}`（超 4000 文件标 `partial`，不假装数完）
- `GET  /api/fm/search?path=&q=&kind=&days=&min_size=&limit=` 名字（支持 `*?` 通配）/类型/时间/大小过滤，带 `scanned/truncated/ms`
- `GET  /api/fm/stats?path=` 各类型占用（`items[].text/pct` + `total_text/files/seconds`）
- `POST /api/fm/mkdir` `{path,name}`；`POST /api/fm/rename` `{path,name}`（**目录也支持**，`fs_edit.rename` 只收文件）
- `POST /api/fm/copy` / `POST /api/fm/move` `{sources,dest_dir,on_conflict=rename|skip}`；重名自动加 `(2)`，拒「搬进自己里面」
- `POST /api/fm/delete` `{paths}` → 移入回收站 `~/.ai-workbench/filedelete/`，回 `deleted[].edit_id`；目录整棵搬
- `GET  /api/fm/trash?limit=`；`POST /api/fm/restore` `{edit_id}`（目录也能还原）
- `GET  /api/fm/download?path=` 单文件；`POST /api/fm/zip` `{paths}` 内存打包（目录自动递归）
- `POST /api/fm/upload?dest=` 多文件（512 MB/个上限，同名加 `(2)`）
- `POST /api/fm/ai` `{text,scope}` → `{ok,steps[{action,label,args}],ask}`：**只出计划不执行**；听不懂回 `ask`
- `POST /api/fm/ai/run` `{steps}` → 逐步执行，每步回 `ok/error`
- `GET  /api/fm/conns` 远程位置列表（`proto=ftp|sftp|webdav`、`secret_set`、`sftp_ready`）；`POST /api/fm/conns`、`DELETE /api/fm/conns/{id}`
- `POST /api/fm/conns/{id}/test` 连一次并回 `ms/entries` 或真实错误
- `GET  /api/fm/conns/{id}/list?path=` 列远程目录（FTP 走 MLS ）；`POST /api/fm/conns/{id}/pull` `{remote_paths,local_dir,recurse}` **只复制到本地**（远程不删不改不移动；单次 ≤800 文件 / 2 GB）
- 副驾只读技能：`fm.list` / `fm.search` / `fm.stats` / `fm.plan`（全部 `side_effect=False`）
- 迁移：`121_fs_conns.sql`（`fs_conns`）

## R250 · 邮件页对齐 Foxmail（hud/mail.html + hud/mail.js）

- `GET  /api/mail/box?...&sort=date|unread|subject|from|size&asc=0|1` → 多 `has_more/offset/limit/sort/asc`
- `GET  /api/mail/signatures`、`GET /api/mail/signatures/default`
- `POST /api/mail/signatures` `{id?,name,html,is_default?}`；`DELETE /api/mail/signatures/{sid}`（删默认自动把最新一份顶为默认）
- `GET  /api/mail/suggest?q=&limit=` 收件人补全：contacts 优先 + 最近 2000 封 from/to 频次，回 `{email,name,kind:contact|history,hits}`
- `POST /api/mail/contacts/add` `{email,name}` → `{ok,id,existed}`；坏地址 400 `bad_email`
- `GET  /api/mail/att/{id}/inline` 附件就地预览（不带 attachment disposition，图片/PDF/文本可直接显示）
- `POST /api/mail/att/{id}/save` `{dir}` → `{ok,path,name,size_text}`；落盘复用 `files_manage._dedupe`（重名加 `(2)`）并 `fs_edit._record(action="mail_att_save")` 留痕；越权目录 400 `bad_dest`
- `GET  /api/mail/msg/{id}/headers` 邮件头 12 行（发件人/收件人/主题/时间/Message-ID/会话 ID/服务器 UID/所在账号/本地文件夹/大小/入库时间/带入回收站）
- `POST /api/mail/trash/restore` `{ids}` → `{ok,restored}`；`POST /api/mail/trash/empty` → `{ok,purged}`
- 发送侧补字段：`POST /api/mail/send_rich` 与 `POST /api/mail/drafts/{did}/send` 现在都落 `body_html`（发出去的是富文本，不是纯文本）
- 迁移：`122_mail_signatures.sql`（`mail_signatures`）

## R251 · 收壳 / 商机删除 / 本机信任开关

- `GET  /api/local-trust` → `{ok, enabled, source: setting|env|default, env, scope}`
- `POST /api/local-trust` `{enabled: true|false}` → 落 `settings.local_trust.enabled`，立即生效；非法值回 `{ok:false}`
- 旧浅色页跳转（307，表在 `app/main.py` 的 `_LEGACY`）：
  `/static/app.html`、`/app.html` → `/hud/home.html`；`admin.html` → `/hud/admin.html`（新页）；
  `inbox.html` → `/hud/inbox.html`；`invoices.html`、`compliance.html` → `/hud/finance.html`；
  `licensing.html` → `/hud/pay.html`；`rules.html` → `/hud/settings.html`；
  `index.html`、`dashboard.html` → `/hud/home.html`；`universe.html`、`world_runner.html` → `/hud/universe3d.html?enter=1`
- `/hud/crm.html` → `/hud/mail.html`（商机整套删除，接口 `/api/crm/*` 已 404）

## R258 · 门牌号邮件「攒几笔再出块」

- `POST /api/chain/mail/send` body 新增可选 `seal`（默认 `true`）——`false` 时只把 `mail_anchor` 押进内存池，不立即出块；
  返回新增 `skip_seal` 与 `pending`（当前池深）。攒几笔后 `POST /api/chain/seal` 一次封块，块内多笔交易 → Merkle 才有归并层。
- `app/chain_core.send_mail(..., seal_it=True)`：默认行为不变（发一封即出一块），老脚本/老页面不受影响。
- 前端 `hud/chain3d.html`（`hud/js/chain3d.js`）邮件页签：加「先攒着，稍后一起出块」勾选（`S.batchMail` 粘性，
  刷新面板不复位），并显示「现在有 N 笔已入池、还没出块」的提示。

## R261 · 邮箱附件「直接看内容」

- `GET /api/mail/att/{att_id}/view` —— 把附件拆成能直接看的结构化内容：
  `{ok, att_id, filename, mime, size, kind}`，`kind` ∈ `sheet`（`sheets[{name,rows,n_cols,truncated}]`）/
  `doc`（`blocks[{t,p|h|li|table}]`）/ `ppt`（`slides[{i,title,lines}]`）/ `text`（`{text,truncated}`）/
  `raw`（`raw_kind=image|pdf`，仍走 `/inline`）/ `unsupported` / `old_excel` / `parse_failed`；
  文件真丢了返回 200 + `{ok:false, error:"file_gone", hint:"…补拉附件…"}`（404 只在记录不存在时）。
- `POST /api/mail/att/{att_id}/refetch` —— 回 IMAP 重取这封信的原始报文，附件重新落盘；
  返回 `{ok, att_id(可能变), filename, file_ok}`（`INSERT OR REPLACE` 会换 id，前端要用新 id 再预览）。
- `app/mail_client.py`：`att_path()` 现在会在「库里绝对路径过期、文件其实还在当前工作目录」时
  按 `<WORKBENCH_WORKSPACE>/mail_atts/<msg_id>/<文件名>` 找回来并回写库；`repair_att_paths()` 幂等批量校正，
  在 `app/main.py` lifespan 启动时跑一次（R257 数据目录从 C 搬到 D 之后，8 条附件记录全靠这次校正复活）。
