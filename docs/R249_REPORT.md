# R249 报告 · 文件管理器（Windows 资源管理器式 + AI 管文件 + 服务器导入）

本轮用户口径（原话）：

> 文件要实现和现代最新最完善的文件管理功能，通过 ai 可以进行管理。导入数据的方式参考服务器文件管理方式
> 例如 ftp 工具，但是用户页面就和 windows 的文件管理器一样查看，不要改变原始文件位置。

拆成四件必须做到的事，这轮四件都做了：

| 要求 | 这轮的结果 |
|---|---|
| 页面像 Windows 文件管理器 | `hud/files.html` 整页重写：位置栏（本机/网络位置/回收站）+ 地址栏面包屑 + 后退/前进/上一级 + 列表视图（名称/类型/大小/修改时间，点表头排序）+ 图标视图 + 多选（Ctrl 点选、Shift 连选、Ctrl+A）+ 右键菜单 + 拖拽上传 + 状态栏选中统计 |
| 现代、完善的文件操作 | 新建/改名（**目录也能改名**）/复制/剪切/粘贴/下载/打包下载/删除进回收站/还原/搜索（当前目录即筛、回车全树搜）/属性/预览/占用统计/上传 |
| 服务器文件导入（FTP 式） | 左侧「网络位置」可加 FTP / FTPS / WebDAV / SFTP；连上去列远程目录，勾选后**复制一份到本地当前目录**（远程不删不改不移动，本地同名自动加 (2)）——有真 FTP 往返取证 |
| 通过 AI 管文件 | 地址栏下方「🧭 说一句」：中文一句 → **列出具体步骤**（还没执行）→ 点「确认执行」才动；听不懂就明说听不懂，不猜 |

## 一、为什么不复用原来的 `hud/files.html`

原来的文件页是「左侧目录树 + 右侧 textarea 编辑器」，那是**改一个文件**的工具，不是**管一堆文件**的工具。
两件事混在一个页里，结果是：想批量删十个文件时，你得一个个点开再删。

所以这轮**分了工，没有合并**：

- **本页（`hud/files.html`）** = 管理一批条目：浏览、多选、批量复制/移动/删除、导入、属性、预览。
- **编辑单个文件** = 仍走 `/api/fs/*`（`fs_edit` 那套：摘要校验 + 备份 + 审计），编辑器在 AI 副驾里用；
  文件页双击文本文件会给只读预览，并提示「要改去副驾打开路径」。
- 审计表只有一张：两边写动作都落 `file_edits`，「谁在什么时候动了什么」不会分成两套账。

## 二、后端（新建 4 个模块 + 1 张表）

| 文件 | 行数 | 干什么 |
|---|---|---|
| `app/migrations/121_fs_conns.sql` | 24 | 远程位置表 `fs_conns`：只存「怎么连过去」（proto/host/port/user/`secret_enc`/root_path/tls/passive），**不存文件** |
| `app/files_manage.py` | ~500 | 管理核心：`list_dir`（带面包屑/计数/隐藏项过滤/四种排序）、`stat_path`、`deep_size`（超预算返回 `partial`，不假装数完）、`mkdir`、`rename`（补上 `fs_edit` 不支持的目录改名）、`copy_paths`/`move_paths`（重名加 (2)，拦「搬进自己里面」）、`delete_paths`（目录整棵进回收站）、`trash_list`、`restore`（目录也能还原）、`search`（通配 `*?` + 类型/时间/大小过滤 + 时间预算）、`type_stats`、`save_upload` |
| `app/files_manage_api.py` | ~230 | `/api/fm/*` 共 23 条路由（下面列） |
| `app/fs_conns.py` | ~430 | FTP/FTPS（stdlib `ftplib`，显式 `TYPE I` 才能读 SIZE）、WebDAV（`PROPFIND`/`GET`）、SFTP（`paramiko`）；`remote_list` / `test_conn` / `pull`（复制到本地，单次上限 800 个文件 / 2 GB） |
| `app/fm_ai.py` | ~230 | 中文指令 → 计划 → 执行：`plan(text, scope)` 返回**步骤数组**（每条带绝对路径与后果），`execute(steps)` 逐步执行并回每条结果 |
| `app/fm_skills.py` | ~80 | 给副驾补 4 个**只读**技能：`fm.list` / `fm.search` / `fm.stats` / `fm.plan` |

### `/api/fm` 路由

```
GET  /roots                        授权根 + 可用空间
GET  /list?path&sort&asc&hidden    目录内容（含 breadcrumbs/counts）
GET  /stat?path&deep               属性（目录给深统计，超预算标 partial）
GET  /search?path&q&kind&days&min_size
GET  /stats?path                   各类型占用
POST /mkdir | /rename              {path,name}
POST /copy | /move                 {sources,dest_dir,on_conflict}
POST /delete                       {paths}            → 进回收站，回 edit_id
GET  /trash   POST /restore        {edit_id}
GET  /download?path                单文件（FileResponse）
POST /zip                          {paths}            → 内存里打包 zip
POST /upload?dest                  多文件 multipart，同名加 (2)
POST /ai  POST /ai/run             出计划 / 执行计划
GET|POST /conns  DELETE /conns/{id}
POST /conns/{id}/test  GET /conns/{id}/list  POST /conns/{id}/pull
```

## 三、AI 管文件：为什么是「先出计划再确认」

文件操作的代价不对称：删错一个目录，没有「撤销键」能让你满意。所以：

- 副驾（对话流）里只有**只读**技能，能列、能搜、能统计、能出计划，**一个字都改不了**。
- 真要动手，去「文件」页把话贴进 AI 框 → 页面把计划摊开（`1 新建文件夹「图片」 2 把 1 个图片移进「图片」…`）→ 点「确认执行」才真动 → 每步单独回「✓ 完成 / ✗ 原因」。
- 解析用**确定性规则**（动词表 + 目录探路），不调模型：路径这种精确的东西，规则错了能复现、能改；模型错了只能重试。
- 拿不准时 `_find_one()` 落不到唯一路径 → 直接问「没找到「X」。名字要写全，或者先搜一下它在哪。」而不是猜一个同名文件去动。

支持的说法（实测过的都在这）：`新建文件夹 归档` / `把 a.md 复制到 归档` / `把 旧版 移动到 归档/2026` / `把 旧版 删除` / `把 整理 按类型整理` / `找 报价` / `统计占用`。

## 四、远程导入为什么不改原始文件位置

`pull()` 只做一件事：**从远程读，往本地写**。远程端没有任何 `DELE`/`RNFR`/`STOR` 调用，所以服务器的文件不会因为「导入」而少一个、改一点、挪一步；
本地这边同名冲突一律 `_dedupe()` 生成 `名字 (2)`，不覆盖你已有的东西。页面上这句话写在导入按钮旁边，不是只写在文档里。

## 五、测试与取证

| 项 | 结果 |
|---|---|
| `tests/test_r249_files.py` | **19 passed**（含：目录改名、重名不覆盖、搬进自己里面被拦、删除→回收站→还原目录、越界 403、AI 计划只出计划不动手、AI 听不懂要说听不懂、密码不外露、副驾技能无副作用） |
| `scripts/r249_check.py`（真动作 34 项） | **34/34** |
| `scripts/r249_ftp_check.py`（**真 FTP 服务器往返**） | **9/9**：起一个本地 `pyftpdlib`（2121），连上去列目录、拉单文件、再拉一次验重名加 (2)、拉整个子目录、验服务器文件一个不少、坏密码要 530 |
| 全量 `pytest tests -q` | **948 passed / 38 failed**（368.96 s）。基线 929/38，本轮 +19 全绿；38 条失败与基线同量同族：`test_fs_edit` 7 + `test_fs_ops` 10（`fs_edit` 在这台机把临时目录当危险根拒写）+ `ai_copilot*` 5 + `evolve*` 4 + `llama_cpp` 释放崩溃带出的 `ai_chat_r38`/`r42`/`r50`/`r53` + `r52/r54×2/r64×2/r71/r73/r74/r94`。逐条核过，没有一条由本轮文件管理器引起（`r64` 的 `ROUTER_TOOLS` 差集里带 `web.search`，是本轮之前就有的口径差） |
| 窄屏 760×900 实测 | 位置栏收窄、工具条横向滚动、列表隐藏「大小」列，不出横向滚动条（`D:\wbshots\r249m-narrow.png`） |

新增测试期依赖：`paramiko`（SFTP 能力）、`pyftpdlib`（只在取证脚本里起测试服务器，不是运行时依赖）。
装上 paramiko 之前 SFTP 会明确报「没装 paramiko，装完就能用」，不会假装连上了。

## 六、截图

- `docs/screenshots/r249-a-files-list.png` 列表视图全貌（左：位置/网络/回收站；中：地址栏 + AI 行 + 工具栏 + 四列表格 + 状态栏）
- `docs/screenshots/r249-b-multi-ctx.png` Ctrl 多选 3 项 + 右键菜单（预览/下载禁用态、删除标红）
- `docs/screenshots/r249-c-grid.png` 图标视图
- `docs/screenshots/r249-d-ai-plan.png` 「把 下载 按类型整理」的计划面板：8 步逐条列出 + 取消/确认执行
- `docs/screenshots/r249-f-add-conn.png` 添加服务器（FTP/WebDAV/SFTP）表单
- `docs/screenshots/r249-g-remote.png` **真 FTP**：左侧「老服务器 FTP」列出 `/pub` 下 3 项（大小正确 20 B / 65 B），勾选 2 项，「导入 2 项到当前目录」
- `docs/screenshots/r249-h-trash.png` 回收站：原名/类型/删于 + 每行「还原」

## 七、诚实的边界（这轮没做的）

1. **SFTP 只做到「连、列、拉单文件/一层目录」**，深层递归拉取会明确报「SFTP 暂不递归子目录」——没有偷偷降级。
2. **WebDAV 只支持 http/https**（不带 Digest 认证，只 Basic）。证书不自签校验友好配置。
3. **没有「彻底删除」入口**，这是刻意：回收站只增不减，要清空得自己删 `~/.ai-workbench/filedelete/`。
4. **上传单文件 512 MB 上限**，导入单次 2 GB / 800 个文件上限——本机工具，先防手滑。
5. **不支持 SMB/共享盘**（`smbclient` 未装，且用户口径是「FTP 那种」）。要 SMB 再说。
6. **AI 指令只认上面那 7 类**；「把去年的报价单都移到归档」这种带时间条件的还没做（能做，但要先定「去年」按文件时间还是文件名）。
7. **大目录首屏**：一次 `iterdir` 全量返回，实测 4 万文件量级还行，再大要改分页。

## 八、出来但不在本轮的（排队）

- `web/` 浅色独立页收壳（`app.html`「工作台概览」仍挂菜单）。
- 汇率真实源 / 四张死表 DROP —— 这两个仍等你拍板。

---

生成时间：2027-01-02
