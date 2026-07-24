"""书签服务：增删改查、URL 规范化、抓取流程编排。"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse, urlunparse

from .. import fetcher
from ..models import Bookmark
from ..timefilter import build_time_clause
from .tag_service import TagService


def normalize_url(url: str) -> str:
    """URL 规范化：小写 scheme/host、去末尾斜杠、去 utm 参数。"""
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    scheme = parsed.scheme.lower() or "https"
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip("/") or "/"
    # 过滤 utm_* 追踪参数
    query = "&".join(
        p for p in parsed.query.split("&")
        if p and not p.lower().startswith("utm_")
    )
    return urlunparse((scheme, netloc, path, "", query, ""))


class BookmarkService:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.tags = TagService(conn)

    # ---- 查询 ----

    def get(self, bookmark_id: int) -> Bookmark | None:
        row = self.conn.execute(
            "SELECT * FROM bookmarks WHERE id = ?", (bookmark_id,)
        ).fetchone()
        if row is None:
            return None
        return Bookmark.from_row(row, self.tags.tags_of(bookmark_id))

    def get_by_url(self, url: str) -> Bookmark | None:
        row = self.conn.execute(
            "SELECT * FROM bookmarks WHERE url = ?", (url,)
        ).fetchone()
        if row is None:
            return None
        return Bookmark.from_row(row, self.tags.tags_of(row["id"]))

    def list(
        self,
        tag: str | None = None,
        sort: str = "time",
        limit: int = 50,
        since: str | None = None,
        before: str | None = None,
    ) -> list[Bookmark]:
        order = "b.created_at DESC" if sort == "time" else "b.title COLLATE NOCASE"
        time_clause, time_params = build_time_clause(since, before)
        conditions = [time_clause] if time_clause else []
        join = ""
        if tag:
            join = """
                JOIN bookmark_tags bt ON bt.bookmark_id = b.id
                JOIN tags t ON t.id = bt.tag_id
            """
            conditions.append("t.name = ?")
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        params: list = ([tag.strip().lower()] if tag else []) + time_params
        rows = self.conn.execute(
            f"SELECT b.* FROM bookmarks b{join} {where} ORDER BY {order} LIMIT ?",
            (*params, limit),
        ).fetchall()
        return [Bookmark.from_row(r, self.tags.tags_of(r["id"])) for r in rows]

    # ---- 写入 ----

    def add(
        self,
        url: str,
        tags: list[str] | None = None,
        note: str = "",
        fetch_metadata: bool = True,
        with_content: bool = True,
        timeout: float = fetcher.DEFAULT_TIMEOUT,
        commit: bool = True,
        prefetch: "fetcher.FetchResult | None" = None,
    ) -> tuple[Bookmark, bool]:
        """添加书签，返回 (Bookmark, 是否抓取成功)。

        URL 已存在时抛出 ValueError。commit=False 时不提交事务，
        由调用方（如 bulk_add / bulk_import）统一提交。
        prefetch 提供预先抓好的元数据（bulk_import 并发抓取后传入），
        传入后不再发起网络请求。
        """
        url = normalize_url(url)
        if self.get_by_url(url) is not None:
            raise ValueError(f"书签已存在：{url}")

        title, description, content = "", "", ""
        status = "pending"
        fetched = False
        if prefetch is not None:
            result = prefetch
        elif fetch_metadata:
            result = fetcher.fetch(url, timeout=timeout, with_content=with_content)
        else:
            result = None
        if result is not None:
            fetched = result.ok
            status = "ok" if result.ok else "failed"
            title = result.title or url  # 标题回退为 URL
            description = result.description
            content = result.content
        else:
            title = url
            status = "pending"

        cur = self.conn.execute(
            """
            INSERT INTO bookmarks (url, title, description, content, note, fetch_status)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (url, title, description, content, note, status),
        )
        bookmark_id = cur.lastrowid
        if tags:
            self.tags.set_tags(bookmark_id, tags)
        if commit:
            self.conn.commit()
        return self.get(bookmark_id), fetched

    def bulk_add(
        self,
        entries: list[dict],
        fetch_metadata: bool = False,
        timeout: float = fetcher.DEFAULT_TIMEOUT,
    ) -> tuple[int, int]:
        """批量添加书签，单事务提交（避免逐条 fsync，导入提速数十倍）。

        entries: [{"url": ..., "tags": [...], "note": ..., "title": ...}, ...]
        返回 (新增数, 去重跳过数)。任何异常会回滚整批并抛出。
        未抓取时若提供 title 且标题回退为 URL，则用 title 填充。
        """
        added = skipped = 0
        try:
            for e in entries:
                try:
                    bm, _ = self.add(
                        e["url"],
                        tags=e.get("tags"),
                        note=e.get("note", ""),
                        fetch_metadata=fetch_metadata,
                        timeout=timeout,
                        commit=False,
                    )
                    title = e.get("title", "").strip()
                    if title and bm.title == bm.url:
                        self.conn.execute(
                            "UPDATE bookmarks SET title = ? WHERE id = ?",
                            (title, bm.id),
                        )
                    added += 1
                except ValueError:
                    skipped += 1
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        return added, skipped

    def bulk_import(
        self,
        entries: list[dict],
        max_workers: int = 8,
        timeout: float = fetcher.DEFAULT_TIMEOUT,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> tuple[int, int, int]:
        """带抓取的批量导入：线程池并发抓取 + 单事务入库。

        抓取是纯网络操作（不碰数据库连接），线程安全；
        全部抓取完成后串行入库，避免 SQLite 连接的跨线程问题。

        entries: [{"url": ..., "tags": [...], "note": ..., "title": ...}, ...]
        on_progress: 每完成一条抓取回调 (已完成数, 总数)
        返回 (新增数, 去重跳过数, 抓取成功数)。
        """
        # 批内去重 + 与库内已有 URL 去重
        unique: list[dict] = []
        seen: set[str] = set()
        skipped = 0
        for e in entries:
            url = normalize_url(e["url"])
            if url in seen or self.get_by_url(url) is not None:
                skipped += 1
                continue
            seen.add(url)
            unique.append({**e, "url": url})

        # 并发抓取
        fetched: dict[str, fetcher.FetchResult] = {}
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {
                pool.submit(fetcher.fetch, e["url"], timeout): e["url"]
                for e in unique
            }
            done = 0
            for fut in as_completed(futures):
                url = futures[fut]
                try:
                    fetched[url] = fut.result()
                except Exception as exc:
                    fetched[url] = fetcher.FetchResult(ok=False, error=str(exc))
                done += 1
                if on_progress:
                    on_progress(done, len(unique))

        # 单事务入库
        added = 0
        try:
            for e in unique:
                bm, _ = self.add(
                    e["url"],
                    tags=e.get("tags"),
                    note=e.get("note", ""),
                    prefetch=fetched[e["url"]],
                    commit=False,
                )
                # 抓取失败或页面无标题时，用 HTML 文件里的标题兜底
                title = e.get("title", "").strip()
                if title and bm.title == bm.url:
                    self.conn.execute(
                        "UPDATE bookmarks SET title = ? WHERE id = ?",
                        (title, bm.id),
                    )
                added += 1
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        fetched_ok = sum(1 for r in fetched.values() if r.ok)
        return added, skipped, fetched_ok

    def update(
        self,
        bookmark_id: int,
        title: str | None = None,
        description: str | None = None,
        note: str | None = None,
        tags: list[str] | None = None,
    ) -> Bookmark | None:
        bm = self.get(bookmark_id)
        if bm is None:
            return None
        self.conn.execute(
            """
            UPDATE bookmarks
            SET title = ?, description = ?, note = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (
                title if title is not None else bm.title,
                description if description is not None else bm.description,
                note if note is not None else bm.note,
                bookmark_id,
            ),
        )
        if tags is not None:
            self.tags.set_tags(bookmark_id, tags)
        self.conn.commit()
        return self.get(bookmark_id)

    def refetch(self, bookmark_id: int, timeout: float = fetcher.DEFAULT_TIMEOUT) -> Bookmark | None:
        """重新抓取元数据（失败重试）。"""
        bm = self.get(bookmark_id)
        if bm is None:
            return None
        result = fetcher.fetch(bm.url, timeout=timeout)
        if result.ok:
            self.conn.execute(
                """
                UPDATE bookmarks
                SET title = ?, description = ?, content = ?,
                    fetch_status = 'ok', updated_at = datetime('now')
                WHERE id = ?
                """,
                (
                    result.title or bm.title,
                    result.description,
                    result.content,
                    bookmark_id,
                ),
            )
        else:
            self.conn.execute(
                "UPDATE bookmarks SET fetch_status = 'failed', updated_at = datetime('now') WHERE id = ?",
                (bookmark_id,),
            )
        self.conn.commit()
        return self.get(bookmark_id)

    def refetch_all_failed(
        self,
        max_workers: int = 8,
        timeout: float = fetcher.DEFAULT_TIMEOUT,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> tuple[int, int]:
        """批量重试所有 fetch_status='failed' 的书签。

        与 bulk_import 同构：线程池并发抓取（不碰数据库连接），
        收齐结果后单事务更新。返回 (重试总数, 成功数)。
        """
        rows = self.conn.execute(
            "SELECT id, url, title FROM bookmarks WHERE fetch_status = 'failed'"
        ).fetchall()
        if not rows:
            return 0, 0
        targets = [(r["id"], r["url"], r["title"]) for r in rows]

        fetched: dict[int, fetcher.FetchResult] = {}
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {
                pool.submit(fetcher.fetch, url, timeout): bm_id
                for bm_id, url, _ in targets
            }
            done = 0
            for fut in as_completed(futures):
                bm_id = futures[fut]
                try:
                    fetched[bm_id] = fut.result()
                except Exception as exc:
                    fetched[bm_id] = fetcher.FetchResult(ok=False, error=str(exc))
                done += 1
                if on_progress:
                    on_progress(done, len(targets))

        ok_count = 0
        try:
            for bm_id, _, old_title in targets:
                result = fetched[bm_id]
                if result.ok:
                    self.conn.execute(
                        """
                        UPDATE bookmarks
                        SET title = ?, description = ?, content = ?,
                            fetch_status = 'ok', updated_at = datetime('now')
                        WHERE id = ?
                        """,
                        (result.title or old_title, result.description, result.content, bm_id),
                    )
                    ok_count += 1
                else:
                    self.conn.execute(
                        "UPDATE bookmarks SET updated_at = datetime('now') WHERE id = ?",
                        (bm_id,),
                    )
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        return len(targets), ok_count

    def delete(self, bookmark_id: int) -> bool:
        cur = self.conn.execute("DELETE FROM bookmarks WHERE id = ?", (bookmark_id,))
        self.conn.commit()
        return cur.rowcount > 0
