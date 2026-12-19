## 变更说明

<!-- 一句话说明这个 PR 做了什么 -->

## 类型

- [ ] 新插件（附 registry 片段）
- [ ] 运行时 / 沙箱
- [ ] 前端 HUD / ViewMode / 市场
- [ ] 文档 / 测试

## 插件 PR 必填

| 字段 | 值 |
|---|---|
| plugin_id | |
| version | |
| type | sim / view / asset / tool |
| permissions | |
| sha256 | |
| signature | |
| public_key | |
| min_wb_version | |

## 自检

- [ ] `python -m cli.wb_plugin validate <插件目录>` 通过
- [ ] `python -m pytest -q` 全绿
- [ ] 入口无 `sqlite3 / app.db / subprocess / eval`
- [ ] 客户端无 `eval( / new Function( / document.write(`
- [ ] `on_tick` 5s 内返回，越权路径返回错误而非抛栈
- [ ] 新增迁移（如有）幂等，未修改已应用的旧迁移

## 验收步骤

```bash
# 在这里写可复现的 curl / 浏览器步骤
```
