# v1.1 路线图

> 基于 v1.0.0 的已知限制和用户场景规划。目标：2–3 周完成，保持零依赖膨胀。

## 候选功能池

| 编号 | 功能 | 来源 | 价值 | 工作量 |
|------|------|------|------|--------|
| R1 | 嵌套书签文件夹拆分为多级标签（`Python/异步` → `python` + `异步`） | v1.0 已知限制 | 高：导入的标签体系更合理 | 小（1 天） |
| R2 | 数据库备份 / 恢复（`bm backup` / `bm restore`） | 需求文档 P2-F10 | 高：数据安全底线 | 小（1 天） |
| R3 | 组合筛选增强：时间范围（`--since 2026-07-01` / `--before`） | 需求文档 P1-F6 | 中：补齐筛选维度 | 小（0.5 天） |
| R4 | `bm stats` 统计面板：总数、标签分布、抓取失败率、近 30 天新增趋势 | 新增 | 中：让数据可见 | 小（1 天） |
| R5 | 交互式选择（`bm search -i` 配合 fzf / questionary） | 需求文档 P2-F11 | 中：提升日常体验 | 中（2 天） |
| R6 | 抓取重试队列：`bm refetch --all-failed` 批量重试 | 压测发现（8-10% 失败率） | 中：一键修复失败书签 | 小（0.5 天） |

## v1.1 范围（建议纳入）

**M1 — 导入与标签增强（第 1 周）**

- R1 多级标签拆分
  - 验收：嵌套文件夹 `A/B` 下的书签同时获得 `a` 和 `b` 两个标签；`bm tag list` 可见层级
  - 兼容：导入新增 `--flat-tags` 开关保留 v1.0 行为
- R6 批量重试失败抓取
  - 验收：`bm refetch --all-failed` 并发重试所有 `failed` 书签，报告成功/失败数

**M2 — 数据安全（第 2 周）**

- R2 备份 / 恢复
  - `bm backup [dir]`：压缩 db 为带时间戳的 `.bak` 文件，默认保留最近 10 份
  - `bm restore <file>`：恢复前自动备份当前库，需确认
  - 验收：备份 → 删数据 → 恢复 → 数据完整还原的端到端测试

**M3 — 可观测性（第 2–3 周）**

- R3 时间范围筛选（`bm list` / `bm search` / `bm export` 统一支持 `--since` / `--before`）
- R4 `bm stats`：Rich 表格 + 简单条形图展示
  - 验收：总数、Top 10 标签、fetch_status 分布、近 30 天新增曲线

**顺延到 v1.2**：R5 交互式 UI（引入 questionary 依赖，单独评估）

## 开发工作流

```
main（受保护，只接受 PR 合并）
 └── feature/multi-level-tags      → PR → squash merge
 └── feature/backup-restore        → PR → squash merge
 └── feature/list-time-filter      → PR → squash merge
 └── feature/stats                 → PR → squash merge
```

- 每个功能一个 feature 分支，PR 标题即 CHANGELOG 条目
- 新功能必须带测试，合并前 `pytest` 全绿（当前基线 15 个）
- 全部 milestone 完成后：版本号 → 1.1.0，更新 CHANGELOG，`git tag v1.1.0`，发布 Release

## 风险与注意点

1. **多级标签的存量数据**：v1.0 已导入的 `a/b` 形式标签不自动迁移，提供 `bm tag split a/b` 手动拆分命令
2. **备份时机**：`bm import` 大批量导入前自动备份一次（防误操作）
3. **时间筛选的时区**：统一用 SQLite `datetime('now')` 的 UTC 存储，筛选时按本地时区转换

---

# v1.2 路线图（评估稿）

> 主题：交互式体验。v1.1 功能于 2026-07-24 全部交付（v1.1.0），本文档是 v1.2 唯一候选方向 R5 的选型评估。

## R5 交互式选择：方案对比

| 方案 | 依赖 | 体验 | Windows 兼容 | 可测试性 | 结论 |
|------|------|------|-------------|---------|------|
| fzf（外部进程） | 需用户自行安装 fzf 二进制 | 最好（模糊搜索/预览/多选） | 一般（需 scoop/winget 装） | 差（外部进程难 mock） | 作为可选增强 |
| questionary（prompt_toolkit） | pip 依赖（纯 Python） | 好（箭头选择/多选/搜索） | 好（自带 Windows 支持） | 中（逻辑可抽层测试） | **推荐主方案** |
| Rich 编号 + 输入 | 零新依赖 | 一般（数字选择，无模糊搜索） | 好 | 好 | 兜底默认 |
| textual（完整 TUI） | 重依赖 | 最强（完整界面） | 好 | 中 | 过度设计，不做 |

### 推荐架构

```
CLI -i 标志
  └─ interactive 层（新增模块）
       ├─ questionary 可用 → 箭头选择 / 模糊过滤
       └─ 不可用（未装/非 TTY）→ 自动降级为编号选择（零依赖兜底）
```

- questionary 作为**可选依赖**（`pip install bookmark-manager[interactive]`），核心安装保持轻量
- 非 TTY 环境（管道、脚本）检测到后自动降级，保证可脚本化不受影响

## v1.2 范围（如立项）

| 功能 | 说明 | 工作量 |
|------|------|--------|
| `bm search -i` / `bm list -i` | 结果列表交互选择 → 进入操作菜单（show/open/edit/delete/导出选中项） | 2 天 |
| 交互层降级与测试 | questionary 缺失/非 TTY 时编号选择；选择逻辑抽纯函数测试 | 1 天 |
| fzf 检测增强 | 检测到 fzf 时优先用 fzf（`--preview` 显示描述） | 1 天（可选） |

## 决策点（需评审）

1. **是否引入第一个可选依赖**（questionary ≈ 200KB + prompt_toolkit）？备选：只做零依赖编号选择，体验打折但永无依赖负担
2. **交互入口**：`-i` 标志 vs 独立命令 `bm pick`？
3. fzf 增强是否本期做，还是等用户有实际需求再说

## 时间估计

立项后约 3–4 个工作日（含测试与文档）。
