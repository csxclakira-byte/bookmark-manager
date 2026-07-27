# Bookmark Manager（bm）

命令行书签管理器：添加 URL 自动抓取标题/描述、标签分类、全文搜索、Markdown 导出。

需求文档见 [`bookmark-cli-requirements.md`](../bookmark-cli-requirements.md)。

## 安装

```bash
pip install -e .
```

安装后获得 `bm` 命令。数据存储在 `~/.bookmark-manager/bookmarks.db`（可用 `--db` 或 `BM_DB_PATH` 覆盖）。

## 快速开始

```bash
bm add https://example.com/article -t "python,async" -n "好文"
bm list
bm list -t python --sort title
bm list --since 2026-07-01          # 按添加时间筛选（search/export 同样支持）
bm stats                            # 统计面板：总数、Top 标签、30 天趋势
bm list -i                          # 交互式选择书签（fzf/questionary/编号自动降级）
bm search "异步" -i                  # 搜索结果交互选择 → 操作菜单
bm search "异步编程"
bm show 1
bm edit 1 -t "python,tutorial"
bm refetch 1          # 抓取失败时重试
bm refetch --all-failed   # 批量重试所有失败的书签
bm export bookmarks.md
bm export -t python python-bookmarks.md
bm import chrome-bookmarks.html                    # 并发抓取元数据导入
bm import chrome-bookmarks.html --no-fetch         # 仅导入 URL（秒级完成）
bm import chrome-bookmarks.html --workers 16 --timeout 5   # 调节并发与超时
bm backup                                          # 备份数据库（保留最近 10 份）
bm backup --list                                   # 查看备份列表
bm restore backups/xxx.db.gz                       # 从备份恢复（自动备份当前库）
bm delete 1           # 需确认，-y 跳过
bm open 1             # 浏览器打开
```

## 功能状态

| 功能 | 状态 |
|------|------|
| 添加书签 + 自动抓取标题/描述/正文摘要 | ✅ |
| URL 规范化与去重 | ✅ |
| 标签多对多管理、重命名/合并 | ✅ |
| FTS5 全文搜索（中文按字召回） | ✅ |
| Markdown 导出（按标签分组） | ✅ |
| 浏览器书签 HTML 导入 | ✅ |
| refetch 失败重试 | ✅ |
| 备份/恢复、fzf 交互 UI | ⏳ 未实现（P2） |

## 架构

```
bookmark_manager/
├── cli.py        # Typer 命令解析 + Rich 输出
├── config.py     # 数据库路径解析
├── db.py         # SQLite 连接 + schema（FTS5 + 触发器同步）
├── models.py     # Bookmark 数据模型
├── fetcher.py    # httpx 抓取 + BeautifulSoup 元数据提取
└── services/
    ├── bookmark_service.py  # 增删改查、抓取编排
    ├── tag_service.py       # 标签管理
    ├── search_service.py    # 全文搜索
    └── export_service.py    # Markdown 导出 / HTML 导入
```

## 测试

```bash
python -m pytest tests/ -v
```
