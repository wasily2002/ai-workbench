# 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `WORKBENCH_WORKSPACE` | `~/.ai-workbench` | 数据根目录 |
| `WORKBENCH_ROOTS` | 空 | 允许扫描的根目录（逗号分隔） |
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
| `ESIGN_PROVIDER` / `INVOICE_PROVIDER` / `REALNAME_PROVIDER` / `SETTLEMENT_PROVIDER` / `REGISTRATION_PROVIDER` / `NOTARY_PROVIDER` | `mock` | 合规侧通道 |
| `FIELD_ENCRYPTION_KEY` | 空 | 字段加密密钥（base64 32B），为空则本地生成 |
| `BACKUP_ENCRYPTION_KEY` | 空 | 备份加密密钥 |
| `SESSION_TTL_HOURS` | `72` | 会话有效期 |
| `MAX_FAILED_ATTEMPTS` / `LOCK_MINUTES` | `5` / `15` | 登录锁定策略 |
| `ALLOW_X_USER_ID` | `false` | 是否信任 `X-User-Id`（仅开发） |
| `ALLOW_OVERSEAS` | `false` | 是否允许境外 endpoint |
| `ALLOWED_ENDPOINT_DOMAINS` | 空 | 出境白名单域名 |
| `NEIGHBOR_NODES` | 空 | 邻居节点 |
| `ANCHOR_URL` / `ANCHOR_TOKEN` | 空 | 锚定服务 |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASS` / `SMTP_FROM` | 空 | 邮件 |
| `COMPUTE_AUTO_BILL` / `COMPUTE_PROVIDER_TOKEN` | `false` / 空 | 算力计费 |
| `OFFSITE_BUCKET` | 空 | 异地备份目录 |
| `STREAM_MODE` | `mock` | 串流模式 |
