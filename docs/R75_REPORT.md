# R75 报告：地面高度唯一真值 + 硅基认知论文 v1.0

日期：2026-12-23 · 基线：R74 `69acec4`（93 passed）→ R75（98 passed）

## 一、本轮做了什么

### 1. 工程修复（唯一 P0）

**把地面高度收成唯一入口 `surfaceHeight(x, z)`。**

R73 的道面被平台盖住、R74 的轮子陷进道面 0.6 m、场坪标高错位，三次都是同一个病：
`groundY = terrainBase + terrainCurve` 与平台网格使用的 `rwyPadElevation()` 各算一套。

```js
function surfaceHeight(x, z) {                 // 唯一真值来源
  const raw = terrainBaseRaw(x, z) + terrainCurve(x, z);
  const w = runwayPadW(x, z);
  if (w <= 0) return raw;
  if (w >= 1) return rwyPadElevation();        // 场坪是平的，不叠曲率
  return lerp(raw, rwyPadElevation(), w);      // 边缘连续过渡
}
function terrainBase(x, z) { return surfaceHeight(x, z) - terrainCurve(x, z); }
function groundY(x, z)     { return surfaceHeight(x, z); }   // 旧名保留，语义即 surfaceHeight
```

关键不变量：**任何地方写 `terrainBase(x,z) + terrainCurve(x,z)` 恒等于 `surfaceHeight(x,z)`**。
于是极坐标地形网格、直角网格、人/车/花/鸟放置、建筑落基、飞机接地、捕捉碰撞，物理与渲染不可能再算出三个不同的地面。

代价：`terrainBase()` 单独使用时不再含曲率（与改前一致），因此既有调用点行为不变，无需逐个改。

### 2. 测试

- 新增 `tests/test_r75_height_single_source.py`（5 条）：`surfaceHeight` 存在且口径正确、`groundY` 只是别名（不许出现 `lerp`）、`terrainBase` 必须是 `surfaceHeight - curve`、场坪混合公式全文件只允许出现 1 次、禁止出现新的私有地面高度实现。
- 修正两处**旧实现的断言**（`test_r72` / `test_r73` 原来断言的正是被替换掉的那行代码）。
- 全量 3D 回归：**98 passed**（R74 基线 93 + 新增 5）。

### 3. 学术论文（本轮新增诉求的主体产出）

- `docs/R75_PAPER_silicon-carbon-cognition.md`（源）
- `docs/R75_PAPER_silicon-carbon-cognition.docx`（排版稿，A4 / 15 页 / 2 表 / 1 图）
- `docs/screenshots/r75-architecture.png`（图 1 双速认知体架构）

论文核心（不是"用向量库+DNN"，而是换组织原则）：

| 支柱 | 神经科学依据 | 工程机制 |
|---|---|---|
| 双速记忆 | 互补学习系统（McClelland 1995；Kumaran 2016） | 快记忆=带签名的片段表（写一次、允许矛盾）；慢记忆=θ，只离线巩固 |
| 何时学 | 预测编码 / 自由能（Rao & Ballard 1999；Friston 2010） | **惊讶门控检索**：残差 r > τ 才去查；τ 由 `g(τ*)=c_R` 在线对偶更新 |
| 何时记 | 稀疏分布式记忆容量约束（Kanerva 1988） | **巩固即压缩**：ΔL > μ·Δ\|θ\| 才进参数（MDL 判据）→「不什么都记脑子里」 |
| 见到就存在 | 全局工作空间（Baars 1988；Dehaene 1998） | **观测准入公理**：B 见 A 当且仅当持有一条 A 签名的观测记录；同时是渲染剔除 + 权限 + 上链握手 |

论文给出的可证伪判据（第 6 节 E1–E6）：检索触发率随巩固下降且与容量 C 负相关；容量—外存替代曲线应收敛；20 任务 BWT ≥ −0.03；覆盖率 70% 处风险 ≤ 全覆盖的一半；P95 延迟 < 1.5 s；无签名时越权访问 100% 被拒。**本稿所有数值是判据，不是实验结果**，这一点在文中显式声明，避免学术不端。

## 二、本轮没做的（明确交接给 R76）

1. **场坪观感**（R74 遗留）：apron 是一块同色梯形，边界生硬、比草地亮，像"白色跳台"。需要边缘混色带 + 台地裙边着色。
2. 论文只到"协议稿"：E1–E6 无实测数据。
3. 塔台仍不可点击；`surfaceHeight` 已统一，但**降采样/远景 LOD 层**尚未走同一函数（远景地形仍走顶点采样）。
4. 跨节点观测准入（A→B 签名握手）只有公理与接口定义，无代码。

## 三、下一轮（R76）建议

1. **P0 认知层落地（接论文 4.1/4.4）**：在 `hud/copilot.html` 与后端加「惊讶门控 + 元认知三态」的最小闭环——现有句向量混合路由（R29）就是天然检索器，缺口覆盖度（R31–R34）就是天然的"我不知道"信号。先只做三态输出与 τ 的单参数在线更新，不做训练。
2. **P0 场坪观感**：给 apron 顶点加 `vertexColors`，按离中心距离在混凝土色与草色间插值，并在 2.4 m 台地边缘加斜坡裙边；判据是截图里"地-坪交界"不应出现硬直线。
3. **P1 位姿生成走 `surfaceHeight`**：把远景/低模地形的顶点高度也改为采样 `surfaceHeight`，消除平面与地形两张网各自为政。
4. **P1 塔台交互**：点塔台弹面板（风向/跑道号/剩余长度/"可起飞"判定），验证"装饰→交互点"的转化路径。
5. **P2 观测准入原型**：`entity.html` 增加 `engine_url` + 签名 + 三重判定，先跑 A→B 单链路（论文 E6 对应）。
