"""PaperProof 2.3 集中配置。

设计要点（D9 / D10）：
1. 所有路径以本文件所在目录为项目根解析，不依赖进程当前工作目录（cwd）。
2. 数据库连接参数集中在此，页面层与服务层不得各自硬编码。
3. 目录创建统一走 ``ensure_directories()``，可重复调用（幂等）。
4. 缺省即拒绝：未显式指定独立数据库与独立存储根（且未显式确认正式数据）时，
   启动/守卫必须在创建目录或连接前失败；不得静默回落到 data/paperproof.db 或 storage/。
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------- 项目根目录

#: 项目根目录：以 config.py 所在目录为准，与启动时的 cwd 无关。
BASE_DIR: Path = Path(__file__).resolve().parent

# ---------------------------------------------------------------- 代码与数据目录

DATABASE_DIR: Path = BASE_DIR / "database"
MIGRATIONS_DIR: Path = DATABASE_DIR / "migrations"
SCHEMA_PATH: Path = DATABASE_DIR / "schema.sql"

DATA_DIR: Path = BASE_DIR / "data"
#: 真实运行库的固定路径。测试/启动拦截以该常量为准，不受 DB_PATH 覆盖影响。
REAL_DB_PATH: Path = DATA_DIR / "paperproof.db"
#: 运行库路径覆盖开关（0.1 试用期）。未显式设置时 DB_PATH 仍等于 REAL_DB_PATH，
#: 但应用启动与数据库守卫会拒绝默认运行（缺省即拒绝），不再静默连接正式库。
#: 合法用法：设置 PAPERPROOF_DB_PATH=<独立库路径> 与 PAPERPROOF_STORAGE_DIR=<独立存储根>；
#: 或用 scripts/run_app.ps1（脚本内显式设置独立运行库/存储根）。
DB_PATH_ENV: str = "PAPERPROOF_DB_PATH"
_DB_PATH_OVERRIDE = os.environ.get(DB_PATH_ENV, "").strip()
#: 默认数据库文件位置（D9 已确认）；仅在显式设置环境变量时指向独立库。
DB_PATH: Path = (
    Path(_DB_PATH_OVERRIDE).expanduser().resolve() if _DB_PATH_OVERRIDE else REAL_DB_PATH
)
#: 导入时的原始配置快照：用于判断运行路径是否仍为未配置/未被改写的默认值。
_IMPORT_DEFAULT_DB_PATH: Path = DB_PATH
DEMO_DIR: Path = DATA_DIR / "demo"
CACHE_DIR: Path = DATA_DIR / "cache"

#: 随仓库分发的自带只读演示资产（不放在被 .gitignore 忽略的 data/ 下）。
#: 云端未配置任何 PAPERPROOF_* 环境变量时，应用自动以只读公开演示模式打开它。
BUNDLED_DEMO_DIR: Path = BASE_DIR / "demo"
BUNDLED_DEMO_DB_PATH: Path = BUNDLED_DEMO_DIR / "paperproof_demo.db"
BUNDLED_DEMO_STORAGE_DIR: Path = BUNDLED_DEMO_DIR / "storage"

#: 真实 storage 的固定根（含 375 个历史占位 PNG）。任何未确认的测试/启动都不得访问。
REAL_STORAGE_DIR: Path = BASE_DIR / "storage"
#: 独立存储根覆盖开关；未设置时 STORAGE_DIR 等于 REAL_STORAGE_DIR，启动会被拒绝。
STORAGE_DIR_ENV: str = "PAPERPROOF_STORAGE_DIR"
_STORAGE_DIR_OVERRIDE = os.environ.get(STORAGE_DIR_ENV, "").strip()
STORAGE_DIR: Path = (
    Path(_STORAGE_DIR_OVERRIDE).expanduser().resolve()
    if _STORAGE_DIR_OVERRIDE
    else REAL_STORAGE_DIR
)
#: 导入时的原始存储根快照（用途同 _IMPORT_DEFAULT_DB_PATH）。
_IMPORT_DEFAULT_STORAGE_DIR: Path = STORAGE_DIR
UPLOADS_DIR: Path = STORAGE_DIR / "uploads"
ATTACHMENTS_DIR: Path = STORAGE_DIR / "attachments"
REPORTS_DIR: Path = STORAGE_DIR / "reports"
AUDIT_DIR: Path = STORAGE_DIR / "audit"
BACKUPS_DIR: Path = STORAGE_DIR / "backups"
#: 外部反馈落盘目录（追加式 JSONL，不写入业务数据库）。
FEEDBACK_DIR: Path = STORAGE_DIR / "feedback"

#: 显式承认“我正在操作正式数据”的开关。必须由用户显式设置且值恰为 "1"；
#: 默认未设置即不满足，测试进程中即使设置也一律拒绝（环境变量不可绕过）。
ALLOW_REAL_DB_ENV: str = "PAPERPROOF_ALLOW_REAL_DB"
ALLOW_REAL_STORAGE_ENV: str = "PAPERPROOF_ALLOW_REAL_STORAGE"

#: 公开演示（只读）模式开关：必须显式设置且值恰为 "1"；默认关闭，本地行为不变。
#: 开启后隐藏所有写操作入口，并在数据库写事务与服务写入口双重拒绝写入。
PUBLIC_DEMO_ENV: str = "PAPERPROOF_PUBLIC_DEMO"


class PublicDemoReadOnlyError(RuntimeError):
    """公开演示模式为只读：写操作被拒绝。"""


#: 进程内标记：当前是否已切换到随仓库分发的自带只读演示库。
_BUNDLED_DEMO_ACTIVE: bool = False


def bundled_demo_active() -> bool:
    """是否正在使用随仓库分发的只读演示库（而非显式配置的运行环境）。"""

    return _BUNDLED_DEMO_ACTIVE


def public_demo_enabled() -> bool:
    """是否处于公开演示只读模式（显式开关精确值 "1" 或自带演示库模式）。"""

    return _BUNDLED_DEMO_ACTIVE or os.environ.get(PUBLIC_DEMO_ENV) == "1"


def _runtime_paths_pristine() -> bool:
    """运行路径是否仍为未配置、未被测试/调用方改写的默认值。"""

    if DB_PATH != _IMPORT_DEFAULT_DB_PATH or STORAGE_DIR != _IMPORT_DEFAULT_STORAGE_DIR:
        return False
    if DB_PATH != REAL_DB_PATH or STORAGE_DIR != REAL_STORAGE_DIR:
        return False
    expected_subdirs = {
        "UPLOADS_DIR": STORAGE_DIR / "uploads",
        "ATTACHMENTS_DIR": STORAGE_DIR / "attachments",
        "REPORTS_DIR": STORAGE_DIR / "reports",
        "AUDIT_DIR": STORAGE_DIR / "audit",
        "BACKUPS_DIR": STORAGE_DIR / "backups",
        "FEEDBACK_DIR": STORAGE_DIR / "feedback",
    }
    return all(globals().get(name) == value for name, value in expected_subdirs.items())


def should_enter_bundled_demo() -> bool:
    """是否应自动进入自带只读演示模式。

    仅在“完全没有显式运行配置”（未设置 PAPERPROOF_DB_PATH / PAPERPROOF_STORAGE_DIR /
    正式数据确认开关，且运行路径仍为默认值）且演示库存在时成立；任何显式配置都保持
    原有行为（独立运行库正常读写，正式库/正式 storage 默认仍拒绝连接）。
    """

    if _BUNDLED_DEMO_ACTIVE:
        return True
    explicit_env = (
        DB_PATH_ENV,
        STORAGE_DIR_ENV,
        ALLOW_REAL_DB_ENV,
        ALLOW_REAL_STORAGE_ENV,
    )
    if any(os.environ.get(name, "").strip() for name in explicit_env):
        return False
    public_demo_value = os.environ.get(PUBLIC_DEMO_ENV)
    if public_demo_value is not None and public_demo_value.strip() not in {"", "1"}:
        return False
    if not _runtime_paths_pristine():
        return False
    return BUNDLED_DEMO_DB_PATH.is_file()


def enter_bundled_demo_mode() -> None:
    """把运行路径切换到随仓库分发的只读演示库与演示存储根（不创建任何目录）。"""

    global _BUNDLED_DEMO_ACTIVE
    global DB_PATH, STORAGE_DIR
    global UPLOADS_DIR, ATTACHMENTS_DIR, REPORTS_DIR, AUDIT_DIR, BACKUPS_DIR, FEEDBACK_DIR

    _BUNDLED_DEMO_ACTIVE = True
    DB_PATH = BUNDLED_DEMO_DB_PATH
    STORAGE_DIR = BUNDLED_DEMO_STORAGE_DIR
    UPLOADS_DIR = STORAGE_DIR / "uploads"
    ATTACHMENTS_DIR = STORAGE_DIR / "attachments"
    REPORTS_DIR = STORAGE_DIR / "reports"
    AUDIT_DIR = STORAGE_DIR / "audit"
    BACKUPS_DIR = STORAGE_DIR / "backups"
    FEEDBACK_DIR = STORAGE_DIR / "feedback"


def assert_mutation_allowed(operation: str) -> None:
    """公开演示模式下拒绝任何写操作；默认模式不产生任何限制。"""

    if public_demo_enabled():
        raise PublicDemoReadOnlyError(f"公开演示模式为只读：{operation} 已禁用")

#: 存储身份三态（与数据库身份判定同构）。
STORAGE_REAL = "real_storage"
STORAGE_INDEPENDENT = "independent_storage"
STORAGE_UNKNOWN = "unknown"

#: storage 全子树：根与六个子目录都必须纳入安全判定。
STORAGE_SUBDIR_ATTRS: tuple[str, ...] = (
    "UPLOADS_DIR",
    "ATTACHMENTS_DIR",
    "REPORTS_DIR",
    "AUDIT_DIR",
    "BACKUPS_DIR",
    "FEEDBACK_DIR",
)


class StorageConfigurationError(RuntimeError):
    """运行存储路径不符合安全策略（拒绝必须早于任何目录创建/文件读写）。"""


def _normalized_path_text(path: Path | str) -> str:
    raw = os.fspath(path)
    text = os.fsdecode(raw) if isinstance(raw, bytes) else str(raw)
    return os.path.normcase(
        os.path.realpath(os.path.abspath(os.path.expanduser(text)))
    )


def _is_within_normalized(child: str, parent: str) -> bool:
    """规范化字符串下的“位于之内（含相等）”；大小写/分隔符已由 normcase 归一。"""

    if child == parent:
        return True
    prefix = parent if parent.endswith(os.sep) else parent + os.sep
    return child.startswith(prefix)


def classify_storage_path(path: Path | str) -> str:
    """返回 ``real_storage`` / ``independent_storage`` / ``unknown``。

    正式 storage 根与其任意子路径、以及包含正式 storage 的祖先目录都判为
    ``real_storage``（避免把 STORAGE_DIR 指到项目根后间接覆盖正式存储）。
    """

    try:
        raw = os.fspath(path)
    except TypeError:
        return STORAGE_UNKNOWN
    text = os.fsdecode(raw) if isinstance(raw, bytes) else str(raw)
    if text.lower().startswith("file:"):
        return STORAGE_UNKNOWN
    try:
        candidate = _normalized_path_text(text)
        real = _normalized_path_text(REAL_STORAGE_DIR)
    except (OSError, RuntimeError, ValueError):
        return STORAGE_UNKNOWN
    if _is_within_normalized(candidate, real) or _is_within_normalized(real, candidate):
        return STORAGE_REAL
    return STORAGE_INDEPENDENT


def real_storage_acknowledged() -> bool:
    """显式正式存储确认开关（默认 False；仅接受精确值 "1"）。"""

    return os.environ.get(ALLOW_REAL_STORAGE_ENV) == "1"


def _storage_process_mode() -> str:
    # 延迟导入避免 config ←→ database.db 的模块级循环；不触发任何文件访问。
    from database import db as _db

    return _db.detect_process_mode()


def _storage_refusal_message(purpose: str, mode: str, identity: str) -> str:
    return (
        f"{purpose}被拒绝：进程模式={mode}，目标存储身份={identity}。"
        "正式 storage 目录（storage/ 及其 uploads、attachments、reports、audit、backups、"
        "feedback 子目录）禁止在测试或无法确认的进程中被访问；测试进程下环境变量不可绕过。"
        f"常规运行请设置 {STORAGE_DIR_ENV}=<独立存储根>（例如 data\\runtime\\storage）；"
        f"非测试进程若确实需要操作正式存储，必须显式设置 {ALLOW_REAL_STORAGE_ENV}=1。"
    )


def assert_storage_path_allowed(
    path: Path | str, purpose: str = "存储访问", *, announce: bool = True
) -> str:
    """存储路径守卫：判定早于任何 mkdir / 文件读写。返回身份判定结果。"""

    mode = _storage_process_mode()
    identity = classify_storage_path(path)

    if mode == "test":
        allowed = identity == STORAGE_INDEPENDENT
    elif mode == "non_test":
        if identity == STORAGE_INDEPENDENT:
            allowed = True
        elif identity == STORAGE_REAL:
            allowed = real_storage_acknowledged()
        else:
            allowed = False
    else:  # unknown：与数据库守卫一致，需独立存储 + 启动环境证据
        allowed = (
            identity == STORAGE_INDEPENDENT
            and os.environ.get("PAPERPROOF_STARTUP_VERIFIED") == "1"
        )

    if not allowed:
        raise StorageConfigurationError(_storage_refusal_message(purpose, mode, identity))
    if allowed and mode == "non_test" and identity == STORAGE_REAL and announce:
        logger.warning(
            "非测试进程访问正式 storage（已通过 %s=1 显式确认）：%s",
            ALLOW_REAL_STORAGE_ENV,
            path,
        )
    return identity


def assert_storage_layout_allowed(purpose: str = "运行存储目录") -> tuple[Path, ...]:
    """校验 STORAGE_DIR 全子树：根 + 六个子目录都在同一安全根内且不触正式存储。"""

    root_raw = globals().get("STORAGE_DIR")
    if not isinstance(root_raw, (str, Path)):
        raise StorageConfigurationError(
            f"{purpose}被拒绝：config.STORAGE_DIR 不是路径配置：{type(root_raw)!r}"
        )
    assert_storage_path_allowed(root_raw, purpose)
    try:
        root_norm = _normalized_path_text(root_raw)
    except (OSError, RuntimeError, ValueError) as exc:
        raise StorageConfigurationError(
            f"{purpose}被拒绝：config.STORAGE_DIR 无法解析：{root_raw!r}（{exc}）"
        ) from exc

    resolved: list[Path] = [Path(root_raw)]
    for attr in STORAGE_SUBDIR_ATTRS:
        value = globals().get(attr)
        if not isinstance(value, (str, Path)):
            raise StorageConfigurationError(
                f"{purpose}被拒绝：config.{attr} 缺失或不是路径配置：{type(value)!r}"
            )
        assert_storage_path_allowed(value, f"{purpose}（{attr}）", announce=False)
        try:
            value_norm = _normalized_path_text(value)
        except (OSError, RuntimeError, ValueError) as exc:
            raise StorageConfigurationError(
                f"{purpose}被拒绝：config.{attr} 无法解析：{value!r}（{exc}）"
            ) from exc
        if value_norm == root_norm or not _is_within_normalized(value_norm, root_norm):
            raise StorageConfigurationError(
                f"{purpose}被拒绝：config.{attr} 必须落在独立存储根 config.STORAGE_DIR "
                f"之内且不得与根目录重合（根={root_raw}，实际={value}）。"
                "storage 全子树（uploads/attachments/reports/audit/backups/feedback）"
                "必须由同一个隔离根派生。"
            )
        resolved.append(Path(value))
    return tuple(resolved)

TESTS_DIR: Path = BASE_DIR / "tests"

#: 运行期必须存在的目录（不含 ``database/`` 与 ``tests/`` 这类随代码提交的目录）。
RUNTIME_DIRS: tuple[Path, ...] = (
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

# ---------------------------------------------------------------- 数据库参数（D10）

#: WAL 模式下写入并发表现最好；初始化时设置并读回校验。
JOURNAL_MODE: str = "WAL"
#: 测试默认使用 FULL。性能影响尚未实测，状态为“待验证”，不得在报告中写成已验证。
SYNCHRONOUS: str = "FULL"
#: 每个连接必须显式开启并校验返回值。
FOREIGN_KEYS: bool = True
#: 写锁等待上限；连接参数 timeout 与 PRAGMA busy_timeout 必须保持一致。
BUSY_TIMEOUT_MS: int = 5000
SQLITE_CONNECT_TIMEOUT_S: float = BUSY_TIMEOUT_MS / 1000.0
#: 写事务总尝试次数（含首次），仅 SQLITE_BUSY / SQLITE_BUSY_SNAPSHOT 允许重试。
WRITE_TX_MAX_ATTEMPTS: int = 3
#: 指数退避：第 n 次重试等待 min(BASE * 2**(n-1), MAX)。
RETRY_BACKOFF_BASE_S: float = 0.1
RETRY_BACKOFF_MAX_S: float = 2.0

#: 上传文件限制（PDR 7.4 第 8 条：限制扩展名与大小）。
MAX_UPLOAD_BYTES: int = 20 * 1024 * 1024
ALLOWED_UPLOAD_EXTENSIONS: tuple[str, ...] = (".docx",)

#: 补充附件限制（PDR 5.7：PDF/DOCX/XLSX/CSV/PNG/JPG/JPEG）。
MAX_ATTACHMENT_BYTES: int = 20 * 1024 * 1024
ALLOWED_ATTACHMENT_EXTENSIONS: tuple[str, ...] = (
    ".pdf",
    ".docx",
    ".xlsx",
    ".csv",
    ".png",
    ".jpg",
    ".jpeg",
)

#: 正文引用区间最大跨度（PDR 5.3）：按区间包含的编号数量计，工程保护值。
CITATION_MAX_RANGE_SPAN: int = 20

# ---------------------------------------------------------------- 外部文献核验（PDR 5.4 / 5.5）

#: Crossref / OpenAlex 请求总开关；关闭后页面只展示既有记录，不发起网络请求。
VERIFY_ENABLED: bool = True
#: 连接超时与读取超时（PDR 建议 5 s / 10 s）。
VERIFY_CONNECT_TIMEOUT_S: float = 5.0
VERIFY_READ_TIMEOUT_S: float = 10.0
#: 限流与临时错误的有限重试次数（含首次）与退避上限。
VERIFY_MAX_ATTEMPTS: int = 3
VERIFY_BACKOFF_BASE_S: float = 0.5
VERIFY_BACKOFF_MAX_S: float = 4.0
#: 全局最小请求间隔（PDR 建议 0.2 s）。
VERIFY_MIN_INTERVAL_S: float = 0.2
#: 本地缓存复用窗口：仅复用此窗口内的成功查询，避免把过期结果当实时结果。
VERIFY_CACHE_TTL_S: int = 7 * 24 * 60 * 60
#: 每次查询保留的候选记录上限。
VERIFY_MAX_CANDIDATES: int = 5
#: 请求头（Crossref 建议提供联系方式进入 polite pool）。
VERIFY_USER_AGENT: str = "PaperProof/0.1 (paper metadata check; mailto:paperproof@example.edu)"


def ensure_directories() -> tuple[Path, ...]:
    """创建运行期目录，返回本次实际新建的目录元组（已存在则跳过）。

    两阶段：先校验 storage 全子树与 ``RUNTIME_DIRS`` 每一项都安全，全部通过后
    才允许 ``mkdir``；任何一项指向正式 storage/未知位置时先拒绝、不产生目录副作用。
    自带只读演示模式下不创建任何目录（演示资产随仓库分发，无需持久化副作用）。
    """

    if _BUNDLED_DEMO_ACTIVE:
        return ()

    assert_storage_layout_allowed("创建运行目录")
    directories: list[Path] = []
    for entry in RUNTIME_DIRS:
        if not isinstance(entry, (str, Path)):
            raise StorageConfigurationError(
                f"创建运行目录被拒绝：RUNTIME_DIRS 含非路径项：{entry!r}"
            )
        assert_storage_path_allowed(entry, f"创建运行目录（{entry}）", announce=False)
        directories.append(Path(entry))

    created: list[Path] = []
    for directory in directories:
        if not directory.exists():
            directory.mkdir(parents=True, exist_ok=True)
            created.append(directory)
    return tuple(created)
