"""真实库拦截测试（ADR-013、阶段一修正）。

1. 测试工具层：``tests/conftest.py`` 自动把默认路径指向临时目录。
2. 数据库工厂层：``database/db.py`` 在 pytest 进程**无条件**拒绝真实库。
3. 初始化/迁移层：``scripts/init_db.py::initialize`` 与 CLI 同样无条件拒绝。

本文件只把临时路径“当作”真实库来验证守卫，不会打开 ``data/paperproof.db``。
"""

from __future__ import annotations

import pytest

import config
from database import db
from scripts import init_db


def test_db_factory_refuses_real_database_under_pytest(tmp_path, monkeypatch):
    fake_real = tmp_path / "paperproof.db"
    monkeypatch.setattr(config, "REAL_DB_PATH", fake_real)

    with pytest.raises(db.DatabaseConfigurationError, match="真实数据库"):
        db.connect(fake_real)
    assert not fake_real.exists()


def test_db_factory_cannot_bypass_with_env_under_pytest(tmp_path, monkeypatch):
    fake_real = tmp_path / "paperproof.db"
    monkeypatch.setattr(config, "REAL_DB_PATH", fake_real)
    monkeypatch.setenv("PAPERPROOF_ALLOW_REAL_DB", "1")

    with pytest.raises(db.DatabaseConfigurationError, match="环境变量不可绕过|禁止"):
        db.connect(fake_real)
    assert not fake_real.exists()


def test_cli_refuses_real_database_under_pytest_even_with_env(
    tmp_path, monkeypatch, capsys
):
    fake_real = tmp_path / "paperproof.db"
    monkeypatch.setattr(config, "REAL_DB_PATH", fake_real)
    monkeypatch.setattr(config, "DB_PATH", fake_real)
    monkeypatch.setenv("PAPERPROOF_ALLOW_REAL_DB", "1")

    assert init_db.main([]) == 2
    assert not fake_real.exists()
    assert "REFUSED" in capsys.readouterr().out


def test_initialize_refuses_real_database_under_pytest_even_with_env(
    tmp_path, monkeypatch
):
    fake_real = tmp_path / "paperproof.db"
    monkeypatch.setattr(config, "REAL_DB_PATH", fake_real)
    monkeypatch.setenv("PAPERPROOF_ALLOW_REAL_DB", "1")

    with pytest.raises(db.DatabaseConfigurationError, match="真实数据库"):
        init_db.initialize(fake_real)
    assert not fake_real.exists()


def test_probe_refuses_real_database_under_pytest_even_with_env(
    tmp_path, monkeypatch
):
    fake_real = tmp_path / "paperproof.db"
    monkeypatch.setattr(config, "REAL_DB_PATH", fake_real)
    monkeypatch.setenv("PAPERPROOF_ALLOW_REAL_DB", "1")

    with pytest.raises(db.DatabaseConfigurationError, match="真实数据库"):
        init_db._existing_version(fake_real)
    assert not fake_real.exists()


def test_backup_refuses_real_database_under_pytest(tmp_path, monkeypatch):
    fake_real = tmp_path / "paperproof.db"
    monkeypatch.setattr(config, "REAL_DB_PATH", fake_real)
    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "backups")
    monkeypatch.setenv("PAPERPROOF_ALLOW_REAL_DB", "1")

    with pytest.raises(db.DatabaseConfigurationError, match="真实数据库"):
        db.backup_database(fake_real)
    assert not (tmp_path / "backups").exists()


def test_non_pytest_process_requires_explicit_ack_for_real_path(tmp_path, monkeypatch):
    """非测试进程默认仍拒绝正式库；显式确认开关下才可连接（不创建真实库）。"""

    fake_real = tmp_path / "paperproof.db"
    monkeypatch.setattr(config, "REAL_DB_PATH", fake_real)
    # 内部识别函数改为三态后，测试通过替换进程模式模拟非测试进程；断言不变。
    monkeypatch.setattr(db, "detect_process_mode", lambda: db.PROCESS_NON_TEST)

    with pytest.raises(db.DatabaseConfigurationError, match="真实数据库"):
        db.connect(fake_real)
    assert not fake_real.exists()

    monkeypatch.setenv("PAPERPROOF_ALLOW_REAL_DB", "1")
    conn = db.connect(fake_real)
    try:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        database_list = conn.execute("PRAGMA database_list").fetchall()
        assert database_list[0][2] == str(fake_real)
    finally:
        conn.close()
