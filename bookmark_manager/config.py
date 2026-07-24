"""配置：数据库路径解析。

优先级：--db 命令行参数 > BM_DB_PATH 环境变量 > 默认 ~/.bookmark-manager/bookmarks.db
"""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_DB_PATH = Path.home() / ".bookmark-manager" / "bookmarks.db"
ENV_VAR = "BM_DB_PATH"


def resolve_db_path(cli_arg: str | None = None) -> Path:
    if cli_arg:
        return Path(cli_arg).expanduser()
    env = os.environ.get(ENV_VAR)
    if env:
        return Path(env).expanduser()
    return DEFAULT_DB_PATH
