# 公证/存证对接

> 本文件为草案骨架，正式发布前须经律师审阅。

- 对接对象：公证处或可信时间戳服务。
- 提交内容：证据包 manifest hash 与快照哈希。
- 回执字段：notary_cert_no / notary_hash / notarized_at。
- 失败降级：本地 mock 回执并标记 provider_error。
