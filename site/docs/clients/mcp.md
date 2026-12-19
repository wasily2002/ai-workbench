# MCP 工具

`app/mcp_server.py` 用 FastMCP（stdio）暴露工作台能力，客户端可以是任何支持 MCP 的助手。

## 开关

```powershell
$env:MCP_WRITE_TOOLS="true"     # 暴露 3 个写工具；不设则只有 4 个读工具
python -m app.mcp_server
```

## 工具清单（共 7 个）

| 工具 | 类型 | 作用 |
| --- | --- | --- |
| `search_knowledge` | 读 | 全文检索，返回命中分片与文件 |
| `get_file` | 读 | 按 id 取文件与当前版本信息 |
| `list_recent` | 读 | 最近导入 / 抓取 |
| `timeline_query` | 读 | 按时间窗聚合事件 |
| `create_file_via_mcp` | 写 | 导入本地文件（受 `WORKBENCH_ROOTS` 限制） |
| `create_capture_via_mcp` | 写 | 新建抓取（自动生成幂等键） |
| `add_tag_via_mcp` | 写 | 给文件打标签 |

每次写调用都落 `mcp_call_log`（工具名、参数摘要、结果摘要），便于审计。

## 依赖坑

`mcp` 2.x 把 `FastMCP` 改名为 `MCPServer`，`from mcp.server.fastmcp import FastMCP` 直接抛
`ModuleNotFoundError`。`requirements.txt` 已锁 `mcp>=1.2,<2`；升级到 2.x 需同步改 `mcp_server.py`。

## 自检

```python
import asyncio, app.mcp_server as m
srv = m.try_run_mcp()
print(len(asyncio.run(srv.list_tools())))   # 7（开启写工具时）
```
