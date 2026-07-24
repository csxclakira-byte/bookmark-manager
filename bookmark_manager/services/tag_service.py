"""标签服务：规范化、多对多关联、重命名/合并。"""

from __future__ import annotations

import sqlite3


def normalize_tag(name: str) -> str:
    return name.strip().lower()


class TagService:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def _ensure(self, name: str) -> int:
        name = normalize_tag(name)
        row = self.conn.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()
        if row:
            return row["id"]
        cur = self.conn.execute("INSERT INTO tags (name) VALUES (?)", (name,))
        return cur.lastrowid

    def tags_of(self, bookmark_id: int) -> list[str]:
        rows = self.conn.execute(
            """
            SELECT t.name FROM tags t
            JOIN bookmark_tags bt ON bt.tag_id = t.id
            WHERE bt.bookmark_id = ? ORDER BY t.name
            """,
            (bookmark_id,),
        ).fetchall()
        return [r["name"] for r in rows]

    def set_tags(self, bookmark_id: int, tags: list[str]) -> None:
        """整体替换书签的标签集合。"""
        self.conn.execute("DELETE FROM bookmark_tags WHERE bookmark_id = ?", (bookmark_id,))
        for name in dict.fromkeys(normalize_tag(t) for t in tags if t.strip()):
            tag_id = self._ensure(name)
            self.conn.execute(
                "INSERT OR IGNORE INTO bookmark_tags (bookmark_id, tag_id) VALUES (?, ?)",
                (bookmark_id, tag_id),
            )

    def list_all(self) -> list[tuple[str, int]]:
        """所有标签及关联书签数，按数量降序。"""
        rows = self.conn.execute(
            """
            SELECT t.name, COUNT(bt.bookmark_id) AS cnt
            FROM tags t
            LEFT JOIN bookmark_tags bt ON bt.tag_id = t.id
            GROUP BY t.id ORDER BY cnt DESC, t.name
            """
        ).fetchall()
        return [(r["name"], r["cnt"]) for r in rows]

    def rename(self, old: str, new: str) -> bool:
        """重命名标签；若新名已存在则合并。"""
        old = normalize_tag(old)
        new = normalize_tag(new)
        old_row = self.conn.execute("SELECT id FROM tags WHERE name = ?", (old,)).fetchone()
        if old_row is None:
            return False
        new_row = self.conn.execute("SELECT id FROM tags WHERE name = ?", (new,)).fetchone()
        if new_row is not None:
            # 合并：把 old 的关联改到 new，再删 old
            self.conn.execute(
                "UPDATE OR IGNORE bookmark_tags SET tag_id = ? WHERE tag_id = ?",
                (new_row["id"], old_row["id"]),
            )
            self.conn.execute("DELETE FROM bookmark_tags WHERE tag_id = ?", (old_row["id"],))
            self.conn.execute("DELETE FROM tags WHERE id = ?", (old_row["id"],))
        else:
            self.conn.execute("UPDATE tags SET name = ? WHERE id = ?", (new, old_row["id"]))
        self.conn.commit()
        return True

    def split_tag(self, name: str) -> tuple[int, list[str]] | None:
        """把含 "/" 的组合标签拆分为多个独立标签。

        对所有带该标签的书签：添加各组成部分标签，然后删除组合标签
        （tags 行删除后 bookmark_tags 关联由外键级联清除）。
        返回 (受影响书签数, 拆分出的标签列表)；
        标签不存在或不含 "/" 时返回 None。
        """
        name = normalize_tag(name)
        parts = [p.strip() for p in name.split("/") if p.strip()]
        if len(parts) < 2:
            return None
        row = self.conn.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()
        if row is None:
            return None
        tag_id = row["id"]
        bookmark_ids = [
            r["bookmark_id"]
            for r in self.conn.execute(
                "SELECT bookmark_id FROM bookmark_tags WHERE tag_id = ?", (tag_id,)
            ).fetchall()
        ]
        for bm_id in bookmark_ids:
            for part in parts:
                part_id = self._ensure(part)
                self.conn.execute(
                    "INSERT OR IGNORE INTO bookmark_tags (bookmark_id, tag_id) VALUES (?, ?)",
                    (bm_id, part_id),
                )
        self.conn.execute("DELETE FROM tags WHERE id = ?", (tag_id,))
        self.conn.commit()
        return len(bookmark_ids), parts
