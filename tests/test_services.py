"""核心服务层测试：使用临时数据库，抓取全部走 --no-fetch 或本地 mock。"""

import pytest

from bookmark_manager.db import connect
from bookmark_manager.services import (
    BookmarkService,
    ExportService,
    SearchService,
    TagService,
)
from bookmark_manager.services.bookmark_service import normalize_url


@pytest.fixture()
def services(tmp_path):
    conn = connect(tmp_path / "test.db")
    yield (
        BookmarkService(conn),
        TagService(conn),
        SearchService(conn),
        ExportService(conn),
    )
    conn.close()


# ---- URL 规范化 ----

def test_normalize_url_strips_utm_and_trailing_slash():
    assert normalize_url("HTTPS://Example.com/path/?utm_source=x&a=1") == "https://example.com/path?a=1"


def test_normalize_url_defaults_to_https():
    assert normalize_url("example.com/a").startswith("https://example.com")


# ---- 书签增删改查 ----

def test_add_and_get(services):
    bm_svc, *_ = services
    bm, fetched = bm_svc.add("https://example.com/a", tags=["Python", " async "], fetch_metadata=False)
    assert not fetched
    assert bm.title == bm.url  # 未抓取时标题回退为 URL
    assert bm.tags == ["async", "python"]  # 小写规范化 + 排序

    again = bm_svc.get(bm.id)
    assert again.url == bm.url


def test_add_duplicate_url_raises(services):
    bm_svc, *_ = services
    bm_svc.add("https://example.com/a/", fetch_metadata=False)
    with pytest.raises(ValueError):
        bm_svc.add("https://example.com/a", fetch_metadata=False)  # 规范化后相同


def test_update_and_delete(services):
    bm_svc, *_ = services
    bm, _ = bm_svc.add("https://example.com/a", fetch_metadata=False)
    bm_svc.update(bm.id, title="新标题", tags=["t1", "t2"])
    updated = bm_svc.get(bm.id)
    assert updated.title == "新标题"
    assert updated.tags == ["t1", "t2"]

    assert bm_svc.delete(bm.id) is True
    assert bm_svc.get(bm.id) is None
    assert bm_svc.delete(bm.id) is False


# ---- 标签 ----

def test_tag_rename_and_merge(services):
    bm_svc, tag_svc, *_ = services
    bm, _ = bm_svc.add("https://example.com/a", tags=["old"], fetch_metadata=False)
    assert tag_svc.rename("old", "new") is True
    assert bm_svc.get(bm.id).tags == ["new"]
    assert tag_svc.rename("not-exist", "x") is False


# ---- 搜索 ----

def test_search_chinese(services):
    bm_svc, _, search_svc, _ = services
    bm, _ = bm_svc.add("https://example.com/async", fetch_metadata=False)
    bm_svc.update(bm.id, title="异步编程入门", description="介绍 asyncio 用法")
    bm2, _ = bm_svc.add("https://example.com/other", fetch_metadata=False)
    bm_svc.update(bm2.id, title="完全无关的页面")

    results = search_svc.search("异步编程")
    assert [r.id for r in results] == [bm.id]

    # 拉丁词搜索
    results = search_svc.search("asyncio")
    assert [r.id for r in results] == [bm.id]


def test_search_with_tag_filter(services):
    bm_svc, _, search_svc, _ = services
    bm, _ = bm_svc.add("https://example.com/a", tags=["python"], fetch_metadata=False)
    bm_svc.update(bm.id, title="异步编程")
    bm2, _ = bm_svc.add("https://example.com/b", tags=["go"], fetch_metadata=False)
    bm_svc.update(bm2.id, title="异步编程实战")

    results = search_svc.search("异步编程", tag="go")
    assert [r.id for r in results] == [bm2.id]


def test_fts_index_updates_on_edit_and_delete(services):
    bm_svc, _, search_svc, _ = services
    bm, _ = bm_svc.add("https://example.com/a", fetch_metadata=False)
    bm_svc.update(bm.id, title="初始标题")
    assert search_svc.search("初始标题") != []
    bm_svc.update(bm.id, title="改名之后")
    assert search_svc.search("初始标题") == []
    bm_svc.delete(bm.id)
    assert search_svc.search("改名之后") == []


# ---- 导出 ----

def test_markdown_export_groups_by_tag(services, tmp_path):
    bm_svc, _, _, export_svc = services
    bm, _ = bm_svc.add("https://example.com/a", tags=["python"], fetch_metadata=False)
    bm_svc.update(bm.id, title="文章A", description="描述A")
    bm_svc.add("https://example.com/b", fetch_metadata=False)  # 无标签

    md = export_svc.to_markdown()
    assert "# 书签导出" in md
    assert "## #python" in md
    assert "## #未分类" in md
    assert "[文章A](https://example.com/a)" in md

    out = tmp_path / "out.md"
    count = export_svc.export_file(out, tag="python")
    assert count == 1
    assert out.exists()


def test_parse_browser_html(services, tmp_path):
    _, _, _, export_svc = services
    html = tmp_path / "bm.html"
    html.write_text(
        """<!DOCTYPE NETSCAPE-Bookmark-file-1>
        <DL><p>
          <DT><H3>工具</H3>
          <DL><p><DT><A HREF="https://example.com/tool">某工具</A></DL>
        </DL>""",
        encoding="utf-8",
    )
    entries = export_svc.parse_browser_html(html)
    assert entries == [("https://example.com/tool", "某工具", ["工具"])]


# ---- 批量导入（单事务） ----

def test_bulk_add_single_transaction(services):
    bm_svc, *_ = services
    entries = [
        {"url": f"https://example.com/p{i}", "tags": ["bulk"], "title": f"页面{i}"}
        for i in range(50)
    ]
    # 混入 2 条重复
    entries.append({"url": "https://example.com/p0", "tags": ["bulk"]})
    entries.append({"url": "https://example.com/p1/", "tags": ["bulk"]})

    added, skipped = bm_svc.bulk_add(entries, fetch_metadata=False)
    assert added == 50
    assert skipped == 2

    bms = bm_svc.list(tag="bulk", limit=100)
    assert len(bms) == 50
    # HTML 标题被保留
    first = bm_svc.get_by_url("https://example.com/p0")
    assert first.title == "页面0"


def test_bulk_add_rolls_back_on_error(services):
    bm_svc, *_ = services
    entries = [{"url": "https://example.com/ok", "tags": ["t"]}, {"bad_key": 1}]
    with pytest.raises(Exception):
        bm_svc.bulk_add(entries, fetch_metadata=False)
    # 回滚后整批不残留
    assert bm_svc.get_by_url("https://example.com/ok") is None


# ---- 并发抓取批量导入 ----

def test_bulk_import_concurrent_fetch(services, monkeypatch):
    bm_svc, *_ = services
    from bookmark_manager import fetcher as fetcher_mod

    def fake_fetch(url, timeout=10.0, with_content=True):
        if "bad" in url:
            return fetcher_mod.FetchResult(ok=False, error="boom")
        return fetcher_mod.FetchResult(
            ok=True, title=f"抓到的标题 {url}", description="desc", content="body"
        )

    monkeypatch.setattr("bookmark_manager.services.bookmark_service.fetcher.fetch", fake_fetch)

    entries = [
        {"url": "https://a.com/1", "tags": ["t1"]},
        {"url": "https://a.com/2", "tags": ["t1"]},
        {"url": "https://bad.com/3", "tags": ["t1"], "title": "HTML里的标题"},
        {"url": "https://a.com/1", "tags": ["t1"]},  # 批内重复
    ]
    progress_calls = []
    added, skipped, fetched_ok = bm_svc.bulk_import(
        entries, max_workers=4, on_progress=lambda d, t: progress_calls.append((d, t))
    )

    assert added == 3
    assert skipped == 1
    assert fetched_ok == 2
    assert progress_calls[-1] == (3, 3)

    ok_bm = bm_svc.get_by_url("https://a.com/1")
    assert ok_bm.title == "抓到的标题 https://a.com/1"
    assert ok_bm.fetch_status == "ok"

    # 抓取失败的书签：状态 failed，标题用 HTML 标题兜底
    bad_bm = bm_svc.get_by_url("https://bad.com/3")
    assert bad_bm.fetch_status == "failed"
    assert bad_bm.title == "HTML里的标题"


def test_bulk_import_skips_existing_in_db(services, monkeypatch):
    bm_svc, *_ = services
    bm_svc.add("https://a.com/1", fetch_metadata=False)

    monkeypatch.setattr(
        "bookmark_manager.services.bookmark_service.fetcher.fetch",
        lambda url, timeout=10.0, with_content=True: __import__(
            "bookmark_manager.fetcher", fromlist=["FetchResult"]
        ).FetchResult(ok=True, title="T"),
    )
    added, skipped, fetched_ok = bm_svc.bulk_import(
        [{"url": "https://a.com/1"}, {"url": "https://a.com/2"}]
    )
    assert (added, skipped, fetched_ok) == (1, 1, 1)


# ---- 多级标签（v1.1 R1） ----

NESTED_HTML = """<!DOCTYPE NETSCAPE-Bookmark-file-1>
<DL><p>
  <DT><H3>Python</H3>
  <DL><p>
    <DT><A HREF="https://example.com/top">顶层书签</A>
    <DT><H3>异步</H3>
    <DL><p>
      <DT><A HREF="https://example.com/asyncio">asyncio 文档</A>
      <DT><A HREF="https://example.com/trio">Trio 文档</A>
    </DL><p>
  </DL><p>
  <DT><A HREF="https://example.com/root">根级书签</A>
</DL><p>
"""


def test_parse_nested_folders_split_tags(services, tmp_path):
    _, _, _, export_svc = services
    html = tmp_path / "nested.html"
    html.write_text(NESTED_HTML, encoding="utf-8")

    entries = export_svc.parse_browser_html(html)
    by_url = {url: tags for url, _, tags in entries}

    assert by_url["https://example.com/asyncio"] == ["python", "异步"]
    assert by_url["https://example.com/trio"] == ["python", "异步"]
    assert by_url["https://example.com/top"] == ["python"]
    assert by_url["https://example.com/root"] == []


def test_parse_nested_folders_flat_mode(services, tmp_path):
    _, _, _, export_svc = services
    html = tmp_path / "nested.html"
    html.write_text(NESTED_HTML, encoding="utf-8")

    entries = export_svc.parse_browser_html(html, split_nested=False)
    by_url = {url: tags for url, _, tags in entries}

    assert by_url["https://example.com/asyncio"] == ["异步"]
    assert by_url["https://example.com/top"] == ["python"]


def test_tag_split(services):
    bm_svc, tag_svc, *_ = services
    bm1, _ = bm_svc.add("https://example.com/a", tags=["python/异步"], fetch_metadata=False)
    bm2, _ = bm_svc.add("https://example.com/b", tags=["python/异步", "其他"], fetch_metadata=False)

    result = tag_svc.split_tag("python/异步")
    assert result is not None
    count, parts = result
    assert count == 2
    assert parts == ["python", "异步"]

    assert bm_svc.get(bm1.id).tags == ["python", "异步"]
    assert bm_svc.get(bm2.id).tags == ["python", "其他", "异步"]

    # 组合标签已删除；幂等性：再拆一次返回 None
    assert tag_svc.split_tag("python/异步") is None
    # 不含 / 的标签不可拆
    assert tag_svc.split_tag("python") is None


# ---- 批量重试失败抓取（v1.1 R6） ----

def test_refetch_all_failed(services, monkeypatch):
    bm_svc, *_ = services
    from bookmark_manager import fetcher as fetcher_mod

    # 造 3 条 failed + 1 条 ok
    for i, status in enumerate(["failed", "failed", "failed", "ok"]):
        bm, _ = bm_svc.add(f"https://example.com/p{i}", fetch_metadata=False)
        bm_svc.conn.execute(
            "UPDATE bookmarks SET fetch_status = ? WHERE id = ?", (status, bm.id)
        )
    bm_svc.conn.commit()

    def fake_fetch(url, timeout=10.0, with_content=True):
        if "p2" in url:
            return fetcher_mod.FetchResult(ok=False, error="still bad")
        return fetcher_mod.FetchResult(ok=True, title=f"恢复 {url}", description="d", content="c")

    monkeypatch.setattr("bookmark_manager.services.bookmark_service.fetcher.fetch", fake_fetch)

    progress = []
    total, ok = bm_svc.refetch_all_failed(
        max_workers=3, on_progress=lambda d, t: progress.append((d, t))
    )
    assert total == 3  # 只重试 failed 的，ok 的不动
    assert ok == 2
    assert progress[-1] == (3, 3)

    assert bm_svc.get_by_url("https://example.com/p0").fetch_status == "ok"
    assert bm_svc.get_by_url("https://example.com/p0").title == "恢复 https://example.com/p0"
    assert bm_svc.get_by_url("https://example.com/p2").fetch_status == "failed"

    # 没有失败书签时
    bm_svc.conn.execute("UPDATE bookmarks SET fetch_status = 'ok'")
    bm_svc.conn.commit()
    assert bm_svc.refetch_all_failed() == (0, 0)


# ---- 时间筛选（v1.1 R3） ----

def _set_created_at(bm_svc, bookmark_id, value):
    bm_svc.conn.execute(
        "UPDATE bookmarks SET created_at = ? WHERE id = ?", (value, bookmark_id)
    )
    bm_svc.conn.commit()


def test_list_time_filter(services):
    bm_svc, *_ = services
    old, _ = bm_svc.add("https://example.com/old", fetch_metadata=False)
    new, _ = bm_svc.add("https://example.com/new", fetch_metadata=False)
    _set_created_at(bm_svc, old.id, "2026-06-01 00:00:00")  # UTC 存储

    results = bm_svc.list(since="2026-07-01")
    assert [b.id for b in results] == [new.id]

    results = bm_svc.list(before="2026-07-01")
    assert [b.id for b in results] == [old.id]

    assert len(bm_svc.list()) == 2  # 不传时全量


def test_search_time_filter(services):
    bm_svc, _, search_svc, _ = services
    bm, _ = bm_svc.add("https://example.com/a", fetch_metadata=False)
    bm_svc.update(bm.id, title="异步编程入门")
    _set_created_at(bm_svc, bm.id, "2026-06-01 00:00:00")

    assert search_svc.search("异步编程", since="2026-07-01") == []
    assert len(search_svc.search("异步编程", before="2026-07-01")) == 1


def test_export_time_filter(services, tmp_path):
    bm_svc, _, _, export_svc = services
    old, _ = bm_svc.add("https://example.com/old", fetch_metadata=False)
    bm_svc.update(old.id, title="老书签")
    _set_created_at(bm_svc, old.id, "2026-06-01 00:00:00")
    new, _ = bm_svc.add("https://example.com/new", fetch_metadata=False)
    bm_svc.update(new.id, title="新书签")

    md = export_svc.to_markdown(since="2026-07-01")
    assert "新书签" in md
    assert "老书签" not in md


def test_invalid_time_format(services):
    bm_svc, *_ = services
    import pytest as _pytest
    with _pytest.raises(ValueError):
        bm_svc.list(since="不是一个日期")


# ---- 统计（v1.1 R4） ----

def test_stats(services):
    from bookmark_manager.services import StatsService
    bm_svc, tag_svc, *_ = services
    conn = bm_svc.conn
    stats = StatsService(conn)

    b1, _ = bm_svc.add("https://example.com/a", tags=["python"], fetch_metadata=False)
    bm_svc.add("https://example.com/b", tags=["python", "web"], fetch_metadata=False)
    conn.execute("UPDATE bookmarks SET fetch_status = 'ok' WHERE id = ?", (b1.id,))
    conn.commit()

    overview = stats.overview()
    assert overview["total"] == 2
    assert overview["status"] == {"ok": 1, "pending": 1}

    top = stats.top_tags()
    assert top[0] == ("python", 2)
    assert ("web", 1) in top

    daily = stats.recent_daily(30)
    assert len(daily) == 30
    assert sum(c for _, c in daily) == 2  # 今天新增 2 条
