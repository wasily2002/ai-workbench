# Workbench 插件 registry（样例）

去中心化市场的最小可用实现：静态 `registry.json` + 签名包，任何静态托管（GitHub Pages / S3 / nginx）都能当 registry。

## 目录

```
workbench-registry/
├── registry.json              # 索引：插件列表 + 版本 + sha256 + Ed25519 签名 + 公钥
└── plugins/
    └── sim.demo-0.1.0.zip     # 插件包（manifest.json 在根）
```

## registry.json 字段

```json
{
  "name": "AI Workbench 官方样例 registry",
  "require_signature": true,
  "public_key": "<ed25519 公钥 hex>",
  "plugins": [{
    "id": "sim.demo", "name": "示例仿真插件", "type": "sim",
    "author": "ai-workbench", "license": "Apache-2.0",
    "versions": [{
      "version": "0.1.0",
      "url": "plugins/sim.demo-0.1.0.zip",
      "sha256": "…",
      "signature": "<ed25519 签名 hex>",
      "min_wb_version": "0.5.0"
    }]
  }]
}
```

签名内容固定为 `"{id}@{version}:{sha256}"` 的 UTF-8 字节。`sha256` 是 zip 原始字节的摘要。

## 发布流程

```bash
# 1) 打包（输出 zip 与 sha256）
python -m cli.wb_plugin pack workbench-plugin-template -o plugins/sim.demo-0.1.0.zip

# 2) 签名（私钥不要提交到仓库）
python -m cli.wb_plugin sign workbench-plugin-template --key /path/to/key.pem
# 输出 sha256 / signature / public_key，填回 registry.json
```

## 安装校验链

`GET /api/plugins/registry` 拉索引 → `POST /api/plugins/registry/install`：

1. 按 `plugin_id` + `version` 选版本；
2. 下载 zip，**sha256 必须一致**，否则 `409 sha256_mismatch`；
3. `require_signature` 或带 `signature` 时 **Ed25519 验签**，失败 `409 signature_invalid`；
4. 解包（拒绝绝对路径 / `..` / 盘符，`package_unsafe_path`；上限 8MB）；
5. `validate_manifest` + 入口 AST 检查（`banned_api:*`）+ client entry 存在性；
6. 注册 `plugins` 行（`source=registry:<name>`）并写 `plugin_events(registry_install)`，manifest 内 `entry/client_entry` 改写为安装目录绝对路径；
7. 之后按常规 `enable` 流程授权/启用。

本次样例包的签名私钥只存在于维护者本机（`%TEMP%\wb_registry_signing_key.pem`），仓库只提交公钥。
