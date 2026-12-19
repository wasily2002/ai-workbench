# CLI：`wb`

`cli/wb.py` 只用标准库（urllib），不依赖 httpx，因此任何装了 Python 3.10+ 的机器都能跑。

```powershell
python cli\wb.py --help
python cli\wb.py status
python cli\wb.py ask "工单 SLA 超时"
python cli\wb.py capture "https://example.com/a" --title "示例" --content "# 正文"
python cli\wb.py search "报价" --k 5
python cli\wb.py scan "D:\docs"          # 扫目录建索引
python cli\wb.py import "D:\docs\a.pdf"  # 单文件导入
python cli\wb.py worlds
python cli\wb.py usage
```

## 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `WB_ENDPOINT` | `http://127.0.0.1:8000` | 服务地址 |
| `WB_TOKEN` | 空 | Bearer token |
| `WB_TENANT` | 空 | `X-Tenant-Id` |
| `WB_USER` | 空 | `X-User-Id`（服务端开启 `ALLOW_X_USER_ID` 时有效） |

## 安装为命令

```powershell
.\.venv\Scripts\python.exe -m pip install -e .
wb status
```

`pyproject.toml` 里 `[project.scripts] wb = "cli.wb:main"`。

## 退出码

`0` 成功；`1` 请求失败（HTTP 非 2xx，错误体打到 stderr）；`2` 参数错误。
