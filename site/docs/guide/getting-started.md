# 快速开始

## 1. 准备

```powershell
cd D:\wasily-work\ai-workbench
.\.venv\Scripts\python.exe -V      # 3.12.x
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

数据库默认落在 `%USERPROFILE%\.ai-workbench\index\metadata.db`。

## 2. 迁移

```powershell
.\.venv\Scripts\python.exe scripts\migrate.py
```

迁移幂等：`duplicate column name` / `already exists` 会被跳过；返回 `applied / skipped / failed` 三个数。
当前版本覆盖 001–058（052 不存在），`/api/health` 的 `schema_versions` 为已应用条数。

## 3. 启动

```powershell
Start-Process .\.venv\Scripts\python.exe -ArgumentList '-m','app.main' -WorkingDirectory 'D:\wasily-work\ai-workbench' -WindowStyle Hidden
curl http://127.0.0.1:8000/api/health
```

> 停止服务不要用 `scripts\stop.ps1`（会杀全部 python）。用端口定位：
> `Get-NetTCPConnection -LocalPort 8000 -State Listen` 取 PID 后 `Stop-Process`。

## 4. 常用页面

| 路径 | 说明 |
| --- | --- |
| `/status.html` | 状态、迁移版本、后台任务、通道 |
| `/login.html` → `/static/app.html` | 主工作台（需会话） |
| `/admin.html` / `/inbox.html` / `/invoices.html` | 审批 / 收件箱 / 发票 |
| `/hud/` | 驾驶舱；`/hud/universe.html` 星图；`/hud/control.html` PC 控制 |
| `/site/` | 讲解站 |

## 5. CLI

```powershell
& '.\.venv\Scripts\python.exe' cli\wb.py status
& '.\.venv\Scripts\python.exe' cli\wb.py ask "最近的工单超时"
& '.\.venv\Scripts\python.exe' cli\wb.py capture "https://example.com" --title "示例"
& '.\.venv\Scripts\python.exe' cli\wb.py search "报价" --k 5
& '.\.venv\Scripts\python.exe' cli\wb.py scan "D:\docs"
```

安装为控制台脚本（可选）：`pip install -e .` 后直接 `wb status`。

## 6. 回归

```powershell
Remove-Item -Recurse -Force "$env:TEMP\ai-workbench-test" -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe -m pytest -q
```
