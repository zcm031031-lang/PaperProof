"""SQLite 连接与事务基础设施（阶段一 B，D10）。

设计约束：
1. ``isolation_level=None``：事务边界全部显式书写，不使用 sqlite3 模块的隐式事务。
2. 写事务一律 ``BEGIN IMMEDIATE``；读事务仅在需要一致性快照时 ``BEGIN``。
3. 连接级 ``timeout`` 与 ``PRAGMA busy_timeout`` 保持一致（来自 config）。
4. 每个连接显式 ``PRAGMA foreign_keys=ON`` 并校验返回值。
5. ``journal_mode=WAL`` 设置后读回校验；``synchronous`` 读回校验。
6. 重试以**整个事务**为单位，最多 3 次总尝试（含首次），指数退避有上限。
7. 错误分类基于 SQLite 错误码/错误名，不依赖消息文本。
"""

from __future__ import annotations

import contextvars
import datetime as _dt
import logging
import os
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Callable, TypeVar

import config

T = TypeVar("T")

logger = logging.getLogger(__name__)

#: 进程识别三态：测试 / 非测试 / 无法确认。
PROCESS_TEST = "test"
PROCESS_NON_TEST = "non_test"
PROCESS_UNKNOWN = "unknown"

#: 数据库身份三态：真实库 / 独立库 / 无法确认；另加随仓库分发的自带只读演示库。
DB_REAL = "real_database"
DB_INDEPENDENT = "independent_database"
DB_UNKNOWN = "unknown"
DB_BUNDLED_DEMO = "bundled_demo"

#: 进程内单调标记：一旦识别为测试进程，不再回落。
_TEST_MODE_LATCH = False

#: 结构版本：PDR 2.3 写作 ``schema_version=2.3``，user_version 为整数，故编码为 2300；
#: 阶段一 B 收口（G1 删除 projects.status + G6 renumber_guard）升级为 2301；
#: 阶段二 P1（正文引用检查诊断字段）升级为 2302；
#: 0.4 Phase 1（Finding 去重索引纳入 document_id，版本独立）升级为 2303；
#: 0.4 Phase 2A（reviews.in_response_to_review_id，教师复核指向具体学生回应）升级为 2304。
SCHEMA_VERSION = 2304

# SQLite 主错误码
SQLITE_BUSY = 5
SQLITE_LOCKED = 6
SQLITE_CONSTRAINT = 19
# SQLITE_BUSY_SNAPSHOT = SQLITE_BUSY | (2 << 8)
SQLITE_BUSY_SNAPSHOT = 517

_BUSY_NAMES = {"SQLITE_BUSY", "SQLITE_BUSY_SNAPSHOT", "SQLITE_BUSY_TIMEOUT", "SQLITE_BUSY_RECOVERY",
               "SQLITE_BUSY_SNAPSHOT", "SQLITE_BUSY_RECOVERY", "SQLITE_BUSY_TIMEOUT"}

#: 写事务标记：用于拦截"事务内做网络/AI/文件解析"。
_IN_WRITE_TRANSACTION: contextvars.ContextVar[bool] = contextvars.ContextVar("pp_in_write_tx", default=False)

def _truthy_env(name: str) -> bool:
    value = os.environ.get(name)
    return bool(value) and value.strip() != "0"


def _argv_looks_like_pytest() -> bool:
    """弱信号：入口名含 pytest；不解析测试项文本。"""

    try:
        argv0 = os.path.basename(sys.argv[0] or "").lower()
    except (AttributeError, IndexError):
        return False
    return "pytest" in argv0


def detect_process_mode() -> str:
    """返回 ``test`` / ``non_test`` / ``unknown``。

    强信号：受控启动器哨兵、``PYTEST_VERSION``、``PYTEST_CURRENT_TEST``（只判存在）。
    缺失 ``PYTEST_CURRENT_TEST`` 不等于非测试：collection/conftest/import 期都可能缺失。
    一旦进入 test，进程内标记单调保持；``PYTEST_ADDOPTS`` 不作为依据。
    """

    global _TEST_MODE_LATCH
    if _TEST_MODE_LATCH:
        return PROCESS_TEST
    if (
        _truthy_env("PAPERPROOF_TEST_MODE")
        or "PYTEST_VERSION" in os.environ
        or "PYTEST_CURRENT_TEST" in os.environ
    ):
        _TEST_MODE_LATCH = True
        return PROCESS_TEST
    # site/.pth 早期导入时，``python -m ...`` 的 argv 仍是 ['-m', ...]；
    # 此时无法区分 pytest 与人工模块调用，按 unknown 处理（fail-closed）。
    try:
        if sys.argv and sys.argv[0] == "-m":
            return PROCESS_UNKNOWN
    except (AttributeError, IndexError):
        pass
    if "pytest" in sys.modules or _argv_looks_like_pytest():
        return PROCESS_UNKNOWN
    return PROCESS_NON_TEST


def _under_pytest() -> bool:
    """兼容旧调用：等价于 ``detect_process_mode() == 'test'``。"""

    return detect_process_mode() == PROCESS_TEST


def _normalized(path: Path) -> str:
    return os.path.normcase(
        os.path.realpath(os.path.abspath(os.path.expanduser(os.fspath(path))))
    )


def _valid_stat(st: os.stat_result) -> bool:
    return bool(st.st_dev) and bool(st.st_ino)


def _nearest_existing(path: Path) -> Path | None:
    current = path
    while True:
        try:
            if current.exists():
                return current
        except OSError:
            return None
        if current.parent == current:
            return None
        current = current.parent


def identify_database(path: Path | str) -> str:
    """返回 ``real_database`` / ``independent_database`` / ``unknown``。

    规范化路径 + 存在性 + ``st_dev``/``st_ino`` + 父目录身份；任何无法可靠确认
    的情况返回 ``unknown``（由组合规则 fail-closed），不再把 ``OSError`` 当作非真实库。
    """

    try:
        raw = os.fspath(path)
    except TypeError:
        return DB_UNKNOWN
    text = os.fsdecode(raw) if isinstance(raw, bytes) else str(raw)
    if text.lower().startswith("file:"):
        return DB_UNKNOWN

    try:
        candidate = Path(text).expanduser()
        real = config.REAL_DB_PATH
        cand_norm = _normalized(candidate)
        real_norm = _normalized(real)
    except (OSError, RuntimeError, ValueError):
        return DB_UNKNOWN

    if cand_norm == real_norm or cand_norm in {real_norm + "-wal", real_norm + "-shm"}:
        return DB_REAL

    # 随仓库分发的自带只读演示库：按精确路径识别，不依赖正式库是否存在作为基准。
    try:
        demo_norm = _normalized(config.BUNDLED_DEMO_DB_PATH)
    except (OSError, RuntimeError, ValueError):
        demo_norm = None
    if demo_norm is not None and cand_norm == demo_norm:
        return DB_BUNDLED_DEMO

    try:
        cand_exists = candidate.exists()
        real_exists = real.exists()
    except OSError:
        return DB_UNKNOWN

    # 身份基准缺失：除上面已判定的精确路径/侧车外，无法证明任何目标是独立库。
    if not real_exists:
        return DB_UNKNOWN

    if cand_exists:
        try:
            cand_stat = candidate.stat()
        except OSError:
            return DB_UNKNOWN
        if not _valid_stat(cand_stat):
            return DB_UNKNOWN
        try:
            real_stat = real.stat()
        except OSError:
            return DB_UNKNOWN
        if not _valid_stat(real_stat):
            return DB_UNKNOWN
        if (cand_stat.st_dev, cand_stat.st_ino) == (real_stat.st_dev, real_stat.st_ino):
            return DB_REAL
        return DB_INDEPENDENT

    # 目标不存在：先按文件名排除；同名时再看最近存在祖先的目录身份。
    if candidate.name.lower() != real.name.lower():
        return DB_INDEPENDENT
    ancestor = _nearest_existing(candidate.parent)
    if ancestor is None:
        return DB_UNKNOWN
    try:
        ancestor_stat = ancestor.stat()
        real_stat = real.stat()
        real_parent_stat = real.parent.stat()
    except OSError:
        return DB_UNKNOWN
    if not (_valid_stat(ancestor_stat) and _valid_stat(real_stat)):
        return DB_UNKNOWN
    if (ancestor_stat.st_dev, ancestor_stat.st_ino) == (real_stat.st_dev, real_stat.st_ino):
        return DB_REAL
    if (ancestor_stat.st_dev, ancestor_stat.st_ino) == (
        real_parent_stat.st_dev,
        real_parent_stat.st_ino,
    ):
        return DB_UNKNOWN
    return DB_INDEPENDENT


def is_real_db_path(path: Path | str) -> bool:
    """兼容旧调用；精确真实库（含 WAL/SHM）返回 True，无法确认返回 False。"""

    return identify_database(path) == DB_REAL


def _refusal_message(purpose: str, mode: str, identity: str) -> str:
    return (
        f"{purpose}被拒绝：进程模式={mode}，目标身份={identity}。"
        "真实数据库 data/paperproof.db 及其 WAL/SHM 禁止在测试或无法确认的进程中被访问；"
        "测试进程下环境变量不可绕过，禁止以任何开关放行。"
        f"常规运行请设置 {config.DB_PATH_ENV}=<独立运行库路径> 并同时设置 "
        f"{config.STORAGE_DIR_ENV}=<独立存储根>；非测试进程若确实需要操作正式数据库，"
        f"必须显式设置 {config.ALLOW_REAL_DB_ENV}=1 承认‘我正在操作正式数据’。"
    )


def real_db_acknowledged() -> bool:
    """显式正式数据库确认开关（默认 False；仅接受精确值 "1"，测试进程不可用）。"""

    return os.environ.get(config.ALLOW_REAL_DB_ENV) == "1"


def assert_path_allowed(path: Path | str, purpose: str = "数据库访问") -> None:
    """A/B 组合判定；拒绝早于任何文件副作用。"""

    mode = detect_process_mode()
    identity = identify_database(path)

    if identity == DB_BUNDLED_DEMO:
        # 自带演示库仅在公开演示（只读）模式下可用；始终强制只读连接（见 connect）。
        allowed = config.public_demo_enabled()
    elif mode == PROCESS_TEST:
        allowed = identity == DB_INDEPENDENT
    elif mode == PROCESS_NON_TEST:
        if identity == DB_INDEPENDENT:
            allowed = True
        elif identity == DB_REAL:
            # 默认阻断；只有显式开关（非默认值）可承认正式数据。
            allowed = real_db_acknowledged()
        else:
            allowed = False
    else:  # unknown
        # PAPERPROOF_STARTUP_VERIFIED 仅作“启动环境证据”，任何进程都可伪造，
        # 不是安全授权；只有身份已被可靠证明为独立库时才允许。
        allowed = (
            identity == DB_INDEPENDENT
            and os.environ.get("PAPERPROOF_STARTUP_VERIFIED") == "1"
        )

    if not allowed:
        raise DatabaseConfigurationError(_refusal_message(purpose, mode, identity))
    if mode == PROCESS_NON_TEST and identity == DB_REAL:
        logger.warning(
            "非测试进程访问真实数据库（已通过 %s=1 显式确认）：%s",
            config.ALLOW_REAL_DB_ENV,
            path,
        )


def runtime_environment_status(db_path: Path | str | None = None) -> dict[str, Any]:
    """当前运行环境（数据库/存储）身份与显式确认状态；不做连接、不建目录。"""

    target = Path(db_path) if db_path is not None else config.DB_PATH
    return {
        "db_path": str(target),
        "db_identity": identify_database(target),
        "process_mode": detect_process_mode(),
        "real_db_acknowledged": real_db_acknowledged(),
        "allow_real_db_env": config.ALLOW_REAL_DB_ENV,
        "storage_dir": str(config.STORAGE_DIR),
        "storage_identity": config.classify_storage_path(config.STORAGE_DIR),
        "real_storage_acknowledged": config.real_storage_acknowledged(),
        "allow_real_storage_env": config.ALLOW_REAL_STORAGE_ENV,
    }


def assert_runtime_environment_allowed(
    purpose: str = "应用启动", db_path: Path | str | None = None
) -> dict[str, Any]:
    """入口统一守卫：数据库路径 + storage 全子树；拒绝必须早于任何副作用。"""

    target = Path(db_path) if db_path is not None else config.DB_PATH
    assert_path_allowed(target, purpose)
    config.assert_storage_layout_allowed(purpose)
    return runtime_environment_status(target)


def guard_real_db(path: Path | str) -> None:
    """统一守卫入口（旧名称保留）。"""

    assert_path_allowed(path, "数据库访问")



class DatabaseError(Exception):
    """数据库层统一错误基类。"""


class DatabaseConfigurationError(DatabaseError):
    """连接参数或 PRAGMA 校验失败。"""


class TransactionError(DatabaseError):
    """事务层错误基类。"""


class TransactionRetryExhausted(TransactionError):
    """重试次数用尽，事务未能提交。"""

    def __init__(self, attempts: int, last_error: BaseException, detail: str = "") -> None:
        self.attempts = attempts
        self.last_error = last_error
        message = f"写事务在 {attempts} 次尝试后仍未成功"
        if detail:
            message = f"{message}：{detail}"
        super().__init__(message)


class LockDiagnosisError(TransactionError):
    """SQLITE_LOCKED：连接/游标/递归占用问题，不盲目重试。"""

    def __init__(self, detail: dict[str, Any], original: BaseException) -> None:
        self.detail = detail
        self.original = original
        super().__init__(
            "SQLITE_LOCKED：疑似连接/游标/递归占用冲突，已停止自动重试。"
            f"诊断：{detail}"
        )


class ExternalIoInTransactionError(TransactionError):
    """在写事务回调内触发了外部 I/O（网络/AI/文件解析）。"""


# ---------------------------------------------------------------- 连接

def connect(db_path: Path | str | None = None, *, read_only: bool = False) -> sqlite3.Connection:
    """创建并配置连接；任何 PRAGMA 校验失败都抛 ``DatabaseConfigurationError``。"""

    path = Path(db_path) if db_path is not None else config.DB_PATH
    identity = identify_database(path)
    immutable = identity == DB_BUNDLED_DEMO
    if immutable and config.public_demo_enabled():
        # 自带演示库永远只读，避免任何写操作或 WAL 侧车文件副作用。
        read_only = True
    assert_path_allowed(path, "连接数据库")

    if read_only:
        if not path.exists():
            raise DatabaseConfigurationError(f"只读连接要求数据库文件已存在：{path}")
        suffix = "?mode=ro&immutable=1" if immutable else "?mode=ro"
        uri = f"file:{path.as_posix()}{suffix}"
        conn = sqlite3.connect(uri, uri=True, isolation_level=None, timeout=config.SQLITE_CONNECT_TIMEOUT_S)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), isolation_level=None, timeout=config.SQLITE_CONNECT_TIMEOUT_S)

    try:
        _configure_connection(conn, read_only=read_only, immutable=immutable)
    except BaseException:
        conn.close()
        raise
    return conn


def _configure_connection(
    conn: sqlite3.Connection, *, read_only: bool, immutable: bool = False
) -> None:
    conn.execute(f"PRAGMA busy_timeout = {config.BUSY_TIMEOUT_MS}")
    busy_timeout = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    if busy_timeout != config.BUSY_TIMEOUT_MS:
        raise DatabaseConfigurationError(f"busy_timeout 校验失败：期望 {config.BUSY_TIMEOUT_MS}，实际 {busy_timeout}")

    if not read_only:
        journal_mode = conn.execute(f"PRAGMA journal_mode = {config.JOURNAL_MODE}").fetchone()[0]
    else:
        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    if immutable:
        # immutable 只读打开不会激活 WAL，SQLite 报告 delete；接受两种只读报告值。
        if str(journal_mode).lower() not in {"wal", "delete"}:
            raise DatabaseConfigurationError(
                f"journal_mode 校验失败：只读不可变连接期望 wal/delete，实际 {journal_mode}"
            )
    elif str(journal_mode).lower() != config.JOURNAL_MODE.lower():
        raise DatabaseConfigurationError(f"journal_mode 校验失败：期望 {config.JOURNAL_MODE}，实际 {journal_mode}")

    if not read_only:
        conn.execute(f"PRAGMA synchronous = {config.SYNCHRONOUS}")
    synchronous = conn.execute("PRAGMA synchronous").fetchone()[0]
    expected_sync = {"OFF": 0, "NORMAL": 1, "FULL": 2, "EXTRA": 3}[config.SYNCHRONOUS.upper()]
    if synchronous != expected_sync:
        raise DatabaseConfigurationError(f"synchronous 校验失败：期望 {expected_sync}，实际 {synchronous}")

    conn.execute("PRAGMA foreign_keys = ON")
    foreign_keys = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    if foreign_keys != 1:
        raise DatabaseConfigurationError(f"foreign_keys 校验失败：实际 {foreign_keys}")


# ---------------------------------------------------------------- 错误分类

def error_code(exc: BaseException) -> int | None:
    return getattr(exc, "sqlite_errorcode", None)


def error_name(exc: BaseException) -> str | None:
    return getattr(exc, "sqlite_errorname", None)


def classify_error(exc: BaseException) -> str:
    """返回 ``busy_snapshot`` / ``busy`` / ``locked`` / ``constraint`` / ``other``。

    判定顺序固定：``SQLITE_BUSY_SNAPSHOT`` 必须先于普通 ``SQLITE_BUSY``。
    """

    name = error_name(exc)
    code = error_code(exc)

    if name == "SQLITE_BUSY_SNAPSHOT" or code == SQLITE_BUSY_SNAPSHOT:
        return "busy_snapshot"

    base_code = None if code is None else code & 0xFF
    if name in _BUSY_NAMES or base_code == SQLITE_BUSY:
        return "busy"
    if name in {"SQLITE_LOCKED", "SQLITE_LOCKED_SHAREDCACHE"} or base_code == SQLITE_LOCKED:
        return "locked"
    if isinstance(exc, sqlite3.IntegrityError) or base_code == SQLITE_CONSTRAINT:
        return "constraint"
    return "other"


def is_retryable(exc: BaseException) -> bool:
    return classify_error(exc) in {"busy", "busy_snapshot"}


# ---------------------------------------------------------------- 事务内外部 I/O 拦截

def in_write_transaction() -> bool:
    return _IN_WRITE_TRANSACTION.get()


def assert_no_external_io(operation: str) -> None:
    """显式约定：网络请求、AI 调用、文件解析入口必须先调用本函数。

    在写事务回调内调用会抛 ``ExternalIoInTransactionError``，从而把
    "写事务内做 API/AI/文件解析" 变成可测的硬失败。
    """

    if in_write_transaction():
        raise ExternalIoInTransactionError(f"写事务内禁止执行外部 I/O：{operation}")


# ---------------------------------------------------------------- 事务

def _backoff_delay(attempt: int) -> float:
    """第 attempt 次失败后的等待时间（attempt 从 1 开始）。"""

    return min(config.RETRY_BACKOFF_BASE_S * (2 ** (attempt - 1)), config.RETRY_BACKOFF_MAX_S)


def _rollback_quietly(conn: sqlite3.Connection) -> None:
    if conn.in_transaction:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass


def write_transaction(
    callback: Callable[[sqlite3.Connection], T],
    *,
    db_path: Path | str | None = None,
    attempts: int | None = None,
    on_retry: Callable[[int, BaseException], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """执行写事务；失败以**整个事务**为单位重试。

    每次尝试使用新连接，确保旧事务已结束；重试前退避；超过上限抛
    ``TransactionRetryExhausted``（不静默丢失败）。
    """

    config.assert_mutation_allowed("数据库写事务")

    total = attempts if attempts is not None else config.WRITE_TX_MAX_ATTEMPTS
    if total < 1:
        raise ValueError("attempts 必须 >= 1")

    last_error: BaseException | None = None

    for attempt in range(1, total + 1):
        conn = connect(db_path)
        token = _IN_WRITE_TRANSACTION.set(True)
        try:
            if conn.in_transaction:
                raise TransactionError("新连接上存在未结束事务，拒绝开始写事务")
            conn.execute("BEGIN IMMEDIATE")
            result = callback(conn)
            if not conn.in_transaction:
                raise TransactionError("写事务在回调中被提前结束，拒绝提交")
            conn.execute("COMMIT")
            return result
        except BaseException as exc:  # noqa: BLE001 - 需要按错误码分类
            _rollback_quietly(conn)
            kind = classify_error(exc)

            if kind == "locked":
                raise LockDiagnosisError(_diagnose_locked(conn, db_path), exc) from exc

            if kind in {"busy", "busy_snapshot"}:
                last_error = exc
                if attempt >= total:
                    raise TransactionRetryExhausted(attempt, exc) from exc
                if on_retry is not None:
                    on_retry(attempt, exc)
                sleep(_backoff_delay(attempt))
                continue

            raise
        finally:
            _IN_WRITE_TRANSACTION.reset(token)
            if conn.in_transaction:
                _rollback_quietly(conn)
            conn.close()

    raise TransactionRetryExhausted(total, last_error or RuntimeError("unknown"), "循环异常退出")


def read_transaction(
    callback: Callable[[sqlite3.Connection], T],
    *,
    db_path: Path | str | None = None,
) -> T:
    """显式事务读：用于需要一致性快照的跨表读取。"""

    conn = connect(db_path)
    try:
        conn.execute("BEGIN")
        result = callback(conn)
        conn.execute("COMMIT")
        return result
    except BaseException:
        _rollback_quietly(conn)
        raise
    finally:
        conn.close()


def _diagnose_locked(conn: sqlite3.Connection, db_path: Path | str | None) -> dict[str, Any]:
    """收集 SQLITE_LOCKED 的最小诊断信息（不重试）。"""

    detail: dict[str, Any] = {
        "db_path": str(Path(db_path) if db_path is not None else config.DB_PATH),
        "journal_mode": conn.execute("PRAGMA journal_mode").fetchone()[0],
        "in_transaction": conn.in_transaction,
        "hint": "检查是否有未关闭的游标、共享缓存连接或触发器递归占用",
    }
    return detail


# ---------------------------------------------------------------- 备份

def backup_database(
    db_path: Path | str | None = None,
    *,
    dest_dir: Path | str | None = None,
    version: int | str | None = None,
    method: str = "vacuum_into",
) -> Path:
    """在线备份；默认落 ``config.BACKUPS_DIR``，文件名含 UTC 时间与版本。"""

    source = Path(db_path) if db_path is not None else config.DB_PATH
    assert_path_allowed(source, "备份源")
    if not source.exists():
        raise DatabaseError(f"数据库不存在，无法备份：{source}")

    target_dir = Path(dest_dir) if dest_dir is not None else config.BACKUPS_DIR
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    version_label = version if version is not None else SCHEMA_VERSION
    dest = target_dir / f"paperproof-{stamp}-v{version_label}.bak"
    # 目标判定必须早于 mkdir 与任何写入；目标通常不存在，按规范化路径与父目录身份判定。
    assert_path_allowed(dest, "备份目标")
    config.assert_storage_path_allowed(target_dir, "备份目标目录")
    target_dir.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        raise DatabaseError(f"备份目标已存在：{dest}")

    if method == "vacuum_into":
        conn = sqlite3.connect(str(source), isolation_level=None)
        try:
            conn.execute("VACUUM INTO ?", (str(dest),))
        finally:
            conn.close()
    elif method == "backup_api":
        src = sqlite3.connect(str(source), isolation_level=None)
        dst = sqlite3.connect(str(dest), isolation_level=None)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
    else:
        raise ValueError(f"未知备份方式：{method}")

    if not dest.exists() or dest.stat().st_size == 0:
        raise DatabaseError(f"备份文件未生成或为空：{dest}")
    return dest


# ---------------------------------------------------------------- 结构装配（供 scripts/init_db.py 与测试复用）

def apply_schema(conn: sqlite3.Connection, schema_path: Path | str | None = None) -> None:
    """在给定连接上执行 schema.sql（不含 PRAGMA，不含版本位）。"""

    path = Path(schema_path) if schema_path is not None else config.SCHEMA_PATH
    sql = path.read_text(encoding="utf-8")
    if conn.in_transaction:
        raise TransactionError("apply_schema 需要未开启事务的连接")
    conn.executescript(sql)


def read_schema_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


#: 页面运行依赖的 2302 列（缺任一项即无法完成正文引用检查）。
REQUIRED_DOCUMENT_COLUMNS = ("citation_sync_detail_json", "citation_sync_checked_at")


def probe_database(path: Path | str | None = None) -> dict:
    """只读探测运行库：是否存在、user_version 是否等于代码版本、必需列是否齐全。

    只读连接不写库；探测失败（不存在/无法确认/PRAGMA 校验失败）返回 ``ready=False``，
    由页面层给出可操作提示，而不是在运行时抛 ``no such column``。
    """

    target = Path(path) if path is not None else config.DB_PATH
    info: dict[str, Any] = {
        "path": str(target),
        "exists": False,
        "user_version": None,
        "expected_version": SCHEMA_VERSION,
        "missing_columns": [],
        "ready": False,
        "error": None,
    }
    try:
        info["exists"] = target.exists()
    except OSError as exc:
        info["error"] = f"无法读取数据库路径：{exc}"
        return info
    if not info["exists"]:
        return info

    conn = None
    try:
        conn = connect(target, read_only=True)
        info["user_version"] = read_schema_version(conn)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(documents)")}
        info["missing_columns"] = [
            name for name in REQUIRED_DOCUMENT_COLUMNS if name not in columns
        ]
    except (DatabaseError, sqlite3.Error) as exc:
        info["error"] = f"数据库探测失败：{exc}"
        return info
    finally:
        if conn is not None:
            conn.close()

    info["ready"] = (
        info["user_version"] == SCHEMA_VERSION and not info["missing_columns"]
    )
    return info


def set_schema_version(conn: sqlite3.Connection, version: int = SCHEMA_VERSION) -> None:
    conn.execute(f"PRAGMA user_version = {int(version)}")
    if read_schema_version(conn) != int(version):
        raise DatabaseError("user_version 写入校验失败")
