"""时间筛选工具：把用户输入的本地时间转成 UTC 比较串。

数据库 created_at 用 SQLite datetime('now') 存储（UTC，"YYYY-MM-DD HH:MM:SS"），
用户输入按本地时区解释，比较前统一转 UTC。
"""

from __future__ import annotations

from datetime import datetime, timezone


def to_utc_str(value: str) -> str:
    """解析 '2026-07-01' 或 '2026-07-01 10:00'（本地时区），返回 UTC 比较串。

    非法格式抛出 ValueError。
    """
    try:
        dt = datetime.fromisoformat(value.strip())
    except ValueError:
        raise ValueError(f"无法解析时间：{value!r}（支持 YYYY-MM-DD 或 YYYY-MM-DD HH:MM）")
    if dt.tzinfo is None:
        dt = dt.astimezone()  # 无时区信息 → 按本地时区解释
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def build_time_clause(
    since: str | None,
    before: str | None,
    column: str = "b.created_at",
) -> tuple[str, list[str]]:
    """生成时间范围 WHERE 片段和参数。since/before 为 None 时不加条件。"""
    clauses: list[str] = []
    params: list[str] = []
    if since:
        clauses.append(f"{column} >= ?")
        params.append(to_utc_str(since))
    if before:
        clauses.append(f"{column} <= ?")
        params.append(to_utc_str(before))
    return (" AND ".join(clauses), params)
