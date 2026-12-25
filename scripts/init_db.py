"""初始化 / 升级 PaperProof 数据库（幂等）。

用法（``--db`` 必须显式指定，缺失即拒绝）：
    .venv\\Scripts\\python.exe scripts\\init_db.py --db <path> [--check-only]

安全规则：
- 不再有默认数据库路径（旧默认值 config.DB_PATH 在未配置时指向正式库，极其危险）。
  缺失 --db 直接拒绝并提示“这不是常规操作”；正式库 data/paperproof.db 仅在非测试
  进程显式设置 PAPERPROOF_ALLOW_REAL_DB=1 时才允许被操作。
- 运行存储根必须为独立目录（PAPERPROOF_STORAGE_DIR=<独立存储根>）；否则在创建任何
  目录/备份前拒绝。六个 storage 子目录必须落在同一存储根内。
- 新库：执行 database/schema.sql，写 PRAGMA user_version=当前 SCHEMA_VERSION。
- 已存在且版本相同：跳过（幂等），只做完整性检查。
- 已存在且版本较低：先 VACUUM INTO 备份到 config.BACKUPS_DIR（必须位于安全存储根内），
  再按文件名中的 ``<from>_to_<to>`` 校验迁移链，整条链在**单一事务**内执行；
  完整性、外键与结构检查全部通过后才写 user_version；任一步失败整体回滚。
- 迁移链断裂（如 2200 库缺少 2200→2300 迁移）时停下并报告，不猜测、不跳步。
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config  # noqa: E402
from database import db  # noqa: E402

REQUIRED_TABLES = (
    "projects",
    "documents",
    "references",
    "findings",
    "reviews",
    "attachments",
    "verification_records",
    "verification_batches",
    "report_snapshots",
    "reference_number_changes",
    "reference_confirmations",
    "projection_repairs",
    "reset_guard",
    "renumber_guard",
)

REQUIRED_TRIGGERS = (
    "trg_refs_valid_required_insert",
    "trg_refs_valid_required_update",
    "trg_renumber_guard_no_update",
    "trg_renumber_guard_delete_requires_complete",
)

MIGRATION_NAME_RE = re.compile(r"^(?P<order>\d+)_(?P<src>\d{4})_to_(?P<dst>\d{4})\.sql$")

#: 2.2 迁移前置检查：这些表/列必须存在（2.2 PDR 8.1/8.2/8.3/8.4）。
REQUIRED_2200_TABLES = {
    "projects",
    "documents",
    "references",
    "findings",
    "reviews",
    "attachments",
    "verification_records",
}

REQUIRED_2200_COLUMNS = {
    "projects": {"id", "title", "status", "is_demo", "created_at", "updated_at"},
    "documents": {"id", "project_id", "original_filename", "stored_key", "mime_type",
                  "file_ext", "file_size", "sha256", "parse_status", "created_at", "updated_at"},
    "references": {"id", "project_id", "raw_text", "origin", "match_status",
                   "created_at", "updated_at"},
    "findings": {"id", "project_id", "finding_type", "signal_type", "paragraph_index",
                 "quote", "trigger_reason", "detection_source", "status", "quote_hash",
                 "created_at", "updated_at"},
    "reviews": {"id", "project_id", "finding_id", "role", "action_type",
                "created_at", "updated_at"},
    "attachments": {"id", "project_id", "finding_id", "original_filename", "stored_key",
                    "mime_type", "file_ext", "file_size", "sha256", "uploaded_by_role",
                    "created_at", "updated_at"},
    "verification_records": {"id", "reference_id", "source_type", "source_name", "query_time",
                             "query_status", "match_status", "created_at", "updated_at"},
}

#: 2.3 才有的对象：若在 2.2 库中出现，说明版本位不可信。
FORBIDDEN_2200_TABLES = {
    "renumber_guard", "reset_guard", "verification_batches", "report_snapshots",
    "reference_number_changes", "reference_confirmations", "projection_repairs",
}

P22_FINDING_STATUSES = {
    "pending", "student_explained", "teacher_confirmed", "teacher_cleared", "teacher_need_more",
}
P22_REVIEW_ACTIONS = {"student_statement", "teacher_review"}
P22_MATCH_STATUSES = {"matched", "inconsistent", "not_found", "needs_review"}
P22_QUERY_STATUSES = {"success", "error", "timeout", "rate_limited", "invalid_response"}



def _existing_version(path: Path) -> int:
    db.assert_path_allowed(path, "版本探测")
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        return int(conn.execute("PRAGMA user_version").fetchone()[0])
    finally:
        conn.close()


def _apply_script(conn: sqlite3.Connection, sql: str) -> None:
    """新库初始化用：单文件脚本包在独立事务中执行。"""

    conn.executescript("BEGIN IMMEDIATE;\n" + sql + "\n;\nCOMMIT;")


def _execute_sql_script(conn: sqlite3.Connection, sql: str) -> None:
    """在**调用方已开启的事务**内逐条执行脚本（不使用 executescript，避免隐式提交）。

    以 ``sqlite3.complete_statement`` 判断语句边界，可正确处理触发器 BEGIN...END 内的分号。
    """

    buffer = ""
    for line in sql.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statement = buffer.strip()
            if statement:
                conn.execute(statement)
            buffer = ""
    if buffer.strip():
        remainder = "\n".join(
            line for line in buffer.splitlines()
            if line.strip() and not line.strip().startswith("--")
        )
        if remainder.strip():
            raise ValueError("迁移脚本存在不完整语句（缺少结尾分号）")


def _plan_migrations(current_version: int) -> list[tuple[Path, int]]:
    """按文件名顺序规划迁移链；链断裂或终点不匹配时抛 ``ValueError``。"""

    planned: list[tuple[Path, int]] = []
    version = current_version
    for path in sorted(config.MIGRATIONS_DIR.glob("*.sql")):
        match = MIGRATION_NAME_RE.match(path.name)
        if match is None:
            raise ValueError(f"迁移文件名不符合 <order>_<from>_to_<to>.sql：{path.name}")
        src, dst = int(match.group("src")), int(match.group("dst"))
        if dst <= version:
            continue
        if src != version:
            raise ValueError(
                f"迁移链断裂：当前版本 {version}，缺少 {version}→{src} 的迁移（文件 {path.name}）"
            )
        planned.append((path, dst))
        version = dst
    if version != db.SCHEMA_VERSION:
        raise ValueError(
            f"没有可到达目标版本 {db.SCHEMA_VERSION} 的迁移链（规划终点 {version}）"
        )
    return planned


def _precheck_2200(conn: sqlite3.Connection) -> list[str]:
    """2.2 迁移前置检查；返回人工清单（空表示可自动迁移）。"""

    problems: list[str] = []
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    forbidden = sorted(FORBIDDEN_2200_TABLES & tables)
    if forbidden:
        problems.append(f"数据库含 2.3 表 {forbidden}，版本位可能是 2300 而不是 2200，拒绝按 2.2 迁移")

    missing_tables = sorted(REQUIRED_2200_TABLES - tables)
    if missing_tables:
        problems.append(f"缺少 2.2 必需表：{missing_tables}")

    for table, required in REQUIRED_2200_COLUMNS.items():
        if table not in tables:
            continue
        columns = {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}
        missing = sorted(required - columns)
        if missing:
            problems.append(f"表 {table} 缺少 2.2 必需列：{missing}")

    if missing_tables:
        return problems

    fk_rows = conn.execute("PRAGMA foreign_key_check").fetchall()
    if fk_rows:
        problems.append(f"2.2 库 foreign_key_check 非空：{fk_rows[:3]}")

    def _bad_values(label: str, sql: str, allowed: set[str]) -> None:
        rows = conn.execute(sql).fetchall()
        bad = sorted({str(row[0]) for row in rows if row[0] is not None and row[0] not in allowed})
        if bad:
            problems.append(f"{label} 存在无法映射的取值：{bad}")

    _bad_values("findings.status", "SELECT DISTINCT status FROM findings", P22_FINDING_STATUSES)
    _bad_values("reviews.action_type", "SELECT DISTINCT action_type FROM reviews", P22_REVIEW_ACTIONS)
    _bad_values("references.match_status", 'SELECT DISTINCT match_status FROM "references"', P22_MATCH_STATUSES)
    _bad_values("verification_records.query_status",
                "SELECT DISTINCT query_status FROM verification_records", P22_QUERY_STATUSES)

    rows = conn.execute(
        """SELECT p.id,
                  (SELECT COUNT(*) FROM documents d WHERE d.project_id = p.id),
                  (SELECT COUNT(*) FROM "references" r WHERE r.project_id = p.id),
                  (SELECT COUNT(*) FROM findings f WHERE f.project_id = p.id)
           FROM projects p ORDER BY p.id"""
    ).fetchall()
    for project_id, doc_count, ref_count, finding_count in rows:
        if doc_count > 1:
            problems.append(
                f"项目 {project_id}：有 {doc_count} 份文档，无法唯一确定主文档"
                f"（references={ref_count}, findings={finding_count}），需人工先清理文档记录"
            )
        elif doc_count == 0 and (ref_count or finding_count):
            problems.append(
                f"项目 {project_id}：主文档缺失（references={ref_count}, findings={finding_count}），"
                f"无法回填 document_id"
            )
    return problems


def _verify(conn: sqlite3.Connection) -> list[str]:
    problems: list[str] = []
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        problems.append(f"integrity_check={integrity}")
    fk_rows = conn.execute("PRAGMA foreign_key_check").fetchall()
    if fk_rows:
        problems.append(f"foreign_key_check 非空：{fk_rows[:3]}")
    names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    missing = [t for t in REQUIRED_TABLES if t not in names]
    if missing:
        problems.append(f"缺表：{missing}")
    trigger_names = {
        row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")
    }
    missing_triggers = [t for t in REQUIRED_TRIGGERS if t not in trigger_names]
    if missing_triggers:
        problems.append(f"缺触发器：{missing_triggers}")
    project_columns = {row[1] for row in conn.execute("PRAGMA table_info(projects)")}
    if "status" in project_columns:
        problems.append("projects.status 仍存在（G1 未完成）")
    return problems



def initialize(target: Path, *, check_only: bool = False) -> int:
    db.assert_path_allowed(target, "初始化数据库")
    # 存储目录的安全判定：CLI 入口在 main() 中做全子树校验；直接调用本函数时，
    # 真正会写 storage 的迁移前备份仍由 db.backup_database 的存储守卫阻断。
    existed = target.exists()

    if check_only:
        if not existed:
            print(f"[FAIL] 数据库不存在：{target}")
            return 2
        conn = db.connect(target)
        try:
            problems = _verify(conn)
            version = db.read_schema_version(conn)
        finally:
            conn.close()
        print(f"[CHECK] {target} user_version={version} problems={problems or '无'}")
        return 0 if not problems else 2

    if existed:
        version = _existing_version(target)
        if version == db.SCHEMA_VERSION:
            conn = db.connect(target)
            try:
                problems = _verify(conn)
            finally:
                conn.close()
            if problems:
                print(f"[FAIL] 已是最新版本但检查未通过：{problems}")
                return 2
            print(f"[SKIP] 已是 schema_version={version}，无需迁移：{target}")
            return 0
        if version > db.SCHEMA_VERSION:
            print(f"[FAIL] 数据库版本 {version} 高于代码版本 {db.SCHEMA_VERSION}，拒绝降级：{target}")
            return 2

        try:
            migrations = _plan_migrations(version)
        except ValueError as exc:
            print(f"[FAIL] 无法规划迁移，数据库保持 {version}：{exc}")
            return 2

        if version == 2200:
            precheck_conn = db.connect(target)
            try:
                issues = _precheck_2200(precheck_conn)
            finally:
                precheck_conn.close()
            if issues:
                print("[FAIL] 2.2 迁移前置检查未通过，已停止自动迁移（不猜测、不部分迁移）。人工清单：")
                for issue in issues:
                    print(f"  - {issue}")
                return 2

        backup = db.backup_database(target, dest_dir=config.BACKUPS_DIR, version=version)
        print(f"[BACKUP] {backup}")

        conn = db.connect(target)
        problems: list[str] = []
        try:
            conn.execute("BEGIN IMMEDIATE")
            for migration, to_version in migrations:
                _execute_sql_script(conn, migration.read_text(encoding="utf-8"))
                print(f"[MIGRATE] {migration.name} → {to_version}")
            problems = _verify(conn)
            if not problems:
                # 检查全部通过后才写版本位；提交前仍是同一事务。
                db.set_schema_version(conn)
                problems = _verify(conn)
            if problems:
                conn.execute("ROLLBACK")
            else:
                conn.execute("COMMIT")
        except BaseException as exc:  # noqa: BLE001 - 原库必须保留
            if conn.in_transaction:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
            problems = [f"迁移失败，已整体回滚（原库保留，备份见 {backup}）：{exc}"]
        finally:
            conn.close()
        if problems:
            print(f"[FAIL] {problems}")
            print(f"[FAIL] user_version 仍为 {_existing_version(target)}")
            return 2
        print(f"[OK] 迁移完成，schema_version={db.SCHEMA_VERSION}")
        return 0

    # 新库
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = None
    try:
        conn = db.connect(target)
        _apply_script(conn, (config.SCHEMA_PATH).read_text(encoding="utf-8"))
        db.set_schema_version(conn)
        problems = _verify(conn)
    except BaseException as exc:  # noqa: BLE001 - 新库失败可清理半成品
        problems = [f"初始化失败：{exc}"]
        if conn is not None:
            conn.close()
            conn = None
        for suffix in ("", "-wal", "-shm"):
            leftover = Path(str(target) + suffix)
            if leftover.exists():
                leftover.unlink()
    else:
        print(f"[OK] 新建数据库：{target} schema_version={db.SCHEMA_VERSION}")
    finally:
        if conn is not None:
            conn.close()

    if problems:
        print(f"[FAIL] {problems}")
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="初始化 PaperProof 数据库（幂等）")
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="必须显式指定的数据库路径（没有默认值；不会默认指向正式库）",
    )
    parser.add_argument("--check-only", action="store_true", help="只做完整性检查，不建库")
    args = parser.parse_args(argv)

    if args.db is None:
        print(
            "[REFUSED] 必须显式指定 --db <数据库路径>：init_db.py 已移除默认数据库路径"
            "（旧默认值 config.DB_PATH 在未配置时指向正式库 data/paperproof.db）。"
            "这不是常规操作：常规开发请显式传入独立运行库，例如 "
            "--db data\\runtime\\paperproof_0_1.db，并设置 "
            f"{config.STORAGE_DIR_ENV}=<独立存储根>；"
            "测试进程无条件拒绝正式库与正式存储。"
        )
        return 2

    target = Path(args.db)
    try:
        # 判定必须早于 ensure_directories 与任何建库/探测副作用。
        db.assert_path_allowed(target, "CLI 初始化")
        config.assert_storage_layout_allowed("CLI 初始化")
    except (db.DatabaseConfigurationError, config.StorageConfigurationError) as exc:
        print(f"[REFUSED] {exc}")
        return 2
    try:
        config.ensure_directories()
    except config.StorageConfigurationError as exc:
        print(f"[REFUSED] {exc}")
        return 2
    return initialize(target, check_only=args.check_only)


if __name__ == "__main__":
    raise SystemExit(main())
