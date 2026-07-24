"""统计服务：bm stats 数据汇总（v1.1 R4）。"""

from __future__ import annotations

import sqlite3


class StatsService:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def overview(self) -> dict:
        """总数、抓取状态分布。"""
        total = self.conn.execute("SELECT COUNT(*) AS c FROM bookmarks").fetchone()["c"]
        status_rows = self.conn.execute(
            "SELECT fetch_status, COUNT(*) AS c FROM bookmarks GROUP BY fetch_status"
        ).fetchall()
        status = {r["fetch_status"]: r["c"] for r in status_rows}
        return {"total": total, "status": status}

    def top_tags(self, limit: int = 10) -> list[tuple[str, int]]:
        """书签数最多的标签。"""
        rows = self.conn.execute(
            """
            SELECT t.name, COUNT(bt.bookmark_id) AS c
            FROM tags t
            JOIN bookmark_tags bt ON bt.tag_id = t.id
            GROUP BY t.id ORDER BY c DESC, t.name LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [(r["name"], r["c"]) for r in rows]

    def recent_daily(self, days: int = 30) -> list[tuple[str, int]]:
        """近 N 天每天新增数（按 UTC 日期，空缺补 0），旧的在前。"""
        rows = self.conn.execute(
            """
            SELECT date(created_at) AS d, COUNT(*) AS c
            FROM bookmarks
            WHERE created_at >= datetime('now', ?)
            GROUP BY date(created_at) ORDER BY d
            """,
            (f"-{days} days",),
        ).fetchall()
        by_day = {r["d"]: r["c"] for r in rows}
        # 补零：生成连续日期序列
        from datetime import date, timedelta

        result = []
        today = date.today()
        for i in range(days - 1, -1, -1):
            d = (today - timedelta(days=i)).isoformat()
            result.append((d, by_day.get(d, 0)))
        return result
