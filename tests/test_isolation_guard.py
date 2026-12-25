"""conftest 隔离守卫回归测试（B1 候选；本轮**未运行**）。

覆盖：
A. ``--basetemp`` 危险取值拒绝：卷根 / UNC 共享根 / 项目内 / 项目父目录；
   一个"失败时最多删掉临时目录"的端到端用例。
B. teardown 双异常：原始异常保留、隔离违规进入会话级可观察信号。
C. 会话结束：有违规**不**恢复生产配置；无违规按预期恢复；已有非零退出码不被改写。
D. 同进程连续 ``pytest.main()``：静态判断为"明确不支持"，本文件**不**用可执行断言
   伪装通过（见模块末注释）。

安全边界：
- 本文件只读取仓库源码与 ``tests/conftest.py`` 文本；
- 所有写入目标都在 pytest ``tmp_path`` 之下；
- 子进程清除 ``PYTEST_ADDOPTS`` / ``PYTEST_PLUGINS`` / ``PAPERPROOF_DB_PATH`` /
  ``PYTEST_DEBUG_TEMPROOT``，并以临时项目为 cwd；
- **不读取、不写入真实 ``data/`` 与 ``storage/``**（不列目录、不读元数据）。

证据等级：本文件全部结论为"静态设计"，未执行，不得当作已验证通过。
"""

from __future__ import annotations

import ast
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

REAL_PROJECT_ROOT = Path(__file__).resolve().parents[1]
REAL_CONFTEST = Path(__file__).resolve().parent / "conftest.py"

_SCRUBBED_ENV = (
    "PYTEST_ADDOPTS",
    "PYTEST_PLUGINS",
    "PAPERPROOF_DB_PATH",
    "PYTEST_DEBUG_TEMPROOT",
)

CHILD_CONFIG_STUB = '''"""子进程临时项目的 config 桩（只提供 conftest 需要的路径属性）。"""

from pathlib import Path

BASE = Path(__file__).resolve().parent
DATA_DIR = BASE / "data"
STORAGE_DIR = BASE / "storage"
DEMO_DIR = DATA_DIR / "demo"
CACHE_DIR = DATA_DIR / "cache"
UPLOADS_DIR = STORAGE_DIR / "uploads"
ATTACHMENTS_DIR = STORAGE_DIR / "attachments"
REPORTS_DIR = STORAGE_DIR / "reports"
AUDIT_DIR = STORAGE_DIR / "audit"
BACKUPS_DIR = STORAGE_DIR / "backups"
FEEDBACK_DIR = STORAGE_DIR / "feedback"
DB_PATH = DATA_DIR / "paperproof.db"
REAL_DB_PATH = DB_PATH
RUNTIME_DIRS = (
    DATA_DIR,
    DEMO_DIR,
    CACHE_DIR,
    STORAGE_DIR,
    UPLOADS_DIR,
    ATTACHMENTS_DIR,
    REPORTS_DIR,
    AUDIT_DIR,
    BACKUPS_DIR,
    FEEDBACK_DIR,
)


def ensure_directories():
    return ()
'''

CHILD_DB_STUB = '''"""子进程临时项目的 database.db 桩：不应被调用。"""


def connect(*args, **kwargs):
    raise RuntimeError("child stub: database access is not expected")
'''

CHILD_TEST_SMOKE = '''def test_smoke():
    assert True
'''

CHILD_TEST_DOUBLE = '''import config
import pytest


@pytest.fixture(scope="session", autouse=True)
def leak():
    yield
    config.REPORTS_DIR = config.BASE / "unsafe-session"


@pytest.fixture()
def boom():
    yield
    raise RuntimeError("ORIGINAL_BOOM")


def test_teardown_double_fault(boom):
    assert True
'''

CHILD_TEST_SESSION_LEAK = '''import config
import pytest


@pytest.fixture(scope="session", autouse=True)
def leak():
    yield
    config.REPORTS_DIR = config.BASE / "unsafe-session"


def test_smoke():
    assert True
'''

CHILD_TEST_FAIL = '''def test_always_fails():
    assert False, "INTENTIONAL_FAILURE"
'''

CHILD_PLUGIN_UNSAFE_TEARDOWN = '''import config
import pytest


@pytest.hookimpl(trylast=True)
def pytest_runtest_teardown(item, nextitem):
    # 在夹具 teardown（含 monkeypatch 还原）之后、conftest wrapper 后置校验之前写入不安全值
    config.REPORTS_DIR = config.BASE / "unsafe-reports"
'''

CHILD_PLUGIN_OBSERVER = '''import config
import pytest


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session, exitstatus):
    print(f"FINAL_REPORTS_DIR={config.REPORTS_DIR}")
'''


def _build_child_project(root: Path, test_files: dict[str, str], plugins: dict[str, str] | None = None) -> Path:
    """在 ``root`` 下构造临时项目：复制真实 conftest + 最小 config/database 桩。

    复制后的 conftest 里 ``PROJECT_ROOT = Path(__file__).resolve().parents[1]``，
    因此放在 ``<project>/tests/conftest.py`` 时 PROJECT_ROOT 等于临时项目根。
    """

    project = root / "childproj"
    (project / "tests").mkdir(parents=True)
    (project / "database").mkdir(parents=True)

    (project / "config.py").write_text(CHILD_CONFIG_STUB, encoding="utf-8")
    (project / "database" / "__init__.py").write_text("", encoding="utf-8")
    (project / "database" / "db.py").write_text(CHILD_DB_STUB, encoding="utf-8")
    (project / "tests" / "conftest.py").write_text(
        REAL_CONFTEST.read_text(encoding="utf-8"), encoding="utf-8"
    )
    for name, content in test_files.items():
        (project / "tests" / name).write_text(content, encoding="utf-8")
    for name, content in (plugins or {}).items():
        (project / f"{name}.py").write_text(content, encoding="utf-8")
    return project


def _run_child_pytest(project: Path, args: list[str], with_plugins: bool = False) -> subprocess.CompletedProcess:
    """在临时项目内运行 pytest（不继承任何指向真实库/真实临时根的设置）。"""

    env = {
        key: value
        for key, value in os.environ.items()
        if key.upper() not in {name.upper() for name in _SCRUBBED_ENV}
    }
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = str(project) if with_plugins else ""
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args]
    return subprocess.run(
        command,
        cwd=str(project),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


def _combined(result: subprocess.CompletedProcess) -> str:
    return f"{result.stdout}\n{result.stderr}"


@pytest.fixture()
def conftest_module():
    """按文件路径加载真实 conftest 模块（仅执行模块体，不注册任何 pytest 夹具）。"""

    spec = importlib.util.spec_from_file_location("pp_conftest_probe", REAL_CONFTEST)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ----------------------------------------------------------------- A. basetemp


def test_volume_root_and_unc_root_are_rejected(conftest_module):
    """A1/A2：卷根与 UNC 共享根必须被拒绝，且判定不依赖真实目录内容。"""

    assert conftest_module._is_volume_root(Path("D:/")) is True
    assert conftest_module._is_volume_root(Path("C:/")) is True
    assert conftest_module._is_volume_root(Path("//server/share/")) is True
    assert conftest_module._is_volume_root(Path("D:/paper")) is False
    with pytest.raises(RuntimeError):
        conftest_module._check_dangerous_root("--basetemp", Path("D:/"))
    with pytest.raises(RuntimeError):
        conftest_module._check_dangerous_root("--basetemp", Path("//server/share/"))


def test_project_inside_and_project_parent_are_rejected(conftest_module, tmp_path, monkeypatch):
    """A3/A4：项目内路径与项目父目录必须被拒绝；无关路径放行。

    ``PROJECT_ROOT`` 被替换成 tmp 下的假项目，因此不会解析真实项目路径。
    """

    fake_project = tmp_path / "proj"
    fake_project.mkdir()
    monkeypatch.setattr(conftest_module, "PROJECT_ROOT", fake_project)

    with pytest.raises(RuntimeError):
        conftest_module._check_dangerous_root("--basetemp", fake_project / "data")
    with pytest.raises(RuntimeError):
        conftest_module._check_dangerous_root("--basetemp", tmp_path)
    conftest_module._check_dangerous_root("--basetemp", tmp_path / "elsewhere")


def test_basetemp_inside_project_is_rejected_without_creating_it(tmp_path):
    """A5 端到端：``--basetemp`` 指向临时项目内的目录 → 拒绝且目录不被创建。

    只使用"失败时最多删掉临时目录"的取值，**绝不**向真实卷根或 UNC 传 basetemp。
    """

    project = _build_child_project(tmp_path / "e2e", {"test_smoke.py": CHILD_TEST_SMOKE})
    basetemp = project / "data" / "bt"
    result = _run_child_pytest(project, ["tests", "--basetemp", str(basetemp)])
    output = _combined(result)
    assert result.returncode != 0
    assert "不得位于项目目录内" in output
    assert not basetemp.exists()


# ------------------------------------------------------------- B. 双异常路径


def test_teardown_double_fault_keeps_original_exception(tmp_path):
    """B：teardown 原始异常 + 隔离校验失败 → 原始异常保留，违规进入会话级明细。

    不安全写入来自**会话级夹具的 teardown**（与 C1 同一机制），不依赖外部插件
    钩子被调用的顺序；原始异常来自函数级夹具，两者在同一测试的 teardown 阶段并发。
    """

    project = _build_child_project(tmp_path / "double", {"test_double.py": CHILD_TEST_DOUBLE})
    result = _run_child_pytest(project, ["tests"])
    output = _combined(result)

    assert result.returncode != 0
    # 原始异常没有被校验异常替换
    assert "RuntimeError: ORIGINAL_BOOM" in output
    assert "ORIGINAL_BOOM" in output
    # 违规没有丢失：会话级明细里能看到
    assert "测试隔离违规（session-level failure）" in output
    assert "REPORTS_DIR" in output


# ------------------------------------------------------------- C. 会话结束


def test_session_violation_keeps_isolated_config(tmp_path):
    """C1：session teardown 造成违规时，**不**恢复生产配置。"""

    project = _build_child_project(
        tmp_path / "leak",
        {"test_leak.py": CHILD_TEST_SESSION_LEAK},
        {"child_observer": CHILD_PLUGIN_OBSERVER},
    )
    result = _run_child_pytest(
        project, ["tests", "-p", "child_observer"], with_plugins=True
    )
    output = _combined(result)
    unsafe = str(project / "unsafe-session")

    assert f"FINAL_REPORTS_DIR={unsafe}" in output
    assert "测试隔离违规（session-level failure）" in output


def test_session_violation_affects_exit_code(tmp_path):
    """C1b：会话末期违规必须产生非零退出码（恢复点移到 sessionfinish 后成立）。"""

    project = _build_child_project(
        tmp_path / "leak_exit",
        {"test_leak.py": CHILD_TEST_SESSION_LEAK},
        {"child_observer": CHILD_PLUGIN_OBSERVER},
    )
    result = _run_child_pytest(
        project, ["tests", "-p", "child_observer"], with_plugins=True
    )
    assert result.returncode != 0


def test_clean_session_restores_original_config(tmp_path):
    """C2：无违规时，会话结束按预期恢复原始（桩）配置。"""

    project = _build_child_project(
        tmp_path / "clean",
        {"test_smoke.py": CHILD_TEST_SMOKE},
        {"child_observer": CHILD_PLUGIN_OBSERVER},
    )
    result = _run_child_pytest(
        project, ["tests", "-p", "child_observer"], with_plugins=True
    )
    output = _combined(result)
    expected = str(project / "storage" / "reports")

    assert result.returncode == 0
    assert f"FINAL_REPORTS_DIR={expected}" in output


def test_existing_nonzero_exit_code_is_not_rewritten(tmp_path):
    """C3：已有非零退出码（测试失败）不被会话级违规改写。"""

    project = _build_child_project(
        tmp_path / "failing",
        {"test_fail.py": CHILD_TEST_FAIL},
        {"child_unsafe": CHILD_PLUGIN_UNSAFE_TEARDOWN},
    )
    result = _run_child_pytest(
        project, ["tests", "-p", "child_unsafe"], with_plugins=True
    )
    output = _combined(result)

    assert result.returncode == 1
    assert "INTENTIONAL_FAILURE" in output
    assert "测试隔离违规（session-level failure）" in output


# ------------------------------------------------------- 收集阶段导入副作用


def test_module_does_not_import_app_or_init_db():
    """约束 1/2 的静态自检：本文件不导入 ``app``，也不触发初始化入口。

    用 AST 判断真实导入语句，而不是在源码里搜子串：``forbidden`` 元组本身
    会把待查字符串写进源码，纯文本断言会自指误报（旧实现即因此失败）。
    """

    source = Path(__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    roots = {name.split(".")[0] for name in imported}
    assert "app" not in roots
    assert "scripts" not in roots
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            assert not (node.value.id == "init_db" and node.attr == "main")


# --------------------------------------------------------- D. 同进程连续运行
#
# 静态判断：**明确不支持**，因此不写"已验证支持"的断言。
# 原因（依据当前 conftest 实现）：
# 1. ``_session_runtime_isolation`` 在第二次运行开始时把当时的配置值当作"原始值"；
#    若第一次运行以违规结束（不恢复），第二次捕获到的"原始值"已是第一次的临时路径，
#    第二次结束时会恢复到一个可能已被删除的临时目录。
# 2. ``config.stash`` 的键按 Config 实例隔离，跨运行不会串号；但模块级 ``sys.path``
#    插入会累积（幂等、无实际危害）。
# 3. 结论：无违规路径可重复调用；违规路径会留下"指向已删除临时目录"的终态。
# 禁止条件：任何需要连续 ``pytest.main()`` 的场景，必须在两次调用之间显式重置
#    ``config`` 的路径属性，或在独立进程内运行；后者是本文件采用的方案。
