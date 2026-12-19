# 常见问题

**首页打开是空白？**
`/` 返回 `web/app.html` 外壳，内容区依赖登录会话。先访问 `/login.html` 登录，或直接用 `/status.html`、`/hud/`。

**`/api/health` 里 `schema_versions` 是几？**
是已应用迁移的条数。当前仓库覆盖 001–058（052 缺号），对应 57。新增迁移后数字会变，验收矩阵按文件数动态判定。

**`pytest -q` 偶发 `test_search_query` 失败？**
测试库 `%TEMP%\ai-workbench-test` 累积污染导致 FTS top-k 不含新件。删目录后重跑即可。

**服务起不来 / 端口占用？**
`Get-NetTCPConnection -LocalPort 8000 -State Listen` 取 PID，`Stop-Process -Id <PID> -Force`。不要用 `scripts\stop.ps1`。

**Windows 上 PC 控制执行 `echo` 报 WinError 2？**
`echo/dir/type/date` 是 `cmd` 内建命令，没有独立 exe。实现已对这四个走 `cmd /c`，并禁止 `& | > < ^ %` 与换行，等价于单条命令。

**MCP 起不来 / 工具只有 4 个？**
- `mcp` 2.x 把 FastMCP 改名为 MCPServer，会 `ImportError`；`requirements.txt` 已锁 `mcp>=1.2,<2`。
- 写工具（`create_file_via_mcp` 等 3 个）默认关闭，需 `MCP_WRITE_TOOLS=true` 才暴露，共 7 个工具。

**扩展抓取 401？**
扩展设置里的 token 与服务端 `WORKBENCH_API_TOKEN` 不一致；或服务端未开 `ALLOW_X_USER_ID` 且扩展没带 token。

**切换租户后看不到数据？**
业务表按 `tenant_id` 过滤，`X-Tenant-Id` 必须是当前用户所属租户；非成员返回 403。

**备份包校验失败？**
备份是双哈希（内容哈希 + 包哈希），校验时两者都要比对；改过任意字节都会失败。
