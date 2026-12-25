"""pytest 公共夹具：所有测试默认使用临时库与临时运行目录，不触碰真实 data/ 与 storage/。

隔离机制（fail-closed，共六层）：
1. ``_assert_basetemp_safe``（session 夹具内、``tmp_path_factory.mktemp`` 之前）：
   ``--basetemp`` 落在项目目录内（或包含项目目录）立即 ``RuntimeError``。
   **必须先于 pytest 的 ``getbasetemp()``**：该函数会先 ``rm_rf(basetemp)`` 再创建
   目录（pytest 9.2.0 ``_pytest/tmpdir.py``），且为惰性调用（首次请求 ``tmp_path``
   时才发生）。
2. ``_session_runtime_isolation``（session autouse）：建立**会话级**临时根，把 6 个
   运行路径、5 个派生路径与 ``RUNTIME_DIRS`` 全部指向该根；会话夹具 finalizer 再校验
   一次，**但不在此恢复原始配置**（该 finalizer 在最后一个测试项的 teardown 阶段执行，
   提前恢复会让该测试的后置校验看到生产路径而误报）。
3. ``_isolate_runtime_paths``（function autouse）：每个测试前把同样配置改指
   ``tmp_path/runtime``，测试之间互不影响。
4. 两处安装流程都是「先校验、后建目录」：临时根与全部配置值必须通过
   ``_assert_isolated_paths`` 之后才允许 ``mkdir``。
5. ``pytest_runtest_teardown``（wrapper）：在该测试全部夹具 teardown 与 monkeypatch
   还原**之后**再次校验；任何一项指向真实 data/storage 即让该测试失败。
6. 另一重拦截在 ``database/db.py``：即使显式传入真实库路径，测试进程也会拒绝连接。
   配置恢复统一放在 ``pytest_sessionfinish``（所有 teardown 钩子之后）：那里先做终态
   校验、再恢复原值，并把「有违规但退出码仍为 0」改成失败。

校验口径：``Path.resolve()``（统一相对路径、``..``、符号链接/junction 真实目标）+
``Path.is_relative_to()`` 判定包含关系，可正确处理 Windows 卷根、不同盘符、
大小写与同前缀兄弟目录；卷根不得作为 ``--basetemp``。任一配置缺失、类型非法、
无法解析、越出临时根、落在真实 ``data/``/``storage/``、或 ``RUNTIME_DIRS`` 遗漏
目录，一律抛 ``RuntimeError``；不以 warning 代替拒绝，也不回落到真实路径。

注意：本文件只在 pytest 进程中生效，不改变应用运行时路径策略；``data/demo`` 等只读
资源在测试期被重定向到空的临时目录（静态扫描未发现依赖该目录的用例，若将来需要只读
访问必须显式申请，不得为此开放真实目录写入）。
"""

from __future__ import annotations

import io
import os
import sys
import tempfile
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config  # noqa: E402
from database import db  # noqa: E402

#: 必须隔离的运行目录配置项（缺一不可）
ISOLATED_RUNTIME_DIRS: tuple[str, ...] = (
    "UPLOADS_DIR",
    "ATTACHMENTS_DIR",
    "REPORTS_DIR",
    "FEEDBACK_DIR",
    "BACKUPS_DIR",
)

#: 派生目录配置项（同样必须隔离）
DERIVED_DIR_ATTRS: tuple[str, ...] = (
    "DATA_DIR",
    "STORAGE_DIR",
    "DEMO_DIR",
    "CACHE_DIR",
    "AUDIT_DIR",
)

#: storage 全子树：每个子目录都必须落在隔离存储根（config.STORAGE_DIR）之内。
STORAGE_SUBDIR_ATTRS: tuple[str, ...] = (
    "UPLOADS_DIR",
    "ATTACHMENTS_DIR",
    "REPORTS_DIR",
    "AUDIT_DIR",
    "BACKUPS_DIR",
    "FEEDBACK_DIR",
)

#: 指向文件的配置项（校验包含关系，但不参与目录别名比较）
ISOLATED_FILE_ATTRS: tuple[str, ...] = ("DB_PATH",)

#: 测试期间绝不允许指向的真实数据根
REAL_DATA_ROOTS: tuple[Path, ...] = (PROJECT_ROOT / "storage", PROJECT_ROOT / "data")

#: 会话级临时根（供 teardown 钩子读取）
_SESSION_ROOT_KEY = pytest.StashKey[Path]()

#: 会话开始前的原始配置值（仅用于会话结束时恢复，不参与测试期隔离）
_ORIGINAL_KEY = pytest.StashKey[dict[str, object]]()

#: 会话级隔离违规记录：双异常路径无法用“再抛一个异常”表达（会覆盖原始异常），
#: 因此记录到这里，由 pytest_sessionfinish 置为非零退出码、terminal summary 打印明细。
_VIOLATIONS_KEY = pytest.StashKey[list[str]]()


def _record_violation(config_obj, message: str) -> None:
    """追加一条会话级隔离违规（不抛异常，避免覆盖正在传播的原始异常）。"""

    violations = config_obj.stash.get(_VIOLATIONS_KEY, None)
    if violations is None:
        violations = []
        config_obj.stash[_VIOLATIONS_KEY] = violations
    violations.append(message)


def _normalized(path: Path | str) -> str:
    return os.path.normcase(str(Path(path).expanduser().resolve()))


def _is_within(child: Path | str, parent: Path | str) -> bool:
    """严格「child 是否位于 parent 之内」（含相等），基于 ``Path.is_relative_to``。

    - 先 ``resolve()``：统一相对路径（以当前工作目录为基准）、``..``、符号链接/
      junction 的真实目标；解析失败抛 ``RuntimeError``（fail-closed，不返回“安全”）。
    - ``is_relative_to`` 正确处理 Windows 卷根（``D:\\``）、不同盘符（返回 False）、
      大小写（Windows 下不区分）以及 ``D:\\PaperProof2`` 这类同前缀兄弟目录。
    - **不再使用字符串前缀比较**：父路径为卷根时前缀会拼出 ``D:\\\\`` 导致判断失效。
    """

    child_resolved = _resolve_path("<child>", child)
    parent_resolved = _resolve_path("<parent>", parent)
    try:
        return child_resolved.is_relative_to(parent_resolved)
    except ValueError:  # 不同盘符等无法比较的情形
        return False


def _is_volume_root(resolved: Path) -> bool:
    """是否为卷根（``D:\\``、``\\\\server\\share\\``）：作为 ``--basetemp`` 必须拒绝。"""

    anchor = resolved.anchor
    if not anchor:
        return False
    return resolved == Path(anchor) or resolved.parent == resolved


def _strip_win32_prefix(text: str) -> str:
    """去掉 Win32 扩展长度前缀与结尾点/空格。

    ``\\\\?\\`` / ``\\\\?\\UNC\\`` 前缀与结尾的点、空格在 Win32 下会被忽略，
    若不归一，``D:\\PaperProof.`` 或 ``\\\\?\\D:\\PaperProof`` 可绕过包含关系判断。
    """

    if text.startswith("\\\\?\\UNC\\"):
        text = "\\\\" + text[len("\\\\?\\UNC\\") :]
    elif text.startswith("\\\\?\\"):
        text = text[len("\\\\?\\") :]
    return text.rstrip(" .")


def _resolve_path(label: str, value) -> Path:
    """解析配置值；类型非法或无法解析一律 fail-closed。"""

    if not isinstance(value, (str, Path)):
        raise RuntimeError(
            f"测试隔离失败（fail-closed）：config.{label} 不是路径配置：{type(value)!r}"
        )
    try:
        resolved = Path(value).expanduser().resolve()
    except (OSError, TypeError, ValueError) as exc:
        raise RuntimeError(
            f"测试隔离失败（fail-closed）：config.{label} 无法解析：{value!r}（{exc}）"
        ) from exc
    return Path(_strip_win32_prefix(str(resolved)))


def _assert_not_real(resolved: Path, label: str) -> None:
    for real_root in REAL_DATA_ROOTS:
        if _is_within(resolved, real_root):
            raise RuntimeError(
                f"测试隔离失败（fail-closed）：{label} 指向真实数据目录 "
                f"{real_root.name}/：{resolved}"
            )


def _assert_root_safe(root: Path) -> Path:
    """校验临时根本身：可解析、不在项目目录内、与真实数据根双向不互为祖先/后代。"""

    resolved_root = _resolve_path("<临时根>", root)
    _assert_not_real(resolved_root, "<临时根>")
    for real_root in REAL_DATA_ROOTS:
        # 双向包含判定：临时根不得在真实 data/storage 内，也不得包含它们。
        if _is_within(resolved_root, real_root) or _is_within(real_root, resolved_root):
            raise RuntimeError(
                f"测试隔离失败（fail-closed）：临时根与真实数据目录互为祖先/后代："
                f"root={resolved_root} real={real_root}"
            )
    if _is_within(resolved_root, PROJECT_ROOT):
        raise RuntimeError(
            f"测试隔离失败（fail-closed）：临时根位于项目目录内：{resolved_root}"
        )
    return resolved_root


def _iter_config_paths():
    for name in (*ISOLATED_FILE_ATTRS, *ISOLATED_RUNTIME_DIRS, *DERIVED_DIR_ATTRS):
        if not hasattr(config, name):
            raise RuntimeError(f"测试隔离失败（fail-closed）：config.{name} 缺失")
        yield name, getattr(config, name)


def _assert_isolated_paths(root: Path) -> None:
    """逐项校验 6 个关键路径 + 5 个派生路径 + ``RUNTIME_DIRS`` 展开项。

    - 每个值必须是路径类型且可解析；
    - 必须位于临时根之下，且不在真实 ``data/``、``storage/`` 内；
    - 目录之间不允许别名/重复；
    - ``RUNTIME_DIRS`` 逐项按路径处理（非路径值直接失败），且必须覆盖全部派生目录。
    """

    resolved_root = _assert_root_safe(root)
    seen: dict[str, str] = {}
    expected: set[str] = set()

    for name, value in _iter_config_paths():
        resolved = _resolve_path(name, value)
        if not _is_within(resolved, resolved_root):
            raise RuntimeError(
                f"测试隔离失败（fail-closed）：config.{name} 未指向临时目录：{resolved}"
            )
        _assert_not_real(resolved, f"config.{name}")
        if name in ISOLATED_FILE_ATTRS:
            continue
        key = _normalized(resolved)
        if key in seen:
            raise RuntimeError(
                f"测试隔离失败（fail-closed）：config.{name} 与 config.{seen[key]} "
                f"指向同一目录：{resolved}"
            )
        seen[key] = name
        expected.add(key)

    runtime_dirs = getattr(config, "RUNTIME_DIRS", None)
    if not isinstance(runtime_dirs, (tuple, list)) or not runtime_dirs:
        raise RuntimeError(
            "测试隔离失败（fail-closed）：config.RUNTIME_DIRS 缺失或类型非法"
        )

    listed: set[str] = set()
    for index, entry in enumerate(runtime_dirs):
        label = f"RUNTIME_DIRS[{index}]"
        resolved = _resolve_path(label, entry)
        if not _is_within(resolved, resolved_root):
            raise RuntimeError(
                f"测试隔离失败（fail-closed）：config.{label} 未指向临时目录：{resolved}"
            )
        _assert_not_real(resolved, f"config.{label}")
        listed.add(_normalized(resolved))

    missing = sorted(expected - listed)
    if missing:
        raise RuntimeError(
            f"测试隔离失败（fail-closed）：config.RUNTIME_DIRS 遗漏目录：{missing}"
        )

    # storage 全子树：root + 六个子目录都必须实际落在隔离存储根之内（严格子路径）。
    storage_root = _resolve_path("config.STORAGE_DIR", getattr(config, "STORAGE_DIR", None))
    for attr in STORAGE_SUBDIR_ATTRS:
        if not hasattr(config, attr):
            raise RuntimeError(
                f"测试隔离失败（fail-closed）：config.{attr} 缺失（storage 子目录未隔离）"
            )
        resolved = _resolve_path(f"config.{attr}", getattr(config, attr))
        if resolved == storage_root or not _is_within(resolved, storage_root):
            raise RuntimeError(
                f"测试隔离失败（fail-closed）：config.{attr} 未落在隔离存储根 "
                f"config.STORAGE_DIR={storage_root} 之内：{resolved}"
            )


def assert_isolated_runtime_paths(root: Path) -> None:
    """兼容入口：等价于 ``_assert_isolated_paths(root)``（供测试自证复用）。"""

    _assert_isolated_paths(root)


def _check_dangerous_root(
    label: str, resolved: Path, *, allow_containing_project: bool = False
) -> None:
    """共享判定：卷根、位于项目内、包含项目目录 → 一律拒绝（fail-closed）。

    ``allow_containing_project=True`` 仅用于**系统临时根**：pytest 不带
    ``--basetemp`` 时只在临时根下 ``mkdtemp("pytest-of-*")``，不会删除临时根本身；
    子进程临时项目（``tests/test_isolation_guard.py`` 构造）必然落在系统临时根内，
    若仍按「包含项目目录即拒绝」判定，正常场景会被误判为危险并中止整个会话。
    ``--basetemp`` 取值仍按双向包含关系拒绝（``rm_rf`` 会删除该目录本身）。
    """

    if _is_volume_root(resolved):
        raise RuntimeError(
            f"测试隔离失败（fail-closed）：{label} 不得为卷根：{resolved}"
        )
    if _is_within(resolved, PROJECT_ROOT) or (
        not allow_containing_project and _is_within(PROJECT_ROOT, resolved)
    ):
        raise RuntimeError(
            f"测试隔离失败（fail-closed）：{label} 不得位于项目目录内或包含项目目录"
            f"（pytest 会先删除该目录）：{resolved}"
        )


def _assert_basetemp_safe(tmp_path_factory) -> None:
    """在 pytest 真正创建临时根之前，拒绝会误删项目目录的 ``--basetemp``。

    时序依据（pytest 9.2.0）：``TempPathFactory.getbasetemp()`` 对显式 ``--basetemp``
    先 ``rm_rf`` 再 ``mkdir``，且为惰性调用；本函数在 session autouse 夹具里、任何
    ``mktemp`` 之前执行，因此早于该副作用。若将来 pytest 移除 ``_given_basetemp``
    属性，则按 ``sys.argv`` 兜底：无法确认时拒绝继续（fail-closed）。
    这是第二道防线；第一道见 ``pytest_configure``。
    """

    given = getattr(tmp_path_factory, "_given_basetemp", None)
    if given is None:
        if any(
            item == "--basetemp" or item.startswith("--basetemp=") for item in sys.argv
        ):
            raise RuntimeError(
                "测试隔离失败（fail-closed）：已指定 --basetemp，但无法读取其取值，"
                "不能证明该目录不在项目内，拒绝继续"
            )
        return
    _check_dangerous_root("--basetemp", _resolve_path("--basetemp", given))


def _assert_temp_root_safe() -> None:
    """校验 pytest 的临时根来源：``PYTEST_DEBUG_TEMPROOT`` 或系统临时目录。

    两者若落在项目内（或为卷根），pytest 会在项目目录下创建/清理 ``pytest-of-*``，
    与 ``--basetemp`` 同属危险写入/删除入口，因此同样 fail-closed。
    """

    debug_root = os.environ.get("PYTEST_DEBUG_TEMPROOT", "").strip()
    if debug_root:
        _check_dangerous_root(
            "PYTEST_DEBUG_TEMPROOT",
            _resolve_path("PYTEST_DEBUG_TEMPROOT", debug_root),
            allow_containing_project=True,
        )
        return
    try:
        system_temp = Path(tempfile.gettempdir())
    except (OSError, TypeError, ValueError) as exc:
        raise RuntimeError(
            f"测试隔离失败（fail-closed）：无法确定系统临时目录：{exc}"
        ) from exc
    _check_dangerous_root(
        "tempfile.gettempdir()",
        _resolve_path("tempfile.gettempdir()", system_temp),
        allow_containing_project=True,
    )


def pytest_configure(config):  # noqa: A001 - pytest hook 名称固定
    """作为**初始 conftest** 加载时，在 pytest 创建/清理临时根之前拦截。

    触发条件（pytest 9.2.0 源码）：``Config._preparse`` 中的 ``_set_initial_conftests``
    先加载参数路径上的 conftest，随后 ``_do_configure`` 才调用 ``pytest_configure``。
    因此 ``pytest tests``（或参数包含 ``tests/``）会触发本 hook；只运行 ``pytest``
    （参数为 rootdir）时，``tests/conftest.py`` 在收集阶段才加载，**本 hook 不触发**，
    此时由 session 夹具中的 ``_assert_basetemp_safe`` / ``_assert_temp_root_safe``
    兜底。两道检查的判定逻辑完全相同（``_check_dangerous_root``）。
    """

    basetemp = getattr(config.option, "basetemp", None)
    if basetemp:
        try:
            _check_dangerous_root("--basetemp", _resolve_path("--basetemp", basetemp))
        except RuntimeError as exc:
            raise pytest.UsageError(str(exc)) from exc
    try:
        _assert_temp_root_safe()
    except RuntimeError as exc:
        raise pytest.UsageError(str(exc)) from exc


def _connect(path: Path):
    return db.connect(path)


def _build_paths(root: Path) -> tuple[dict[str, Path], dict[str, Path], tuple[Path, ...]]:
    """返回关键路径、派生路径与 ``RUNTIME_DIRS``（纯值，不创建任何目录）。"""

    assignments = {
        "DB_PATH": root / "unused-default.db",
        "UPLOADS_DIR": root / "uploads",
        "ATTACHMENTS_DIR": root / "attachments",
        "REPORTS_DIR": root / "reports",
        "FEEDBACK_DIR": root / "feedback",
        "BACKUPS_DIR": root / "backups",
    }

    data_root = root / "data"
    derived = {
        "DATA_DIR": data_root,
        "STORAGE_DIR": root,
        "DEMO_DIR": data_root / "demo",
        "CACHE_DIR": data_root / "cache",
        "AUDIT_DIR": root / "audit",
    }

    runtime_dirs = (
        derived["DATA_DIR"],
        derived["DEMO_DIR"],
        derived["CACHE_DIR"],
        derived["STORAGE_DIR"],
        assignments["UPLOADS_DIR"],
        assignments["ATTACHMENTS_DIR"],
        assignments["REPORTS_DIR"],
        derived["AUDIT_DIR"],
        assignments["BACKUPS_DIR"],
        assignments["FEEDBACK_DIR"],
    )
    return assignments, derived, runtime_dirs


def _install_isolated_paths(root: Path, monkeypatch=None) -> None:
    """先改配置 → 再整体校验 → **最后**才创建目录（禁止先 mkdir 再校验）。"""

    assignments, derived, runtime_dirs = _build_paths(root)
    for name, value in {**assignments, **derived}.items():
        if monkeypatch is not None:
            monkeypatch.setattr(config, name, value)
        else:
            setattr(config, name, value)
    if monkeypatch is not None:
        monkeypatch.setattr(config, "RUNTIME_DIRS", runtime_dirs)
    else:
        setattr(config, "RUNTIME_DIRS", runtime_dirs)

    # 全部校验通过后才允许产生任何目录副作用
    _assert_isolated_paths(root)

    root.mkdir(parents=True, exist_ok=True)
    for name in (*ISOLATED_RUNTIME_DIRS, *DERIVED_DIR_ATTRS):
        Path(getattr(config, name)).mkdir(parents=True, exist_ok=True)


@pytest.fixture(scope="session", autouse=True)
def _session_runtime_isolation(request, tmp_path_factory):
    """会话级隔离：先拒绝危险 ``--basetemp``，再建根；结束时配置必须仍为隔离值。

    会话夹具的 finalizer 在所有 function 夹具（含 ``monkeypatch``）teardown 之后执行，
    因此这里能观察到“已还原”的全局配置状态。
    """

    _assert_basetemp_safe(tmp_path_factory)
    _assert_temp_root_safe()
    original = {
        name: getattr(config, name)
        for name in (
            *ISOLATED_FILE_ATTRS,
            *ISOLATED_RUNTIME_DIRS,
            *DERIVED_DIR_ATTRS,
            "RUNTIME_DIRS",
        )
        if hasattr(config, name)
    }
    root = tmp_path_factory.mktemp("runtime")
    _install_isolated_paths(root)
    request.config.stash[_SESSION_ROOT_KEY] = root
    request.config.stash[_ORIGINAL_KEY] = original
    try:
        yield root
    finally:
        # 只校验、**不恢复**：会话夹具的 finalizer 在最后一个测试项的 teardown 阶段执行，
        # 若在此处写回生产配置，该测试项的 pytest_runtest_teardown 后置校验会看到
        # 生产路径而误报（每个会话必然以 1 个 error 结束）。
        # 恢复动作移到 pytest_sessionfinish（所有 teardown 钩子之后），见下。
        try:
            _assert_isolated_paths(root)
        except RuntimeError as check_error:
            _record_violation(request.config, f"<session>: {check_error}")


@pytest.fixture(autouse=True)
def _isolate_runtime_paths(tmp_path: Path, monkeypatch):
    """每测试隔离：先校验临时根与全部配置值，通过后才建目录。

    ``monkeypatch`` 在测试结束后还原到**会话级隔离值**（而不是生产默认路径），
    因此 teardown 阶段的最终校验仍应看到隔离状态。
    """

    root = tmp_path / "runtime"
    _assert_root_safe(root)
    if not _is_within(root, tmp_path):
        raise RuntimeError(
            f"测试隔离失败（fail-closed）：临时根不在 tmp_path 之下：{root}"
        )
    _install_isolated_paths(root, monkeypatch)
    yield


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item, nextitem):
    """在该测试全部夹具 teardown 与 ``monkeypatch`` 还原**之后**做最终校验。

    依据（pytest 9.2.0 / pluggy 1.7.0 源码）：
    - ``_pytest.runner.pytest_runtest_teardown`` 的实现才调用 ``teardown_exact()``，
      wrapper 的后置代码在其之后执行；
    - pluggy ``_multicall`` 对内层异常执行 ``teardown.throw(exception)``，并把后置代码
      新抛出的异常记为新的 ``exception``（``pluggy/_execution.py`` L163-195）。

    因此本钩子：
    - 正常路径：校验失败 → 该测试直接失败（不是 warning）；
    - 内层 teardown 已有异常：仍然执行校验，但只把校验错误以 ``add_note`` 附在原始
      异常上并原样重抛，**不覆盖、不吞掉**原始异常；
    - ``GeneratorExit``（pluggy 可能在 ``close()`` 时注入）直接放行；
    - ``KeyboardInterrupt`` / ``SystemExit`` 按 Python 语义继续传播；进程被强杀或
      崩溃时不会执行任何 finally，属已知边界。
    """

    root = item.config.stash.get(_SESSION_ROOT_KEY, None)
    if root is None:  # 仅 --collect-only 等未执行会话夹具的场景
        result = yield
        return result
    try:
        result = yield
    except GeneratorExit:
        raise
    except BaseException as original:
        try:
            _assert_isolated_paths(root)
        except RuntimeError as check_error:
            # 双异常：原始异常原样继续抛出（不改变 pytest teardown 语义）；
            # 违规单独记为会话级失败（退出码 + 明细），note 仅作补充证据。
            _record_violation(item.config, f"{item.nodeid}: {check_error}")
            if hasattr(original, "add_note"):
                original.add_note(
                    f"测试隔离终态复核失败（原始异常继续抛出）：{check_error}"
                )
        raise
    _assert_isolated_paths(root)
    return result


def pytest_sessionfinish(session, exitstatus):
    """会话收尾：先做终态隔离校验，仅通过后才恢复原始配置。

    时序依据：``pytest_sessionfinish`` 在 ``Session.perform_collect`` 之后的
    teardown 阶段全部结束、所有 ``pytest_runtest_teardown`` 实现（含 trylast 插件）
    都执行完之后才触发，因此这里是「最后一道」校验点，也是唯一安全的恢复点。
    校验失败时保持隔离值（绝不写回生产 data/storage）。

    存在隔离违规时，若退出码仍为 0 则改为失败（违规不得被静默吞掉）。
    """

    config_obj = session.config
    root = config_obj.stash.get(_SESSION_ROOT_KEY, None)
    if root is not None:
        try:
            _assert_isolated_paths(root)
        except RuntimeError as exc:
            _record_violation(config_obj, f"<session-finish>: {exc}")
        else:
            original = config_obj.stash.get(_ORIGINAL_KEY, None) or {}
            for name, value in original.items():
                setattr(config, name, value)

    if not config_obj.stash.get(_VIOLATIONS_KEY, None):
        return
    if session.exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    """打印会话级隔离违规明细：与 per-test 失败并列，不依赖单条 note。"""

    violations = config.stash.get(_VIOLATIONS_KEY, None)
    if not violations or terminalreporter is None:
        return
    terminalreporter.section("测试隔离违规（session-level failure）")
    for line in violations:
        terminalreporter.write_line(line)


@pytest.fixture()
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "test.db"
    conn = _connect(path)
    try:
        db.apply_schema(conn)
        db.set_schema_version(conn)
    finally:
        conn.close()
    return path


@pytest.fixture()
def conn(db_path: Path):
    connection = _connect(db_path)
    try:
        yield connection
    finally:
        connection.close()


# ---------------------------------------------------------------- 数据构造工具

@pytest.fixture()
def seed(conn):
    """返回 (project_id, document_id, reference_id, finding_id) 构造器。"""

    def _seed(
        *,
        seq_no: int = 1,
        with_finding: bool = True,
    ) -> dict[str, int]:
        cur = conn.execute(
            "INSERT INTO projects(title, is_demo) VALUES ('测试论文', 1)"
        )
        project_id = cur.lastrowid
        cur = conn.execute(
            """INSERT INTO documents(project_id, original_filename, stored_key, mime_type,
                                     file_ext, file_size, sha256, parse_status, content_text)
               VALUES (?, 'a.docx', ?, 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                       'docx', 10, ?, 'success', '正文')""",
            (project_id, f"key-{project_id}", f"sha-{project_id}"),
        )
        document_id = cur.lastrowid
        cur = conn.execute(
            """INSERT INTO "references"(project_id, document_id, seq_no, raw_text, origin)
               VALUES (?, ?, ?, '[1] 张三. 论文. 2020', 'auto')""",
            (project_id, document_id, seq_no),
        )
        reference_id = cur.lastrowid
        finding_id = 0
        if with_finding:
            cur = conn.execute(
                """INSERT INTO findings(project_id, document_id, finding_type, signal_type,
                                        paragraph_index, quote, trigger_reason, detection_source, quote_hash)
                   VALUES (?, ?, 'citation_structure', 'dangling_citation', 3, '原文片段',
                           '编号不在有效集合', 'rule_baseline', ?)""",
                (project_id, document_id, f"qh-{project_id}"),
            )
            finding_id = cur.lastrowid
        return {
            "project_id": project_id,
            "document_id": document_id,
            "reference_id": reference_id,
            "finding_id": finding_id,
        }

    return _seed


@pytest.fixture()
def upload_dir(tmp_path: Path, monkeypatch) -> Path:
    """把上传目录指向临时目录，避免测试污染 storage/uploads。

    ``STORAGE_DIR`` 同步指到同一临时父目录，确保六个 storage 子目录仍落在隔离存储根内
    （应用启动的 storage 布局校验会检查严格包含关系）。
    """

    directory = tmp_path / "uploads"
    monkeypatch.setattr(config, "STORAGE_DIR", tmp_path)
    monkeypatch.setattr(config, "UPLOADS_DIR", directory)
    return directory


@pytest.fixture()
def make_docx():
    """构造 DOCX 字节；支持文本框 / OMML / 表格等覆盖不足场景。"""

    def _make(
        paragraphs: list[tuple[str, str | None]],
        *,
        textbox_at: int | None = None,
        math_at: int | None = None,
        table_after: int | None = None,
        table_rows: int = 1,
        table_textbox_after: int | None = None,
        table_cells_after: int | None = None,
        table_grid: list[list[str]] | None = None,
        table_merged_after: int | None = None,
        empty_table_after: int | None = None,
        table_unsupported_only_after: int | None = None,
        header_text: str | None = None,
        footer_text: str | None = None,
        superscript_after: int | None = None,
        run_plans: dict[int, list[tuple[str, str]]] | None = None,
    ) -> bytes:
        from docx import Document
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls

        document = Document()
        for index, (text, style) in enumerate(paragraphs):
            plan = (run_plans or {}).get(index)
            if plan:
                paragraph = document.add_paragraph(style=style)
                for run_text, kind in plan:
                    run = paragraph.add_run(run_text)
                    run.font.superscript = kind == "super"
            else:
                paragraph = (
                    document.add_paragraph(text, style=style)
                    if style
                    else document.add_paragraph(text)
                )
            if textbox_at == index:
                paragraph._p.append(
                    parse_xml(
                        f'<w:r {nsdecls("w")}><w:txbxContent><w:p><w:r>'
                        f"<w:t>文本框内容</w:t></w:r></w:p></w:txbxContent></w:r>"
                    )
                )
            if math_at == index:
                paragraph._p.append(
                    parse_xml(
                        f'<m:oMath {nsdecls("m", "w")}><m:r><m:t>x=1</m:t></m:r></m:oMath>'
                    )
                )
            if table_after == index:
                table = document.add_table(rows=table_rows, cols=1)
                table.cell(0, 0).text = "表格内容"
            if table_textbox_after == index:
                table = document.add_table(rows=1, cols=1)
                table.cell(0, 0).text = "表格内容"
                table.cell(0, 0).paragraphs[0]._p.append(
                    parse_xml(
                        f'<w:r {nsdecls("w")}><w:txbxContent><w:p><w:r>'
                        f"<w:t>表格内文本框</w:t></w:r></w:p></w:txbxContent></w:r>"
                    )
                )
            if table_cells_after == index:
                grid = table_grid or [["表格内容"]]
                table = document.add_table(rows=len(grid), cols=len(grid[0]))
                for row_index, values in enumerate(grid):
                    for col_index, value in enumerate(values):
                        table.cell(row_index, col_index).text = value
            if table_merged_after == index:
                table = document.add_table(rows=1, cols=2)
                merged = table.cell(0, 0).merge(table.cell(0, 1))
                merged.text = "合并内容"
            if empty_table_after == index:
                document.add_table(rows=1, cols=1)
            if table_unsupported_only_after == index:
                table = document.add_table(rows=1, cols=1)
                table.cell(0, 0).paragraphs[0]._p.append(
                    parse_xml(
                        f'<w:r {nsdecls("w")}><w:txbxContent><w:p><w:r>'
                        f"<w:t>仅文本框内容</w:t></w:r></w:p></w:txbxContent></w:r>"
                    )
                )
            if superscript_after == index:
                run = paragraph.add_run("1")
                run.font.superscript = True
        if header_text is not None:
            document.sections[0].header.paragraphs[0].text = header_text
        if footer_text is not None:
            document.sections[0].footer.paragraphs[0].text = footer_text
        buffer = io.BytesIO()
        document.save(buffer)
        return buffer.getvalue()

    return _make
