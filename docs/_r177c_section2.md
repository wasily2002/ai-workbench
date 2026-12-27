
## 六、R177c-2 补丁：真信附件、时间戳、并发锁

前三项都是「只有真信才会走到」的路径，用 163 真实收信一次跑出来的：

| 问题 | 现象 | 修法 |
|---|---|---|
| 附件入库锁死 | 第一封带附件真信入库即 `sqlite3.OperationalError: database is locked`——`_ingest_atts` 在 `_sync_pop3` 的写事务里又开了第二个 `get_conn()` 写同库 | `_ingest_atts(msg_id, atts, conn=None)`，调用方有事务就复用连接；两处 sync 调用改为 `conn=c` |
| 发信人解析 | `_smtp_send` 也用 `a.addr_spec`，Python 3.12 下 `AttributeError: 'tuple' object has no attribute 'addr_spec'`，发信直接失败 | 收件人改写 `_addr_list()` 再按逗号切 |
| 时间戳差 8 小时 | 自测信 `sent_at` 存成 `05:08Z`（真实 `13:08Z`），列表里被排到最后 | `parsedate_to_datetime` 对 `-0000`/缺时区返回 **naive**，`astimezone(utc)` 会按本机 +8 再减 8；新增 `_sent_at_of(msg)`，naive 一律先 `replace(tzinfo=utc)`，三处解析统一走它 |
| 收信量 | 「收信」按钮写死 `limit=30`，166 封的邮箱只进来 14 封 | 提到 `limit=120` |

### 真信附件端到端（自造 multipart → 真 SMTP 发出 → POP3 收回）
- 发出：`工序卡.csv` 248 B + `r177c-logo.png` 1.0 KB，`SEND OK`。
- 收回：`has_att=1`，`mail_atts` 两条 `text/csv 248B` / `image/png 1061B`。
- 下载：`GET /api/mail/att/18 → 200 248B`、`GET /api/mail/att/19 → 200 1061B`，字节数与源一致。
- 界面：`r177c-f-att.png` —— 正文上方「附件 2 个」，两条各带大小与「下载」按钮。

### 收信吞吐（真实 166 封服务器）
- `limit=120` 一次拉到 102 封新信，耗时 **11.0 s**（含解码 + 附件落盘 + 入库）。
- 再补一次 `limit=200` 把服务器剩余旧信补齐 53 封，库内共 **171～173 封**（含自测信），未读 77。
- 全程只 `RETR` 不 `DELE`，服务器一封未删。

截图：`r177c-a-list.png`（真信列表，时间已正确）、`r177c-f-att.png`（附件信）。
