"""数据模型。"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field


@dataclass
class Bookmark:
    id: int
    url: str
    title: str = ""
    description: str = ""
    content: str = ""
    note: str = ""
    fetch_status: str = "pending"  # ok / failed / pending
    created_at: str = ""
    updated_at: str = ""
    tags: list[str] = field(default_factory=list)

    @classmethod
    def from_row(cls, row: sqlite3.Row, tags: list[str] | None = None) -> "Bookmark":
        return cls(
            id=row["id"],
            url=row["url"],
            title=row["title"],
            description=row["description"] or "",
            content=row["content"] or "",
            note=row["note"] or "",
            fetch_status=row["fetch_status"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            tags=tags or [],
        )
