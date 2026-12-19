# 部署

## 形态一：单机常驻（默认）

- 进程：`python -m app.main`（uvicorn，0.0.0.0:8000）
- 数据：`%USERPROFILE%\.ai-workbench\index\metadata.db` + `files/` 对象目录
- 备份：`scripts/backup.py` 产出加密包（双哈希校验：内容哈希 + 包哈希）
- 日志：`logs/` 按天轮转，`/metrics` 暴露 Prometheus 指标

开机自启（计划任务）：触发器“登录时”，操作 `pythonw.exe -m app.main`，起始目录为仓库根。

## 形态二：内网多端

- 服务放一台常开机器，其余设备只用 Web / 扩展 / CLI 访问。
- CLI 指向：`WB_ENDPOINT=http://<内网IP>:8000`，配合 `WB_TOKEN` 与 `WB_TENANT`。
- 扩展 `options.html` 里填同一地址与 token，租户字段留空则用默认 `default`。
- 守护进程 `daemon/main.py` 负责节点身份（`~/.ai-workbench/node_id`、`node_token`）与 DHT 宣告。

## 形态三：反向代理

nginx 片段（HTTPS 由反代终止，WebSocket 需 Upgrade 头）：

```nginx
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_read_timeout 3600s;
}
```

注意：`/ws/worlds/...` 必须走同一条 `location`，否则 WebSocket 握手会 404。

## PC 控制（可选，默认全拒）

| 变量 | 作用 |
| --- | --- |
| `PC_CONTROL_ROOTS` | 允许访问的目录，逗号分隔；未设置即全部拒绝 |
| `PC_CONTROL_COMMANDS` | 允许的命令白名单，默认 `echo,dir,type,date` |
| `STEP_UP_2FA` | 开启后写文件与执行命令需带 `totp` |

审计表 `pc_control_audit` 记录每次动作，`GET /api/pc/audit` 与 HUD 审计面板可查。

## 单文件打包（未验证）

`scripts/build.ps1` 走 PyInstaller 生成 exe。本机未执行验证，交付前需在干净机器上跑一次冷启动测试。
