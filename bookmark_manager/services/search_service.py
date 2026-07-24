"""检索服务：FTS5 trigram 全文搜索 + 短关键词 LIKE 兜底。"""

from __future__ import annotations

import re
import sqlite3

from ..models import Bookmark
from .tag_service import TagService

_TOKEN_RE = re.compile(r"[一-鿿]+|[\w]+")
MIN_TRIGRAM_LEN = 3  # trigram 分词器要求查询 token 至少 3 个字符


class SearchService:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.tags = TagService(conn)

    def search(
        self,
        keyword: str,
        tag: str | None = None,
        limit: int = 20,
    ) -> list[Bookmark]:
        """全文搜索标题/描述/正文。

        - FTS5 trigram 分词：中文子串匹配、拉丁词子串匹配（如 async 命中 asyncio）
        - trigram 要求每个 token ≥ 3 字符，过短的查询回退到 LIKE 扫描
        """
        tokens = _TOKEN_RE.findall(keyword)
        if not tokens:
            return []
        if all(len(t) >= MIN_TRIGRAM_LEN for t in tokens):
            return self._fts_search(tokens, tag=tag, limit=limit)
        return self._like_search(tokens, tag=tag, limit=limit)

    def _fts_search(self, tokens: list[str], tag: str | None, limit: int) -> list[Bookmark]:
        # bm25() 与 MATCH 必须使用 FTS 表原名（SQLite 辅助函数不支持别名）
        match = " AND ".join(f'"{t}"' for t in tokens)
        sql = """
            SELECT b.*, bm25(bookmarks_fts) AS rank
            FROM bookmarks_fts
            JOIN bookmarks b ON b.id = bookmarks_fts.rowid
        """
        params: list = []
        if tag:
            sql += """
                JOIN bookmark_tags bt ON bt.bookmark_id = b.id
                JOIN tags t ON t.id = bt.tag_id AND t.name = ?
            """
            params.append(tag.strip().lower())
        sql += " WHERE bookmarks_fts MATCH ? ORDER BY rank LIMIT ?"
        params.extend([match, limit])
        rows = self.conn.execute(sql, params).fetchall()
        return [Bookmark.from_row(r, self.tags.tags_of(r["id"])) for r in rows]

    def _like_search(self, tokens: list[str], tag: str | None, limit: int) -> list[Bookmark]:
        sql = "SELECT b.* FROM bookmarks b"
        params: list = []
        if tag:
            sql += """
                JOIN bookmark_tags bt ON bt.bookmark_id = b.id
                JOIN tags t ON t.id = bt.tag_id AND t.name = ?
            """
            params.append(tag.strip().lower())
        clauses = []
        for t in tokens:
            clauses.append("(b.title LIKE ? OR b.description LIKE ? OR b.content LIKE ?)")
            like = f"%{t}%"
            params.extend([like, like, like])
        sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY b.created_at DESC LIMIT ?"
        params.append(limit)
        rows = self.conn.execute(sql, params).fetchall()
        return [Bookmark.from_row(r, self.tags.tags_of(r["id"])) for r in rows]
