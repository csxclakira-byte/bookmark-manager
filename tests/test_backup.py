"""备份/恢复测试（v1.1 R2）：端到端还原、自动备份、保留策略。"""

import gzip

import pytest

from bookmark_manager.db import connect
from bookmark_manager.services import BookmarkService, backup_service


@pytest.fixture()
def db_path(tmp_path):
    path = tmp_path / "bookmarks.db"
    conn = connect(path)
    bm_svc = BookmarkService(conn)
    for i in range(3):
        bm, _ = bm_svc.add(f"https://example.com/p{i}", tags=["t"], fetch_metadata=False)
        bm_svc.update(bm.id, title=f"页面{i}")
    conn.close()
    return path


def _count_rows(path):
    conn = connect(path)
    n = conn.execute("SELECT COUNT(*) AS c FROM bookmarks").fetchone()["c"]
    conn.close()
    return n


# ---- 备份 ----

def test_backup_creates_gzip(db_path):
    dest = backup_service.backup(db_path)
    assert dest.exists()
    assert dest.name.startswith("bookmarks-")
    assert dest.name.endswith(".db.gz")
    # gzip 魔数 + 解压后与源库一致
    raw = gzip.open(dest, "rb").read()
    assert raw == db_path.read_bytes()


def test_backup_missing_db_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        backup_service.backup(tmp_path / "not-exist.db")


def test_backup_prunes_old(db_path):
    for _ in range(5):
        backup_service.backup(db_path, keep=3)
    files = backup_service.list_backups(db_path)
    assert len(files) == 3  # 只保留最近 3 份


# ---- 恢复（端到端） ----

def test_restore_roundtrip(db_path):
    dest = backup_service.backup(db_path)
    # 删掉全部数据模拟误操作
    conn = connect(db_path)
    conn.execute("DELETE FROM bookmarks")
    conn.commit()
    conn.close()
    assert _count_rows(db_path) == 0

    backup_service.restore(dest, db_path)
    assert _count_rows(db_path) == 3

    # 内容（含标题）完整还原
    conn = connect(db_path)
    bm = BookmarkService(conn).get_by_url("https://example.com/p1")
    assert bm.title == "页面1"
    assert bm.tags == ["t"]
    conn.close()


def test_restore_auto_backs_up_current(db_path):
    dest = backup_service.backup(db_path)
    # 改数据后恢复：当前状态应先被自动备份
    conn = connect(db_path)
    BookmarkService(conn).add("https://example.com/new", fetch_metadata=False)
    conn.close()

    safety = backup_service.restore(dest, db_path)
    assert safety is not None and safety.exists()
    assert "prerestore" in safety.name
    # 自动备份里应有 4 条（含新增的）
    import tempfile, shutil
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        tmp_path = tmp.name
    with gzip.open(safety, "rb") as fin, open(tmp_path, "wb") as fout:
        shutil.copyfileobj(fin, fout)
    assert _count_rows(tmp_path) == 4


def test_restore_missing_file_raises(db_path):
    with pytest.raises(FileNotFoundError):
        backup_service.restore(db_path.parent / "not-exist.db.gz", db_path)
