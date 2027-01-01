"""自带只读演示模式测试：无显式运行配置时开箱可用，且不写坏演示资产。

安全边界：
- 仅以只读方式读取仓库内 ``demo/`` 演示资产，不连接正式库、不读写正式 storage；
- 子进程清除 ``PAPERPROOF_*`` 环境变量，模拟云端/干净环境启动。
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEMO_ROOT = PROJECT_ROOT / "demo"
DEMO_DB = DEMO_ROOT / "paperproof_demo.db"
DEMO_STORAGE = DEMO_ROOT / "storage"


def _clean_env(**overrides: str) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith("PAPERPROOF_")
    }
    env["PYTHONPATH"] = str(PROJECT_ROOT)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update(overrides)
    return env


def _run_python(code: str, cwd: Path, **env_overrides: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(cwd),
        env=_clean_env(**env_overrides),
        capture_output=True,
        text=True,
        timeout=120,
    )


def _demo_tree_snapshot() -> tuple[str, list[str]]:
    digest = hashlib.sha256(DEMO_DB.read_bytes()).hexdigest()
    files = sorted(
        str(path.relative_to(DEMO_ROOT))
        for path in DEMO_ROOT.rglob("*")
        if path.is_file()
    )
    return digest, files


def test_bundled_demo_assets_are_present():
    assert DEMO_DB.is_file()
    assert (DEMO_STORAGE / "reports" / "1").is_dir()
    assert any((DEMO_STORAGE / "reports" / "1").glob("*.html"))


def test_clean_env_enters_read_only_demo_and_blocks_writes(tmp_path):
    before_digest, before_files = _demo_tree_snapshot()
    code = r"""
import json
import config
from database import db
from services import project_service, report_service

entered = config.should_enter_bundled_demo()
if entered:
    config.enter_bundled_demo_mode()
status = db.assert_runtime_environment_allowed("验证启动")
probe = db.probe_database()
projects = project_service.list_projects()
audit = report_service.audit_snapshots(1)
snapshot = report_service.read_snapshot(1)
write_error = None
try:
    db.write_transaction(lambda conn: conn.execute("INSERT INTO projects(title) VALUES ('x')"))
except Exception as exc:
    write_error = type(exc).__name__
print(json.dumps({
    "entered": entered,
    "public_demo": config.public_demo_enabled(),
    "db_identity": status["db_identity"],
    "probe_ready": probe["ready"],
    "project_count": len(projects),
    "snapshot_status": audit["snapshots"][0]["status"] if audit["snapshots"] else None,
    "snapshot_bytes": len(snapshot["content"] or b""),
    "write_error": write_error,
}, ensure_ascii=False))
"""
    result = _run_python(code, tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload == {
        "entered": True,
        "public_demo": True,
        "db_identity": "bundled_demo",
        "probe_ready": True,
        "project_count": 2,
        "snapshot_status": "ok",
        "snapshot_bytes": 31896,
        "write_error": "PublicDemoReadOnlyError",
    }
    after_digest, after_files = _demo_tree_snapshot()
    assert after_digest == before_digest
    assert after_files == before_files


def test_explicit_runtime_env_keeps_original_behavior(tmp_path):
    explicit_db = tmp_path / "independent.db"
    code = r"""
import config
print(config.should_enter_bundled_demo())
print(config.public_demo_enabled())
"""
    result = _run_python(code, tmp_path, PAPERPROOF_DB_PATH=str(explicit_db))
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stdout.strip().splitlines()
    assert lines[-2:] == ["False", "False"]
