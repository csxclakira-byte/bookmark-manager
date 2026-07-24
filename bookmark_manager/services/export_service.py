"""导出服务：Markdown 导出（按标签分组）、浏览器书签 HTML 导入。"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from bs4 import BeautifulSoup

from ..models import Bookmark
from ..timefilter import build_time_clause
from .tag_service import TagService


class ExportService:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.tags = TagService(conn)

    def _all_bookmarks(
        self,
        tag: str | None = None,
        since: str | None = None,
        before: str | None = None,
    ) -> list[Bookmark]:
        time_clause, time_params = build_time_clause(since, before)
        conditions = [time_clause] if time_clause else []
        join = ""
        params: list = []
        if tag:
            join = """
                JOIN bookmark_tags bt ON bt.bookmark_id = b.id
                JOIN tags t ON t.id = bt.tag_id
            """
            conditions.append("t.name = ?")
            params.append(tag.strip().lower())
        params.extend(time_params)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        rows = self.conn.execute(
            f"SELECT b.* FROM bookmarks b{join} {where} ORDER BY b.created_at DESC",
            params,
        ).fetchall()
        return [Bookmark.from_row(r, self.tags.tags_of(r["id"])) for r in rows]

    def to_markdown(
        self,
        tag: str | None = None,
        since: str | None = None,
        before: str | None = None,
    ) -> str:
        """生成 Markdown 文本：按标签分组，无标签归入「未分类」。"""
        bookmarks = self._all_bookmarks(tag, since=since, before=before)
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

    def export_file(
        self,
        path: str | Path,
        tag: str | None = None,
        since: str | None = None,
        before: str | None = None,
    ) -> int:
        """写入 Markdown 文件，返回导出条数。"""
        md = self.to_markdown(tag=tag, since=since, before=before)
        Path(path).write_text(md, encoding="utf-8")
        return len(self._all_bookmarks(tag, since=since, before=before))

    @staticmethod
    def parse_browser_html(
        path: str | Path,
        split_nested: bool = True,
    ) -> list[tuple[str, str, list[str]]]:
        """解析 Netscape 格式浏览器书签 HTML。

        返回 [(url, title, tags)]。
        - split_nested=True（默认）：嵌套文件夹的完整路径拆成多个标签，
          如「Python/异步」下的书签获得 ["python", "异步"]
        - split_nested=False：v1.0 行为，只取最内层文件夹名作单个标签
        """
        soup = BeautifulSoup(Path(path).read_text(encoding="utf-8", errors="ignore"), "html.parser")
        results: list[tuple[str, str, list[str]]] = []
        seen: set[str] = set()
        root = soup.find("dl")
        if root is None:
            return results
        for path_tags, a in ExportService._walk_dl(root, []):
            url = a["href"].strip()
            if not url or url in seen:
                continue
            seen.add(url)
            tags = path_tags if split_nested else path_tags[-1:]
            results.append((url, a.get_text(strip=True), tags))
        return results

    @staticmethod
    def _walk_dl(dl, path: list[str]):
        """递归遍历书签树，产出 (文件夹路径, <a> 节点)。

        Netscape 格式中 <DT><H3>文件夹</H3> 后面紧跟一个 <DL> 装子项；
        html.parser 不会自动闭合 <p>，DT 常被包在 <p> 里，
        所以按「最近的 DL 祖先是否就是当前层」判断层级归属。
        """
        for dt in dl.find_all("dt"):
            # 只处理直接属于当前层的 DT；更深层级的交给递归
            if dt.find_parent("dl") is not dl:
                continue
            # 注意：Netscape 格式不写 </DT>，DT 会嵌套包含后续内容，
            # 必须 recursive=False 只查直接子节点，否则会把链接 DT 误判为文件夹
            h3 = dt.find("h3", recursive=False)
            a = dt.find("a", href=True, recursive=False)
            if h3 is not None:
                # 文档顺序上紧随其后的第一个 DL 即该文件夹的内容
                sub_dl = dt.find_next("dl")
                if sub_dl is not None:
                    yield from ExportService._walk_dl(
                        sub_dl, path + [h3.get_text(strip=True).lower()]
                    )
            elif a is not None:
                yield path, a
