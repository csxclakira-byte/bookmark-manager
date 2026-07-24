"""导出服务：Markdown 导出（按标签分组）、浏览器书签 HTML 导入。"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from bs4 import BeautifulSoup

from ..models import Bookmark
from .tag_service import TagService


class ExportService:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.tags = TagService(conn)

    def _all_bookmarks(self, tag: str | None = None) -> list[Bookmark]:
        if tag:
            rows = self.conn.execute(
                """
                SELECT b.* FROM bookmarks b
                JOIN bookmark_tags bt ON bt.bookmark_id = b.id
                JOIN tags t ON t.id = bt.tag_id
                WHERE t.name = ? ORDER BY t.name, b.created_at DESC
                """,
                (tag.strip().lower(),),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM bookmarks ORDER BY created_at DESC"
            ).fetchall()
        return [Bookmark.from_row(r, self.tags.tags_of(r["id"])) for r in rows]

    def to_markdown(self, tag: str | None = None) -> str:
        """生成 Markdown 文本：按标签分组，无标签归入「未分类」。"""
        bookmarks = self._all_bookmarks(tag)
        groups: dict[str, list[Bookmark]] = {}
        for bm in bookmarks:
            if bm.tags:
                for t in bm.tags:
                    groups.setdefault(t, []).append(bm)
            else:
                groups.setdefault("未分类", []).append(bm)

        lines = [
            "# 书签导出",
            "",
            f"> 导出时间：{datetime.now().strftime('%Y-%m-%d %H:%M')} · 共 {len(bookmarks)} 条",
            "",
        ]
        for group in sorted(groups):
            lines.append(f"## #{group}")
            lines.append("")
            seen: set[int] = set()
            for bm in groups[group]:
                if bm.id in seen:
                    continue
                seen.add(bm.id)
                lines.append(f"### [{bm.title}]({bm.url})")
                if bm.description:
                    lines.append(f"> {bm.description}")
                meta = f"- 添加时间：{bm.created_at[:10]}"
                if bm.tags:
                    meta += f" · 标签：{', '.join(bm.tags)}"
                if bm.note:
                    meta += f" · 备注：{bm.note}"
                lines.append(meta)
                lines.append("")
        return "\n".join(lines)

    def export_file(self, path: str | Path, tag: str | None = None) -> int:
        """写入 Markdown 文件，返回导出条数。"""
        md = self.to_markdown(tag=tag)
        Path(path).write_text(md, encoding="utf-8")
        return len(self._all_bookmarks(tag))

    @staticmethod
    def parse_browser_html(path: str | Path) -> list[tuple[str, str, list[str]]]:
        """解析 Netscape 格式浏览器书签 HTML。

        返回 [(url, title, tags)]；浏览器文件夹名作为标签。
        """
        soup = BeautifulSoup(Path(path).read_text(encoding="utf-8", errors="ignore"), "html.parser")
        results: list[tuple[str, str, list[str]]] = []
        seen: set[str] = set()
        # 对每个 <a>，文档顺序上最近的 <h3> 即所属文件夹（兼容多层嵌套）
        for a in soup.find_all("a", href=True):
            url = a["href"].strip()
            if not url or url in seen:
                continue
            seen.add(url)
            folder = a.find_previous("h3")
            folder_tags = [folder.get_text(strip=True).lower()] if folder else []
            results.append((url, a.get_text(strip=True), folder_tags))
        return results
