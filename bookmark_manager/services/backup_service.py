"""备份服务：数据库压缩备份与恢复。

纯文件操作（gzip 压缩），不要求数据库连接处于打开状态；
恢复前应确保没有进程正在写入数据库。
"""

from __future__ import annotations

import gzip
import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

DEFAULT_KEEP = 10  # 默认保留最近 10 份备份


def default_backup_dir(db_path: Path) -> Path:
    """默认备份目录：与数据库同级的 backups/ 子目录。"""
    return Path(db_path).parent / "backups"


def backup(
    db_path: str | Path,
    backup_dir: str | Path | None = None,
    keep: int = DEFAULT_KEEP,
    suffix: str = "",
) -> Path:
    """把数据库 gzip 压缩为带时间戳的备份文件，返回备份路径。

    文件名：bookmarks-YYYYMMDD-HHMMSS[.suffix].db.gz
    每次备份后清理旧文件，只保留最近 keep 份。
    数据库文件不存在时抛出 FileNotFoundError。
    """
    db_path = Path(db_path)
    if not db_path.exists():
        raise FileNotFoundError(f"数据库不存在：{db_path}")

    backup_dir = Path(backup_dir) if backup_dir else default_backup_dir(db_path)
    backup_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    name = f"{db_path.stem}-{stamp}{('.' + suffix) if suffix else ''}.db.gz"
    dest = backup_dir / name

    with open(db_path, "rb") as fin, gzip.open(dest, "wb", compresslevel=6) as fout:
        shutil.copyfileobj(fin, fout)

    _prune(backup_dir, db_path.stem, keep)
    return dest


def restore(
    backup_file: str | Path,
    db_path: str | Path,
    auto_backup: bool = True,
) -> Path | None:
    """从备份恢复数据库，返回恢复前的自动备份路径（未做则为 None）。

    - auto_backup=True：恢复前先把当前库备份一份（防误操作）
    - 解压先写入临时文件再原子替换，避免半成品损坏数据库
    """
    backup_file = Path(backup_file)
    db_path = Path(db_path)
    if not backup_file.exists():
        raise FileNotFoundError(f"备份文件不存在：{backup_file}")

    safety: Path | None = None
    if auto_backup and db_path.exists():
        safety = backup(db_path, suffix="prerestore")

    fd, tmp_name = tempfile.mkstemp(dir=str(db_path.parent), suffix=".restore-tmp")
    try:
        with os.fdopen(fd, "wb") as fout, gzip.open(backup_file, "rb") as fin:
            shutil.copyfileobj(fin, fout)
        os.replace(tmp_name, db_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return safety


def list_backups(db_path: str | Path, backup_dir: str | Path | None = None) -> list[Path]:
    """列出全部备份文件，新的在前。"""
    backup_dir = Path(backup_dir) if backup_dir else default_backup_dir(Path(db_path))
    if not backup_dir.exists():
        return []
    files = [f for f in backup_dir.glob(f"{Path(db_path).stem}-*.db.gz") if f.is_file()]
    return sorted(files, key=lambda f: f.name, reverse=True)


def _prune(backup_dir: Path, stem: str, keep: int) -> None:
    """只保留最近 keep 份备份，删除更旧的。"""
    files = sorted(backup_dir.glob(f"{stem}-*.db.gz"), key=lambda f: f.name, reverse=True)
    for old in files[keep:]:
        try:
            old.unlink()
        except OSError:
            pass
