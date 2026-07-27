"""交互层测试（v1.2 R5）：纯函数逻辑 + 编号选择的输入模拟。"""

import pytest

from bookmark_manager import interactive
from bookmark_manager.models import Bookmark


@pytest.fixture()
def bookmarks():
    return [
        Bookmark(id=1, url="https://a.com", title="异步编程入门", tags=["python", "异步"]),
        Bookmark(id=2, url="https://b.com", title="GitHub", tags=[]),
        Bookmark(id=3, url="https://c.com", title="超长标题" + "x" * 100, tags=["t"]),
    ]


# ---- 纯函数 ----

def test_format_choice(bookmarks):
    assert interactive.format_choice(bookmarks[0]) == "#1 异步编程入门 [python, 异步]"
    assert interactive.format_choice(bookmarks[1]) == "#2 GitHub"
    # 超长标题截断到 50 字
    assert len(interactive.format_choice(bookmarks[2])) <= 60


def test_fzf_line_and_parse(bookmarks):
    line = interactive.fzf_line(bookmarks[0])
    assert line.startswith("1\t")
    assert "异步编程入门" in line
    assert interactive.parse_fzf_output(line) == 1
    assert interactive.parse_fzf_output("不是数字\t标题") is None


def test_parse_numbered_input():
    assert interactive.parse_numbered_input("1", 3) == 0
    assert interactive.parse_numbered_input("3", 3) == 2
    assert interactive.parse_numbered_input("0", 3) is None
    assert interactive.parse_numbered_input("4", 3) is None
    assert interactive.parse_numbered_input("abc", 3) is None
    assert interactive.parse_numbered_input(" 2 ", 3) == 1


# ---- 编号选择（模拟输入） ----

def test_pick_numbered(bookmarks):
    bm = interactive.pick_bookmark(bookmarks, backend="numbered", input_fn=lambda _: "2")
    assert bm.id == 2


def test_pick_numbered_cancel_on_empty(bookmarks):
    assert interactive.pick_bookmark(bookmarks, backend="numbered", input_fn=lambda _: "") is None


def test_pick_numbered_invalid_then_none(bookmarks):
    assert interactive.pick_bookmark(bookmarks, backend="numbered", input_fn=lambda _: "99") is None


def test_pick_numbered_eof(bookmarks):
    def raise_eof(_):
        raise EOFError
    assert interactive.pick_bookmark(bookmarks, backend="numbered", input_fn=raise_eof) is None


def test_pick_empty_list():
    assert interactive.pick_bookmark([], backend="numbered", input_fn=lambda _: "1") is None


def test_pick_action_numbered():
    action = interactive.pick_action(backend="numbered", input_fn=lambda _: "1")
    assert action == "show"
    action = interactive.pick_action(backend="numbered", input_fn=lambda _: "")
    assert action == "cancel"
    action = interactive.pick_action(backend="numbered", input_fn=lambda _: "5")
    assert action == "cancel"


# ---- 后端探测 ----

def test_detect_backend_without_fzf(monkeypatch):
    monkeypatch.setattr(interactive.shutil, "which", lambda _: None)
    backend = interactive.detect_backend()
    # 测试环境装有 questionary 时应选 questionary，否则 numbered
    expected = "questionary" if interactive.HAS_QUESTIONARY else "numbered"
    assert backend == expected


def test_detect_backend_fzf_priority(monkeypatch):
    monkeypatch.setattr(interactive.shutil, "which", lambda _: "/usr/bin/fzf")
    assert interactive.detect_backend() == "fzf"
