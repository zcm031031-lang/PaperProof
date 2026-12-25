"""真实库访问策略：进程三态（A）与数据库身份三态（B）及组合规则。"""

from __future__ import annotations

import os
import pathlib
import types

import pytest

import config
from database import db
from scripts import init_db


@pytest.fixture(autouse=True)
def _reset_guard_state(monkeypatch):
    monkeypatch.setattr(db, "_TEST_MODE_LATCH", False)
    for name in (
        "PAPERPROOF_TEST_MODE",
        "PYTEST_VERSION",
        "PYTEST_CURRENT_TEST",
        "PYTEST_ADDOPTS",
        "PAPERPROOF_STARTUP_VERIFIED",
        "PAPERPROOF_ALLOW_REAL_DB",
        "PAPERPROOF_ALLOW_REAL_STORAGE",
        "PAPERPROOF_STORAGE_DIR",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture()
def fake_real(tmp_path, monkeypatch):
    path = tmp_path / "paperproof.db"
    monkeypatch.setattr(config, "REAL_DB_PATH", path)
    return path


# ---------------------------------------------------------------- A 进程识别

def test_launcher_sentinel_is_test():
    os.environ["PAPERPROOF_TEST_MODE"] = "1"
    assert db.detect_process_mode() == db.PROCESS_TEST


def test_pytest_version_is_test_even_without_current_test():
    os.environ["PYTEST_VERSION"] = "9.2.0"
    assert db.detect_process_mode() == db.PROCESS_TEST


def test_current_test_is_test_without_parsing_format():
    os.environ["PYTEST_CURRENT_TEST"] = "任意非标准文本"
    assert db.detect_process_mode() == db.PROCESS_TEST


def test_missing_current_test_is_unknown_not_non_test(monkeypatch):
    # pytest 在测试执行期会重新写入 PYTEST_CURRENT_TEST；用空环境模拟强信号缺失。
    monkeypatch.setattr(db, "os", types.SimpleNamespace(environ={}))
    assert db.detect_process_mode() == db.PROCESS_UNKNOWN


def test_addopts_alone_is_not_test(monkeypatch):
    shim = types.SimpleNamespace(environ={"PYTEST_ADDOPTS": "-q"})
    monkeypatch.setattr(db, "os", shim)
    assert db.detect_process_mode() != db.PROCESS_TEST


def test_early_python_m_invocation_is_unknown(monkeypatch):
    monkeypatch.setattr(db, "os", types.SimpleNamespace(environ={}))
    monkeypatch.setattr(db, "sys", types.SimpleNamespace(argv=["-m", "-s"], modules={}))
    assert db.detect_process_mode() == db.PROCESS_UNKNOWN


def test_pytest_console_entry_without_strong_signal_is_unknown(monkeypatch):
    monkeypatch.setattr(db, "os", types.SimpleNamespace(environ={}, path=os.path))
    monkeypatch.setattr(
        db, "sys", types.SimpleNamespace(argv=["pytest.exe"], modules={})
    )
    assert db.detect_process_mode() == db.PROCESS_UNKNOWN


def test_plain_python_without_signals_is_non_test(monkeypatch):
    # 纯 python / 手工进程；.pth/usercustomize 早期导入若走此形态，代码无法识别，
    # 属于明确不支持的启动方式，必须使用受控启动器。
    monkeypatch.setattr(db, "os", types.SimpleNamespace(environ={}, path=os.path))
    monkeypatch.setattr(
        db, "sys", types.SimpleNamespace(argv=["python.exe"], modules={})
    )
    assert db.detect_process_mode() == db.PROCESS_NON_TEST


def test_marker_is_monotonic_after_env_removed():
    os.environ["PAPERPROOF_TEST_MODE"] = "1"
    assert db.detect_process_mode() == db.PROCESS_TEST
    for name in ("PAPERPROOF_TEST_MODE", "PYTEST_CURRENT_TEST"):
        os.environ.pop(name, None)
    assert db.detect_process_mode() == db.PROCESS_TEST


def test_zero_does_not_reset_marker():
    os.environ["PAPERPROOF_TEST_MODE"] = "1"
    assert db.detect_process_mode() == db.PROCESS_TEST
    os.environ["PAPERPROOF_TEST_MODE"] = "0"
    os.environ.pop("PYTEST_CURRENT_TEST", None)
    os.environ.pop("PYTEST_VERSION", None)
    assert db.detect_process_mode() == db.PROCESS_TEST


# ---------------------------------------------------------------- B 身份识别

def test_identity_exact_real(fake_real):
    assert db.identify_database(fake_real) == db.DB_REAL
    assert db.identify_database(str(fake_real) + "-wal") == db.DB_REAL
    assert db.identify_database(str(fake_real) + "-shm") == db.DB_REAL


def test_identity_hardlink(fake_real):
    fake_real.write_bytes(b"real")
    alias = fake_real.parent / "alias.db"
    try:
        os.link(fake_real, alias)
    except OSError as exc:  # pragma: no cover - 文件系统不支持硬链接
        pytest.skip(f"无法创建硬链接：{exc}")
    assert db.identify_database(alias) == db.DB_REAL


def test_identity_case_and_dotdot(fake_real):
    fake_real.write_bytes(b"real")
    upper = fake_real.parent / fake_real.name.upper()
    assert db.identify_database(upper) == db.DB_REAL
    (fake_real.parent / "sub").mkdir()
    assert db.identify_database(fake_real.parent / "sub" / ".." / fake_real.name) == db.DB_REAL


def test_identity_missing_same_name_under_other_dir_is_independent(fake_real, tmp_path):
    fake_real.write_bytes(b"real")
    outside = tmp_path / "outside"
    outside.mkdir()
    other = outside / fake_real.name
    assert db.identify_database(other) == db.DB_INDEPENDENT


def test_identity_missing_same_name_under_real_parent_is_unknown(fake_real):
    fake_real.write_bytes(b"real")
    unknown = fake_real.parent / "newdir" / fake_real.name
    assert db.identify_database(unknown) == db.DB_UNKNOWN


def test_identity_uri_is_unknown():
    assert db.identify_database("file:C:/x.db?mode=ro") == db.DB_UNKNOWN


def test_identity_invalid_stat_is_unknown(fake_real, monkeypatch):
    fake_real.write_bytes(b"real")
    alias = fake_real.parent / "alias.db"
    try:
        os.link(fake_real, alias)
    except OSError as exc:  # pragma: no cover
        pytest.skip(f"无法创建硬链接：{exc}")
    target = str(alias)
    original = pathlib.Path.stat

    class _Bad:
        st_dev = 0
        st_ino = 0

    def _stat(self, *args, **kwargs):
        if str(self) == target:
            return _Bad()
        return original(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "stat", _stat)
    assert db.identify_database(alias) == db.DB_UNKNOWN


# ---------------------------------------------------------------- 组合规则

def test_test_plus_real_is_refused(fake_real):
    with pytest.raises(db.DatabaseConfigurationError, match="真实数据库"):
        db.assert_path_allowed(fake_real, "测试")


def test_test_plus_unknown_is_refused(fake_real):
    fake_real.write_bytes(b"real")
    unknown = fake_real.parent / "newdir" / fake_real.name
    with pytest.raises(db.DatabaseConfigurationError, match="真实数据库"):
        db.assert_path_allowed(unknown, "测试")


def test_test_plus_independent_is_allowed(fake_real, tmp_path):
    fake_real.write_bytes(b"baseline")
    db.assert_path_allowed(tmp_path / "independent.db", "测试")


def test_non_test_plus_real_is_refused_without_explicit_ack(fake_real, monkeypatch):
    monkeypatch.setattr(db, "detect_process_mode", lambda: db.PROCESS_NON_TEST)
    with pytest.raises(db.DatabaseConfigurationError, match="真实数据库"):
        db.assert_path_allowed(fake_real, "人工")


def test_non_test_plus_real_is_allowed_only_with_exact_ack(fake_real, monkeypatch):
    monkeypatch.setattr(db, "detect_process_mode", lambda: db.PROCESS_NON_TEST)
    monkeypatch.setenv("PAPERPROOF_ALLOW_REAL_DB", "yes")
    with pytest.raises(db.DatabaseConfigurationError, match="真实数据库"):
        db.assert_path_allowed(fake_real, "人工")
    monkeypatch.setenv("PAPERPROOF_ALLOW_REAL_DB", "1")
    db.assert_path_allowed(fake_real, "人工")


def test_non_test_plus_independent_is_allowed(fake_real, tmp_path, monkeypatch):
    fake_real.write_bytes(b"baseline")
    monkeypatch.setattr(db, "detect_process_mode", lambda: db.PROCESS_NON_TEST)
    db.assert_path_allowed(tmp_path / "independent.db", "人工")


def test_non_test_plus_unknown_is_refused(fake_real, monkeypatch):
    fake_real.write_bytes(b"real")
    monkeypatch.setattr(db, "detect_process_mode", lambda: db.PROCESS_NON_TEST)
    unknown = fake_real.parent / "newdir" / fake_real.name
    with pytest.raises(db.DatabaseConfigurationError, match="真实数据库"):
        db.assert_path_allowed(unknown, "人工")


def test_unknown_mode_refuses_independent_unless_verified(fake_real, tmp_path, monkeypatch):
    fake_real.write_bytes(b"baseline")
    monkeypatch.setattr(db, "detect_process_mode", lambda: db.PROCESS_UNKNOWN)
    target = tmp_path / "independent.db"
    with pytest.raises(db.DatabaseConfigurationError, match="真实数据库"):
        db.assert_path_allowed(target, "未知")
    os.environ["PAPERPROOF_STARTUP_VERIFIED"] = "1"
    db.assert_path_allowed(target, "未知")


def test_unknown_mode_flag_does_not_allow_unknown_identity(fake_real, monkeypatch):
    fake_real.write_bytes(b"baseline")
    monkeypatch.setattr(db, "detect_process_mode", lambda: db.PROCESS_UNKNOWN)
    os.environ["PAPERPROOF_STARTUP_VERIFIED"] = "1"
    unknown = fake_real.parent / "newdir" / fake_real.name
    with pytest.raises(db.DatabaseConfigurationError, match="真实数据库"):
        db.assert_path_allowed(unknown, "未知")


def test_missing_real_baseline_makes_other_paths_unknown(fake_real, tmp_path, monkeypatch):
    # 真实库文件不存在 → 身份基准缺失 → 其他路径不得判为 independent。
    other = tmp_path / "other.db"
    other.write_bytes(b"x")
    assert db.identify_database(other) == db.DB_UNKNOWN
    with pytest.raises(db.DatabaseConfigurationError, match="真实数据库"):
        db.assert_path_allowed(other, "测试")


def test_missing_real_baseline_hardlink_is_unknown(fake_real, tmp_path):
    # 真实库被移走/删除后，遗留硬链接无法证明身份 → unknown（拒绝），不得放行。
    leftover = tmp_path / "leftover.db"
    leftover.write_bytes(b"data")
    alias = tmp_path / "alias.db"
    try:
        os.link(leftover, alias)
    except OSError as exc:  # pragma: no cover
        pytest.skip(f"无法创建硬链接：{exc}")
    assert db.identify_database(alias) == db.DB_UNKNOWN


def test_unknown_plus_real_and_unknown_are_refused(fake_real, monkeypatch):
    fake_real.write_bytes(b"real")
    monkeypatch.setattr(db, "detect_process_mode", lambda: db.PROCESS_UNKNOWN)
    with pytest.raises(db.DatabaseConfigurationError, match="真实数据库"):
        db.assert_path_allowed(fake_real, "未知")
    unknown = fake_real.parent / "newdir" / fake_real.name
    with pytest.raises(db.DatabaseConfigurationError, match="真实数据库"):
        db.assert_path_allowed(unknown, "未知")


# ---------------------------------------------------------------- 入口与副作用

def test_connect_refuses_without_side_effects(fake_real):
    with pytest.raises(db.DatabaseConfigurationError):
        db.connect(fake_real)
    assert not fake_real.exists()
    assert not pathlib.Path(str(fake_real) + "-wal").exists()
    assert not pathlib.Path(str(fake_real) + "-shm").exists()


def test_initialize_refuses_without_side_effects(fake_real):
    with pytest.raises(db.DatabaseConfigurationError):
        init_db.initialize(fake_real)
    assert not fake_real.exists()


def test_version_probe_refuses_without_side_effects(fake_real):
    with pytest.raises(db.DatabaseConfigurationError):
        init_db._existing_version(fake_real)
    assert not fake_real.exists()


def test_backup_source_refuses_and_creates_no_dir(fake_real, tmp_path, monkeypatch):
    backups = tmp_path / "backups"
    monkeypatch.setattr(config, "BACKUPS_DIR", backups)
    with pytest.raises(db.DatabaseConfigurationError):
        db.backup_database(fake_real)
    assert not backups.exists()


def test_backup_target_is_guarded(fake_real):
    with pytest.raises(db.DatabaseConfigurationError, match="真实数据库"):
        db.assert_path_allowed(fake_real, "备份目标")


def test_env_allow_flag_cannot_bypass(fake_real, monkeypatch):
    monkeypatch.setenv("PAPERPROOF_ALLOW_REAL_DB", "1")
    with pytest.raises(db.DatabaseConfigurationError):
        db.connect(fake_real)
    assert not fake_real.exists()


def test_cli_refuses_before_ensure_directories(fake_real, monkeypatch):
    called: list[int] = []
    monkeypatch.setattr(config, "ensure_directories", lambda: called.append(1))
    assert init_db.main(["--db", str(fake_real)]) == 2
    assert called == []
    assert not fake_real.exists()


def test_import_phase_without_current_test_still_refused(fake_real):
    os.environ["PYTEST_VERSION"] = "9.2.0"
    with pytest.raises(db.DatabaseConfigurationError):
        db.connect(fake_real)
    assert not fake_real.exists()


def test_hardlink_alias_refused_and_real_bytes_unchanged(fake_real):
    fake_real.write_bytes(b"real-bytes")
    alias = fake_real.parent / "alias.db"
    try:
        os.link(fake_real, alias)
    except OSError as exc:  # pragma: no cover
        pytest.skip(f"无法创建硬链接：{exc}")
    with pytest.raises(db.DatabaseConfigurationError):
        db.connect(alias)
    assert fake_real.read_bytes() == b"real-bytes"


def test_refusal_keeps_real_file_bytes_mtime_and_no_wal(fake_real):
    fake_real.write_bytes(b"real-bytes")
    before = fake_real.stat()
    with pytest.raises(db.DatabaseConfigurationError):
        db.connect(fake_real)
    after = fake_real.stat()
    assert after.st_size == before.st_size
    assert after.st_mtime_ns == before.st_mtime_ns
    assert fake_real.read_bytes() == b"real-bytes"
    assert not pathlib.Path(str(fake_real) + "-wal").exists()
    assert not pathlib.Path(str(fake_real) + "-shm").exists()


def test_symlink_alias_refused_or_skipped(fake_real):
    fake_real.write_bytes(b"real")
    alias = fake_real.parent / "symlink.db"
    try:
        os.symlink(fake_real, alias)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"无法创建符号链接：{exc}")
    assert db.identify_database(alias) == db.DB_REAL
    with pytest.raises(db.DatabaseConfigurationError):
        db.connect(alias)


def test_junction_alias_refused_or_skipped(fake_real, tmp_path):
    import subprocess

    real_dir = tmp_path / "real_dir"
    real_dir.mkdir()
    real_file = real_dir / fake_real.name
    real_file.write_bytes(b"real")
    link_dir = tmp_path / "link_dir"
    result = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link_dir), str(real_dir)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0 or not (link_dir / fake_real.name).exists():
        pytest.skip("当前环境无法创建或遍历 junction")
    assert db.identify_database(link_dir / fake_real.name) == db.DB_REAL
