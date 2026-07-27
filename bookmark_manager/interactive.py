"""交互层（v1.2 R5）：书签选择与操作菜单。

三级降级策略：
  1. 检测到 fzf 二进制 → fzf（模糊搜索 + 预览）
  2. questionary 已安装 → 箭头选择
  3. 都没有 → 编号输入（零依赖兜底）

选择逻辑（构建选项、解析输入）抽成纯函数，便于单元测试；
实际的 TUI 交互只在 CLI 层触发。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Callable

from .models import Bookmark

try:
    import questionary
    from questionary import Choice

    HAS_QUESTIONARY = True
except ImportError:  # pragma: no cover - 取决于安装环境
    questionary = None
    Choice = None
    HAS_QUESTIONARY = False

ACTIONS = ["show", "open", "edit_tags", "delete", "cancel"]
ACTION_LABELS = {
    "show": "查看详情",
    "open": "浏览器打开",
    "edit_tags": "编辑标签",
    "delete": "删除",
    "cancel": "取消",
}


# ---------------- 纯函数（可测试） ----------------

def format_choice(bm: Bookmark) -> str:
    """书签的选项显示文本：#ID 标题（标签）。"""
    tags = f" [{', '.join(bm.tags)}]" if bm.tags else ""
    title = bm.title[:50]
    return f"#{bm.id} {title}{tags}"


def fzf_line(bm: Bookmark) -> str:
    """fzf 输入行：ID 开头，空格分隔（fzf 输出原行，按首个字段取回 ID）。"""
    tags = f" [{', '.join(bm.tags)}]" if bm.tags else ""
    return f"{bm.id}\t{bm.title[:60]}\t{bm.url}{tags}"


def parse_fzf_output(line: str) -> int | None:
    """从 fzf 选中的行解析书签 ID。"""
    first = line.split("\t", 1)[0].strip()
    try:
        return int(first)
    except ValueError:
        return None


def parse_numbered_input(raw: str, count: int) -> int | None:
    """解析编号输入（1 起步），无效返回 None。"""
    raw = raw.strip()
    if not raw.isdigit():
        return None
    idx = int(raw)
    return idx - 1 if 1 <= idx <= count else None


def detect_backend(prefer_fzf: bool = True) -> str:
    """探测可用的交互后端：'fzf' | 'questionary' | 'numbered'。"""
    if prefer_fzf and shutil.which("fzf"):
        return "fzf"
    if HAS_QUESTIONARY:
        return "questionary"
    return "numbered"


# ---------------- 交互实现 ----------------

def pick_bookmark(
    bookmarks: list[Bookmark],
    backend: str | None = None,
    input_fn: Callable[[str], str] = input,
) -> Bookmark | None:
    """让用户从书签列表中选择一条，返回选中的 Bookmark（取消返回 None）。

    backend 默认自动探测；测试可显式指定。
    """
    if not bookmarks:
        return None
    backend = backend or detect_backend()
    if backend == "fzf":
        return _pick_fzf(bookmarks)
    if backend == "questionary" and HAS_QUESTIONARY:
        return _pick_questionary(bookmarks)
    return _pick_numbered(bookmarks, input_fn)


def _pick_fzf(bookmarks: list[Bookmark]) -> Bookmark | None:
    lines = [fzf_line(bm) for bm in bookmarks]
    try:
        proc = subprocess.run(
            ["fzf", "--prompt=书签> ", "--ansi",
             "--preview=echo {}", "--preview-window=down,3,wrap"],
            input="\n".join(lines),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
    except OSError:
        return _pick_numbered(bookmarks, input)  # fzf 启动失败降级
    if proc.returncode != 0 or not proc.stdout.strip():
        return None  # 用户按 Esc 取消
    bm_id = parse_fzf_output(proc.stdout)
    by_id = {bm.id: bm for bm in bookmarks}
    return by_id.get(bm_id)


def _pick_questionary(bookmarks: list[Bookmark]) -> Bookmark | None:
    choices = [Choice(title=format_choice(bm), value=bm.id) for bm in bookmarks]
    bm_id = questionary.select(
        "选择书签（方向键移动，回车确认，Ctrl+C 取消）",
        choices=choices,
        use_search_filter=True,
    ).ask()
    if bm_id is None:
        return None
    by_id = {bm.id: bm for bm in bookmarks}
    return by_id.get(bm_id)


def _pick_numbered(bookmarks: list[Bookmark], input_fn: Callable[[str], str]) -> Bookmark | None:
    for i, bm in enumerate(bookmarks, 1):
        print(f"  {i:>3}. {format_choice(bm)}")
    try:
        raw = input_fn(f"输入编号选择书签（1-{len(bookmarks)}，回车取消）：")
    except (EOFError, KeyboardInterrupt):
        return None
    if not raw.strip():
        return None
    idx = parse_numbered_input(raw, len(bookmarks))
    return bookmarks[idx] if idx is not None else None


def pick_action(backend: str | None = None, input_fn: Callable[[str], str] = input) -> str:
    """选择对书签的操作，返回 ACTIONS 之一（取消返回 'cancel'）。"""
    backend = backend or ("questionary" if HAS_QUESTIONARY else "numbered")
    if backend == "questionary" and HAS_QUESTIONARY:
        action = questionary.select(
            "选择操作",
            choices=[Choice(title=ACTION_LABELS[a], value=a) for a in ACTIONS],
        ).ask()
        return action or "cancel"
    labels = [ACTION_LABELS[a] for a in ACTIONS]
    for i, label in enumerate(labels, 1):
        print(f"  {i}. {label}")
    try:
        raw = input_fn("选择操作编号（回车取消）：")
    except (EOFError, KeyboardInterrupt):
        return "cancel"
    idx = parse_numbered_input(raw, len(ACTIONS))
    return ACTIONS[idx] if idx is not None else "cancel"


def stdin_is_tty() -> bool:
    """是否交互式终端（管道/脚本场景为 False）。"""
    return sys.stdin.isatty()
