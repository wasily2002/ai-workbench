# 已验证插件清单（VERIFIED_PLUGINS）

> 不做中心化审核。本文件只记录「在本仓库 CI + 本地验收中跑通过」的插件，方便用户判断风险。
> 收录标准：`wb-plugin validate` 通过、sha256 与签名校验通过、沙箱内 tick 无越权、审计事件正常。

## 内置

| 插件 | 类型 | 版本 | 权限 | 验证点 |
|---|---|---|---|---|
| `sim.clock` | sim | 1.0.0 | `read:world` `emit:events` | 子进程 tick、5s 超时审计、`clock_tick` 入 `world_events` |
| `view.fps` | view | 1.0.0 | `ui:mount` | 需授权后启用；前端识别后切 FPS 相机 |

## registry 样例

| 插件 | 类型 | 版本 | sha256 | 签名 | 说明 |
|---|---|---|---|---|---|
| `sim.demo` | sim | 0.1.0 | 见 `workbench-registry/registry.json` | Ed25519 | 模板派生，每 tick 写 `demo_tick` |

## 社区提交

1. 按 `workbench-plugin-template/` 起项目，`python -m cli.wb_plugin validate <dir>` 通过；
2. PR 附 registry 片段（id/version/sha256/signature/public_key）与插件源码；
3. CI `plugin-validate` 通过后，由维护者合入本文件。

未被列入本文件的第三方 registry 仍可安装（签名校验 + 沙箱兜底），但风险由用户自担。
