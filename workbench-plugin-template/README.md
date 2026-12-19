# Workbench 插件模板

最小可用的 sim + view 插件脚手架，配套 `docs/PLUGIN_SPEC.md`。

## 目录

| 文件 | 说明 |
|---|---|
| `manifest.json` | 插件清单：id/version/type/permissions/entry/config_schema |
| `plugin.py` | 服务端入口：`on_tick(world_id, now, config, ctx)` 只返回事件 |
| `client.js` | 浏览器入口：`WBPlugins[id] = {enter, update, exit, onInput, onWorldEvent}` |
| `.github/workflows/validate.yml` | PR 自动跑 `wb-plugin validate` |

## 校验

```bash
python -m cli.wb_plugin validate workbench-plugin-template
# 或安装后
pip install -e .
wb-plugin validate workbench-plugin-template
```

校验内容：必填字段、type 枚举、权限枚举、entry/client_entry 存在性、入口 AST 禁用 API（eval/exec/sqlite3/app.db/subprocess）、客户端禁用 API（eval / new Function / document.write）、manifest 规范化 sha256。

## 沙箱边界

- 服务端：`on_tick` 在独立 python 进程运行，5s 超时被杀并写 `plugin_events(tick_timeout)`；只能返回 `{events:[{event_type,payload}]}`，由平台写入 `world_events`。
- 浏览器：`client.js` 在 Web Worker 中加载，无 DOM；只能 `wb.api.get/post`（限 `/api/worlds/*/library/*`、`/api/worlds/*/events`）与 `wb.ui.mount(slot in {hud-left,hud-right,bottom})`。
- 权限默认最小：`read:world` + `emit:events`；`write:files`/`write:world`/`net:outbound`/`pc:control` 需用户授权并留审计。

## 打包

```
workbench-plugin-template/
├── manifest.json
├── plugin.py
└── client.js
```

发布到 registry 时计算 `sha256(manifest.json 规范化 JSON + entry 内容)`，参见 `docs/PLUGIN_SPEC.md` §9。
