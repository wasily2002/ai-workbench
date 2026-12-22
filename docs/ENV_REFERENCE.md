# 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `WORKBENCH_WORKSPACE` | `~/.ai-workbench` | 数据根目录 |
| `WORKBENCH_ROOTS` | 空 | 允许扫描的根目录（逗号分隔） |
| `WORKBENCH_FS_ROOTS` | 空 → `D:\wasily-work` + 进程工作目录（+ `~/.ai-workbench/ai_uploads` 若存在） | **副驾可读写的文件根**，Windows 用 `;` 分隔，POSIX 用 `:`。R61 决策：**不扩到整机**——副驾能改文件就必须有边界，根外路径、`..` 穿越、符号链接绕道一律拒绝；要把某个盘加进来，显式配这个变量，别改默认值。 |
| `WORKBENCH_NODE_ID` | `local` | 节点标识（同步/DHT） |
| `WORKBENCH_API_PORT` | `8000` | 监听端口 |
| `WORKBENCH_API_TOKEN` | 空 | 局域网 token；为空即开发模式 |
| `WORKBENCH_API_URL` | `http://127.0.0.1:8000` | 脚本访问地址 |
| `OLLAMA_URL` / `LLM_MODEL` / `EMBED_MODEL` | 见 config | 本地模型 |
| `MAX_SCAN_FILE_MB` | `50` | 单文件扫描上限 |
| `MCP_WRITE_TOOLS` | `false` | 是否开放 MCP 写工具 |
| `ALIPAY_PROVIDER` / `WECHAT_PROVIDER` | `mock` | 支付通道 |
| `ALIPAY_APP_ID` / `ALIPAY_SELLER_ID` / `ALIPAY_PUBLIC_KEY` / `ALIPAY_PRIVATE_KEY` | 空 | 支付宝参数 |
| `WECHAT_MCH_ID` / `WECHAT_APP_ID` / `WECHAT_APIV3_KEY` / `WECHAT_PLATFORM_CERT` | 空 | 微信参数 |
| `CALLBACK_MAX_SKEW_SECONDS` | `300` | 回调时间窗 |
| `MOCK_CALLBACK_SECRET` | 空 | mock 回调签名密钥（**预留 / 未实现**：当前回调仅校验时间窗与签名结构） |
| `ESIGN_PROVIDER` / `INVOICE_PROVIDER` / `REALNAME_PROVIDER` / `SETTLEMENT_PROVIDER` / `REGISTRATION_PROVIDER` / `NOTARY_PROVIDER` | `mock` | 合规侧通道 |
| `FIELD_ENCRYPTION_KEY` | 空 | 字段加密密钥（base64 32B），为空则本地生成 |
| `BACKUP_ENCRYPTION_KEY` | 空 | 备份加密密钥（base64 编码的 32 字节）；**优先于** `~/.ai-workbench/keys/backup.key`，生产必须显式设置，否则密钥随机器走、跨机恢复会失败 |
| `SESSION_TTL_HOURS` | `72` | 会话有效期 |
| `MAX_FAILED_ATTEMPTS` / `LOCK_MINUTES` | `5` / `15` | 登录锁定策略 |
| `ALLOW_X_USER_ID` | `false` | 是否信任 `X-User-Id`（仅开发） |
| `ALLOW_OVERSEAS` | `false` | 是否允许境外 endpoint |
| `ALLOWED_ENDPOINT_DOMAINS` | 空 | 出境白名单域名 |
| `NEIGHBOR_NODES` | 空 | 邻居节点 |
| `ANCHOR_URL` / `ANCHOR_TOKEN` | 空 | 锚定服务 |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASS` / `SMTP_FROM` | 空 | 邮件（本期**预留 / 未实现**：变量已读入 config，但无发信链路，站内通知走 `notifications` 表） |
| `COMPUTE_AUTO_BILL` / `COMPUTE_PROVIDER_TOKEN` | `false` / 空 | 算力计费（`COMPUTE_AUTO_BILL` **预留 / 未实现**：不做自动出账，仅有争议登记 `compute_disputes`） |
| `OFFSITE_BUCKET` | 空 | 异地备份目录（**预留 / 未实现**：本地加密备份已通，异地推送不在本期） |
| `STREAM_MODE` | `mock` | 串流模式（`webrtc` 需另装 `aiortc` 并配 STUN/TURN，本期不实现） |

