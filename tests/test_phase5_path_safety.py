"""Phase 5 路径安全加固测试：缺省即拒绝、正式数据显式确认、storage 全子树与动态隔离证明。

安全边界：
- 所有"正式路径"都在 pytest 临时目录内伪造（``fake_formal/...``），不连接真实库、
  不读写真实 ``storage/``，不运行 init_db 的正式库默认路径，不做 Schema 迁移；
- 每个断言都要求"失败早于副作用"（目录/数据库文件/标记文件不存在）。
"""

from __future__ import annotations

import importlib.util
import locale
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import config
from database import db
from scripts import init_db
from services import attachment_service, feedback_service, paper_service, report_service

PROJECT_ROOT = Path(__file__).resolve().parents[1]
APP_FILE = str(PROJECT_ROOT / "app.py")
REAL_DATA_ROOT = PROJECT_ROOT / "data"
REAL_STORAGE_ROOT = PROJECT_ROOT / "storage"

SUBDIR_NAMES = {
    "UPLOADS_DIR": "uploads",
    "ATTACHMENTS_DIR": "attachments",
    "REPORTS_DIR": "reports",
    "AUDIT_DIR": "audit",
    "BACKUPS_DIR": "backups",
    "FEEDBACK_DIR": "feedback",
}


def _page_text(at: AppTest) -> str:
    parts: list[str] = []
    for name in (
        "title",
        "header",
        "subheader",
        "markdown",
        "caption",
        "text",
        "info",
        "warning",
        "success",
        "error",
        "code",
    ):
        for element in getattr(at, name, []):
            value = getattr(element, "value", "")
            if value:
                parts.append(str(value))
    return "\n".join(parts)


@pytest.fixture()
def fake_formal(tmp_path, monkeypatch):
    """在临时目录内伪造“正式数据”基线，避免任何对真实 data/storage 的访问。"""

    base = tmp_path / "fake_formal"
    real_db = base / "data" / "paperproof.db"
    real_storage = base / "storage"
    monkeypatch.setattr(config, "REAL_DB_PATH", real_db)
    monkeypatch.setattr(config, "REAL_STORAGE_DIR", real_storage)
    for name in ("PAPERPROOF_ALLOW_REAL_DB", "PAPERPROOF_ALLOW_REAL_STORAGE"):
        monkeypatch.delenv(name, raising=False)
    return {"base": base, "db": real_db, "storage": real_storage}


def _write_fake_real_baseline(fake_formal) -> None:
    fake_formal["db"].parent.mkdir(parents=True, exist_ok=True)
    fake_formal["db"].write_bytes(b"fake-formal-db-baseline")


def _apply_formal_defaults(monkeypatch, fake_formal) -> None:
    monkeypatch.setattr(config, "DB_PATH", fake_formal["db"])
    monkeypatch.setattr(config, "STORAGE_DIR", fake_formal["storage"])
    for attr, dirname in SUBDIR_NAMES.items():
        monkeypatch.setattr(config, attr, fake_formal["storage"] / dirname)


def _apply_safe_storage(monkeypatch, root: Path) -> None:
    monkeypatch.setattr(config, "STORAGE_DIR", root)
    for attr, dirname in SUBDIR_NAMES.items():
        monkeypatch.setattr(config, attr, root / dirname)


# ---------------------------------------------------------------- 缺省即拒绝 / 正式数据默认阻断


def test_default_like_non_test_refuses_real_db_without_side_effects(
    tmp_path, monkeypatch, fake_formal
):
    _apply_formal_defaults(monkeypatch, fake_formal)
    monkeypatch.setattr(db, "detect_process_mode", lambda: db.PROCESS_NON_TEST)

    with pytest.raises(db.DatabaseConfigurationError, match="真实数据库"):
        db.assert_runtime_environment_allowed("默认启动")

    assert not fake_formal["db"].exists()
    assert not fake_formal["storage"].exists()


def test_non_test_independent_db_but_real_storage_refused_without_side_effects(
    tmp_path, monkeypatch, fake_formal
):
    _write_fake_real_baseline(fake_formal)
    safe_dir = tmp_path / "phase5_runtime"
    independent_db = safe_dir / "runtime.db"
    _apply_formal_defaults(monkeypatch, fake_formal)
    monkeypatch.setattr(config, "DB_PATH", independent_db)
    monkeypatch.setattr(db, "detect_process_mode", lambda: db.PROCESS_NON_TEST)

    with pytest.raises(config.StorageConfigurationError, match="正式 storage"):
        db.assert_runtime_environment_allowed("默认启动")

    assert not independent_db.exists()
    assert not fake_formal["storage"].exists()
    assert not safe_dir.exists()


def test_real_db_ack_switch_default_false_and_logged(fake_formal, monkeypatch, caplog):
    _write_fake_real_baseline(fake_formal)
    monkeypatch.setattr(db, "detect_process_mode", lambda: db.PROCESS_NON_TEST)
    assert db.real_db_acknowledged() is False
    assert db.runtime_environment_status(fake_formal["db"])["real_db_acknowledged"] is False

    with caplog.at_level("WARNING"):
        monkeypatch.setenv("PAPERPROOF_ALLOW_REAL_DB", "1")
        db.assert_path_allowed(fake_formal["db"], "人工确认")
    assert db.real_db_acknowledged() is True
    assert "PAPERPROOF_ALLOW_REAL_DB=1" in caplog.text
    assert "显式确认" in caplog.text


# ---------------------------------------------------------------- storage 全子树（含 attachments）


@pytest.mark.parametrize("attr", sorted(SUBDIR_NAMES))
def test_each_storage_subdir_pointing_to_real_storage_is_refused(
    attr, tmp_path, monkeypatch, fake_formal
):
    _write_fake_real_baseline(fake_formal)
    safe_dir = tmp_path / "phase5_runtime"
    independent_db = safe_dir / "runtime.db"
    safe_storage = safe_dir / "storage"
    _apply_safe_storage(monkeypatch, safe_storage)
    monkeypatch.setattr(config, "DB_PATH", independent_db)
    monkeypatch.setattr(db, "detect_process_mode", lambda: db.PROCESS_NON_TEST)
    monkeypatch.setattr(config, attr, fake_formal["storage"] / SUBDIR_NAMES[attr])

    with pytest.raises(config.StorageConfigurationError, match=attr):
        db.assert_runtime_environment_allowed("启动校验")

    assert not fake_formal["storage"].exists()
    assert not safe_storage.exists()
    assert not independent_db.exists()


@pytest.mark.parametrize("attr", sorted(SUBDIR_NAMES))
def test_each_storage_subdir_outside_storage_root_is_refused(
    attr, tmp_path, monkeypatch, fake_formal
):
    _write_fake_real_baseline(fake_formal)
    safe_dir = tmp_path / "phase5_runtime"
    independent_db = safe_dir / "runtime.db"
    safe_storage = safe_dir / "storage"
    _apply_safe_storage(monkeypatch, safe_storage)
    monkeypatch.setattr(config, "DB_PATH", independent_db)
    monkeypatch.setattr(db, "detect_process_mode", lambda: db.PROCESS_NON_TEST)
    monkeypatch.setattr(config, attr, tmp_path / "escaped" / SUBDIR_NAMES[attr])

    with pytest.raises(config.StorageConfigurationError, match=attr):
        db.assert_runtime_environment_allowed("启动校验")

    assert not (tmp_path / "escaped").exists()
    assert not safe_storage.exists()


def test_storage_ack_cannot_bypass_in_test_process(tmp_path, monkeypatch, fake_formal):
    _apply_safe_storage(monkeypatch, fake_formal["storage"])
    monkeypatch.setenv("PAPERPROOF_ALLOW_REAL_STORAGE", "1")

    with pytest.raises(config.StorageConfigurationError, match="环境变量不可绕过|禁止"):
        config.assert_storage_path_allowed(fake_formal["storage"] / "attachments", "测试访问")
    assert not fake_formal["storage"].exists()


def test_non_test_real_storage_requires_exact_ack_and_is_logged(
    tmp_path, monkeypatch, fake_formal, caplog
):
    _apply_safe_storage(monkeypatch, fake_formal["storage"])
    monkeypatch.setattr(db, "detect_process_mode", lambda: db.PROCESS_NON_TEST)

    with pytest.raises(config.StorageConfigurationError, match="正式 storage"):
        config.assert_storage_path_allowed(fake_formal["storage"], "人工")
    monkeypatch.setenv("PAPERPROOF_ALLOW_REAL_STORAGE", "yes")
    with pytest.raises(config.StorageConfigurationError, match="正式 storage"):
        config.assert_storage_path_allowed(fake_formal["storage"], "人工")
    monkeypatch.setenv("PAPERPROOF_ALLOW_REAL_STORAGE", "1")
    with caplog.at_level("WARNING", logger="config"):
        identity = config.assert_storage_path_allowed(fake_formal["storage"], "人工")
    assert identity == config.STORAGE_REAL
    assert "PAPERPROOF_ALLOW_REAL_STORAGE=1" in caplog.text


def test_ensure_directories_preflights_all_runtime_dirs_before_mkdir(
    tmp_path, monkeypatch, fake_formal
):
    _write_fake_real_baseline(fake_formal)
    safe_dir = tmp_path / "phase5_runtime"
    safe_storage = safe_dir / "storage"
    _apply_safe_storage(monkeypatch, safe_storage)
    monkeypatch.setattr(db, "detect_process_mode", lambda: db.PROCESS_NON_TEST)
    safe_data = safe_dir / "data"
    monkeypatch.setattr(
        config,
        "RUNTIME_DIRS",
        (
            safe_data,
            safe_data / "demo",
            fake_formal["storage"] / "backups",
        ),
    )

    with pytest.raises(config.StorageConfigurationError, match="正式 storage"):
        config.ensure_directories()

    assert not safe_data.exists()
    assert not safe_storage.exists()
    assert not fake_formal["storage"].exists()


# ---------------------------------------------------------------- 服务入口 / 备份 / CLI


def test_storage_service_entries_refuse_real_storage_before_mkdir(
    tmp_path, monkeypatch, fake_formal
):
    monkeypatch.setattr(config, "ATTACHMENTS_DIR", fake_formal["storage"] / "attachments")
    monkeypatch.setattr(config, "UPLOADS_DIR", fake_formal["storage"] / "uploads")
    monkeypatch.setattr(config, "FEEDBACK_DIR", fake_formal["storage"] / "feedback")
    monkeypatch.setattr(config, "REPORTS_DIR", fake_formal["storage"] / "reports")

    with pytest.raises(config.StorageConfigurationError):
        attachment_service._project_dir(1)
    with pytest.raises(config.StorageConfigurationError):
        paper_service._store_upload(1, "abc", ".docx", b"data")
    with pytest.raises(config.StorageConfigurationError):
        feedback_service.submit_feedback("页面体验", "这是一条足够长的反馈内容。")
    with pytest.raises(config.StorageConfigurationError):
        report_service._reports_root()
    assert not fake_formal["storage"].exists()


def test_backup_target_storage_guard_refuses_before_mkdir(
    tmp_path, monkeypatch, fake_formal
):
    _write_fake_real_baseline(fake_formal)
    source = tmp_path / "source.db"
    holder = sqlite3.connect(str(source))
    try:
        holder.execute("CREATE TABLE t(id INTEGER PRIMARY KEY)")
        holder.commit()
    finally:
        holder.close()
    target_dir = fake_formal["storage"] / "backups"

    with pytest.raises(config.StorageConfigurationError):
        db.backup_database(source, dest_dir=target_dir)
    assert not fake_formal["storage"].exists()
    assert not target_dir.exists()


def test_init_db_cli_requires_explicit_db(monkeypatch, capsys):
    called = []
    monkeypatch.setattr(config, "ensure_directories", lambda: called.append(1))
    assert init_db.main([]) == 2
    out = capsys.readouterr().out
    assert "REFUSED" in out
    assert "必须显式指定 --db" in out
    assert "不是常规操作" in out
    assert called == []


def test_init_db_cli_refuses_real_storage_before_dirs(
    tmp_path, monkeypatch, fake_formal, capsys
):
    _write_fake_real_baseline(fake_formal)
    target = tmp_path / "phase5_runtime" / "runtime.db"
    _apply_safe_storage(monkeypatch, fake_formal["storage"])
    called = []
    monkeypatch.setattr(config, "ensure_directories", lambda: called.append(1))

    assert init_db.main(["--db", str(target)]) == 2
    out = capsys.readouterr().out
    assert "REFUSED" in out
    assert called == []
    assert not target.exists()
    assert not fake_formal["storage"].exists()


def test_init_db_cli_refuses_real_db_even_with_ack_under_pytest(
    tmp_path, monkeypatch, fake_formal, capsys
):
    _write_fake_real_baseline(fake_formal)
    monkeypatch.setenv("PAPERPROOF_ALLOW_REAL_DB", "1")
    monkeypatch.setenv("PAPERPROOF_ALLOW_REAL_STORAGE", "1")
    _apply_safe_storage(monkeypatch, tmp_path / "phase5_runtime" / "storage")
    assert init_db.main(["--db", str(fake_formal["db"])]) == 2
    assert "REFUSED" in capsys.readouterr().out
    assert fake_formal["db"].read_bytes() == b"fake-formal-db-baseline"


# ---------------------------------------------------------------- App 启动顺序 / 页面可见性


def test_app_startup_blocks_before_dirs_or_probe(tmp_path, monkeypatch, fake_formal):
    _apply_formal_defaults(monkeypatch, fake_formal)
    runtime_root = tmp_path / "phase5_runtime"
    monkeypatch.setattr(
        config,
        "RUNTIME_DIRS",
        (
            runtime_root,
            runtime_root / "uploads",
            runtime_root / "attachments",
            runtime_root / "reports",
            runtime_root / "audit",
            runtime_root / "backups",
            runtime_root / "feedback",
        ),
    )
    ensure_called: list[int] = []
    probe_called: list[int] = []
    monkeypatch.setattr(config, "ensure_directories", lambda: ensure_called.append(1))
    monkeypatch.setattr(db, "probe_database", lambda *a, **k: probe_called.append(1))

    at = AppTest.from_file(APP_FILE, default_timeout=30).run()
    text = _page_text(at)

    assert not at.exception, at.exception
    assert "运行环境未通过安全检查" in text
    assert "PAPERPROOF_STORAGE_DIR" in text
    assert ensure_called == []
    assert probe_called == []
    assert not fake_formal["db"].exists()
    assert not fake_formal["storage"].exists()
    assert not runtime_root.exists()


def test_app_startup_blocks_when_one_storage_subdir_escapes_root(
    tmp_path, monkeypatch, fake_formal
):
    _write_fake_real_baseline(fake_formal)
    independent_db = tmp_path / "independent.db"
    safe_storage = tmp_path / "phase5_runtime" / "storage"
    _apply_safe_storage(monkeypatch, safe_storage)
    monkeypatch.setattr(config, "DB_PATH", independent_db)
    monkeypatch.setattr(
        config, "ATTACHMENTS_DIR", fake_formal["storage"] / "attachments"
    )
    runtime_root = tmp_path / "phase5_runtime"
    monkeypatch.setattr(
        config,
        "RUNTIME_DIRS",
        (
            runtime_root,
            safe_storage,
            safe_storage / "uploads",
            safe_storage / "attachments",
            safe_storage / "reports",
            safe_storage / "audit",
            safe_storage / "backups",
            safe_storage / "feedback",
        ),
    )
    ensure_called: list[int] = []
    monkeypatch.setattr(config, "ensure_directories", lambda: ensure_called.append(1))

    at = AppTest.from_file(APP_FILE, default_timeout=30).run()
    text = _page_text(at)

    assert not at.exception, at.exception
    assert "运行环境未通过安全检查" in text
    assert "ATTACHMENTS_DIR" in text
    assert ensure_called == []
    assert not safe_storage.exists()
    assert not fake_formal["storage"].exists()
    assert not independent_db.exists()


def test_app_real_data_ack_is_visible_on_page_and_in_log(
    tmp_path, monkeypatch, fake_formal, caplog
):
    _write_fake_real_baseline(fake_formal)
    _apply_formal_defaults(monkeypatch, fake_formal)
    runtime_root = tmp_path / "phase5_runtime"
    monkeypatch.setattr(
        config,
        "RUNTIME_DIRS",
        (
            runtime_root,
            runtime_root / "data",
            runtime_root / "data" / "demo",
            runtime_root / "data" / "cache",
            fake_formal["storage"],
            fake_formal["storage"] / "uploads",
            fake_formal["storage"] / "attachments",
            fake_formal["storage"] / "reports",
            fake_formal["storage"] / "audit",
            fake_formal["storage"] / "backups",
            fake_formal["storage"] / "feedback",
        ),
    )
    monkeypatch.setattr(db, "detect_process_mode", lambda: db.PROCESS_NON_TEST)
    monkeypatch.setenv("PAPERPROOF_ALLOW_REAL_DB", "1")
    monkeypatch.setenv("PAPERPROOF_ALLOW_REAL_STORAGE", "1")

    # 在临时“正式库”中建立可探测结构（仍是临时目录，非真实库）。
    fake_formal["db"].unlink(missing_ok=True)
    conn = db.connect(fake_formal["db"])
    try:
        db.apply_schema(conn)
        db.set_schema_version(conn)
    finally:
        conn.close()

    with caplog.at_level("WARNING"):
        at = AppTest.from_file(APP_FILE, default_timeout=30).run()
    text = _page_text(at)

    assert not at.exception, at.exception
    assert "正在操作正式数据" in text
    assert "PAPERPROOF_ALLOW_REAL_DB" in text
    assert "PAPERPROOF_ALLOW_REAL_STORAGE" in text
    assert "real_database" in text
    assert "PAPERPROOF_ALLOW_REAL_DB=1" in caplog.text


# ---------------------------------------------------------------- 动态隔离证据


def _resolved(path: Path | str) -> Path:
    return Path(path).expanduser().resolve()


def _is_within(child: Path, parent: Path) -> bool:
    try:
        return child == parent or child.is_relative_to(parent)
    except ValueError:
        return False


def test_dynamic_isolation_proof(db_path, tmp_path, capsys):
    temp_root = _resolved(tmp_path)
    storage_root = _resolved(config.STORAGE_DIR)
    db_path_resolved = _resolved(config.DB_PATH)
    storage_dirs = {
        attr: _resolved(getattr(config, attr)) for attr in SUBDIR_NAMES
    }

    real_roots = [_resolved(REAL_DATA_ROOT), _resolved(REAL_STORAGE_ROOT)]
    assert _resolved(config.REAL_DB_PATH) == _resolved(REAL_DATA_ROOT / "paperproof.db")
    assert _resolved(config.REAL_STORAGE_DIR) == _resolved(REAL_STORAGE_ROOT)

    # 1) 临时根与真实 data/storage 双向都不互为祖先或后代。
    for real_root in real_roots:
        assert not _is_within(temp_root, real_root), (temp_root, real_root)
        assert not _is_within(real_root, temp_root), (real_root, temp_root)
        assert temp_root != real_root

    # 2) 数据库与六个 storage 子目录都在临时根内，且每个子目录严格位于隔离存储根内。
    assert _is_within(db_path_resolved, temp_root)
    assert _is_within(_resolved(db_path), temp_root)
    assert _is_within(storage_root, temp_root)
    assert storage_root != temp_root
    markers = []
    for attr, directory in storage_dirs.items():
        assert _is_within(directory, temp_root), attr
        assert _is_within(directory, storage_root) and directory != storage_root, attr
        directory.mkdir(parents=True, exist_ok=True)
        marker = directory / f".isolation_marker_{attr.lower()}.txt"
        marker.write_text(f"isolated:{attr}", encoding="utf-8")
        assert _is_within(_resolved(marker), temp_root)
        assert not _is_within(_resolved(marker), REAL_STORAGE_ROOT)
        markers.append(marker)

    # 3) 实际临时库：PRAGMA database_list 与身份判定。
    conn = db.connect(db_path)
    try:
        database_list = conn.execute("PRAGMA database_list").fetchall()
        identity = db.identify_database(db_path)
    finally:
        conn.close()
    assert identity == db.DB_INDEPENDENT
    assert Path(database_list[0][2]).resolve() == _resolved(db_path)

    print(f"TEMP_ROOT={temp_root}")
    print(f"CONFIG_DB_PATH={db_path_resolved}")
    print(f"STORAGE_ROOT={storage_root}")
    for attr, directory in storage_dirs.items():
        print(f"{attr}={directory}")
    for marker in markers:
        print(f"MARKER={marker}")
    print(f"PRAGMA_DATABASE_LIST={database_list}")
    print(f"DB_IDENTITY={identity}")
    for real_root in real_roots:
        print(
            f"BIDIRECTIONAL temp_path_within_real={_is_within(temp_root, real_root)} "
            f"real_within_temp={_is_within(real_root, temp_root)} real={real_root}"
        )


def test_conftest_rejects_storage_subdir_outside_isolated_root(monkeypatch):
    conf_path = Path(__file__).resolve().parent / "conftest.py"
    spec = importlib.util.spec_from_file_location("pp_conf_phase5_probe", conf_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = Path(config.STORAGE_DIR).resolve()
    escaped = root.parent / "escaped-attachments"
    monkeypatch.setattr(config, "ATTACHMENTS_DIR", escaped)

    with pytest.raises(RuntimeError, match="ATTACHMENTS_DIR"):
        module._assert_isolated_paths(root)


# ---------------------------------------------------------------- PowerShell 入口行为


def _powershell_exe() -> str | None:
    return shutil.which("powershell") or shutil.which("pwsh")


def _clean_env() -> dict[str, str]:
    return {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith("PAPERPROOF_")
    }


def _run_ps_script(script: Path, env: dict[str, str]) -> subprocess.CompletedProcess:
    exe = _powershell_exe()
    if not exe:
        pytest.skip("未找到 PowerShell 可执行文件")
    preferred = locale.getpreferredencoding(False) or "mbcs"
    return subprocess.run(
        [exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding=preferred,
        errors="replace",
        timeout=60,
    )


def test_init_db_ps1_refuses_missing_dbpath():
    script = PROJECT_ROOT / "scripts" / "init_db.ps1"
    result = _run_ps_script(script, _clean_env())
    output = result.stdout + result.stderr
    assert result.returncode == 2
    assert "必须显式指定 -DbPath" in output
    assert "不是常规操作" in output


def test_run_app_ps1_refuses_inherited_env_without_confirmation(tmp_path):
    inherited_db = tmp_path / "inherited-runtime.db"
    env = _clean_env()
    env["PAPERPROOF_DB_PATH"] = str(inherited_db)
    script = PROJECT_ROOT / "scripts" / "run_app.ps1"
    result = _run_ps_script(script, env)
    output = result.stdout + result.stderr
    assert result.returncode == 2
    assert "PAPERPROOF_DB_PATH" in output
    assert "-AcceptEnvironment" in output
    assert not inherited_db.exists()
