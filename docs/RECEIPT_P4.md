# P4 验收回执：去中心化插件市场

> 依据《AI Workbench v5.0 实施单》P4。前置：P1 `71928c7`、P2 `87593e3`、P3 `849bf64`。
> 日期：2026-12-19

## 1. 交付物

| # | 文件 | 说明 |
|---|---|---|
| 1 | `app/plugin_registry.py` | registry 加载（本地/HTTP）、semver 选版、sha256 校验、Ed25519 验签、zip 安全解包、manifest 校验、安装入账 |
| 2 | `app/plugins_api.py` | `GET /api/plugins/registry`、`POST /api/plugins/registry/install` |
| 3 | `workbench-registry/registry.json` | 样例 registry：`sim.demo` 0.1.0，`require_signature:true` + 公钥 |
| 4 | `workbench-registry/plugins/sim.demo-0.1.0.zip` | 由模板打包的 2.9KB 插件包 |
| 5 | `workbench-registry/README.md` | 字段说明、签名内容 `id@version:sha256`、发布流程、校验链 |
| 6 | `hud/market.html` | 市场页：registry 地址输入 / 加载 / 插件卡片（类型·签名·sha256 前缀）/ 安装 / 日志 |
| 7 | `cli/wb_plugin.py` | 新增 `pack`（zip + sha256）与 `sign`（Ed25519，输出 signature/public_key） |
| 8 | `docs/VERIFIED_PLUGINS.md` | 已验证清单（内置 2 个 + registry 样例 1 个）与收录标准 |
| 9 | `tests/test_plugin_registry.py` | 7 条：列表、签名安装、sha256 不符、签名无效、缺签名、zip 路径穿越、签名载荷格式 |
| 10 | `docs/screenshots/hud-market.png` | 市场页定妆（强制验签徽章、已签名、sha256 前缀） |

## 2. 安装校验链（实测）

```
GET /api/plugins/registry
→ {"ok":true,"name":"AI Workbench 官方样例 registry","require_signature":true,
   "public_key":"ae5ba0ae8188…","items":[{id:"sim.demo",latest:"0.1.0",signed:true,sha256:"922c4a56…"}]}

POST /api/plugins/registry/install {"plugin_id":"sim.demo"}
→ {"ok":true,"plugin_id":"sim.demo","version":"0.1.0",
   "sha256":"922c4a567bf3fd6d2c844932e0af28695990e5abe7b594b112c1dd908f64de77","signed":true}

POST /api/plugins/sim.demo/enable {world_id, config:{tick_seconds:5}}
POST /api/worlds/w_lib_t_d2336071/tick
→ fired:[{sim.clock,tick:377,elapsed_ms:100},{sim.demo,tick:377,elapsed_ms:104}]
```

失败分支（自动化）：`sha256_mismatch` / `signature_invalid` / `signature_missing` → **409**；`package_unsafe_path` → **400**。

## 3. DoD 核对

| 项 | 结果 |
|---|---|
| registry.json 结构含 id/versions(version,url,sha256,signature,author,license,min_wb_version) | ✅ |
| 安装流程：拉 registry → sha256 → 验签 → 下载 → 校验 manifest → 启用 | ✅（启用仍走用户手动 enable + 权限授权） |
| `/hud/market.html` 浏览/安装 | ✅ 截图 `hud-market.png` |
| 不做中心化审核 | ✅ 无审核接口；只有 `docs/VERIFIED_PLUGINS.md` 人工清单 |
| 沙箱兜底 | ✅ 安装前跑 `validate_manifest` + `validate_source`，`banned_api` 直接拒绝 |

## 4. 复跑

```powershell
cd D:\wasily-work\ai-workbench
.\.venv\Scripts\python.exe -m pytest tests\test_plugin_registry.py -q
python -m cli.wb_plugin pack workbench-plugin-template -o "$env:TEMP\t.zip"
# 浏览器：/hud/market.html?token=…&tenant=t_d2336071 → 加载 → 安装 sim.demo
```

## 5. 偏离与遗留

- **D15 只支持静态 registry**：无 DHT/联邦索引；registry 可托管在任意静态站点，`source` 支持 http(s) 与本地路径。
- **D16 无版本降级 UI**：`versions` 全量返回，安装接口支持指定 `version`，市场页只展示 latest。
- **D17 无自动更新检查**：`security`/`update` 徽章留到后续；当前靠“重新安装 + sha256/签名”保证一致性。
- **D18 签名私钥不入库**：样例私钥仅存在于本机 `%TEMP%\wb_registry_signing_key.pem`，仓库只含公钥；正式发布应使用离线密钥或 CI secret。
