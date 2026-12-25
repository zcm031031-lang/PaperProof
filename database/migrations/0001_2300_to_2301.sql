-- 迁移 2300 → 2301（阶段一 B 收口）
-- 内容：
--   G1：删除 projects.status 及其复合索引，重建单列 idx_projects_demo(is_demo)。
--   G6：新增 renumber_guard；调整 "references" 有效行必填触发器，使其只在
--       目标 document 持有有效 guard 时允许临时 seq_no=NULL。
-- 约定：
--   1. 本文件不含 BEGIN/COMMIT，由 scripts/init_db.py 包在单一事务内执行；
--   2. 任一步失败整体回滚，user_version 保持 2300；
--   3. 全部检查通过后才由 init_db 写入 2301。

-- ---------------------------------------------------------------- G1

DROP INDEX idx_projects_demo;

ALTER TABLE projects DROP COLUMN status;

-- 依据 EXPLAIN QUERY PLAN 实测（见 database/schema.sql 注释）保留单列索引。
CREATE INDEX idx_projects_demo ON projects(is_demo);

-- ---------------------------------------------------------------- G6

CREATE TABLE renumber_guard (
    document_id  INTEGER PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    operation_id TEXT    NOT NULL,
    token        TEXT    NOT NULL CHECK (length(token) >= 32),
    created_at   TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TRIGGER trg_renumber_guard_no_update
BEFORE UPDATE ON renumber_guard
BEGIN
    SELECT RAISE(ABORT, 'renumber_guard is not updatable');
END;

CREATE TRIGGER trg_renumber_guard_delete_requires_complete
BEFORE DELETE ON renumber_guard
WHEN EXISTS (
    SELECT 1 FROM "references"
    WHERE document_id = OLD.document_id AND deleted_at IS NULL AND seq_no IS NULL
)
BEGIN
    SELECT RAISE(ABORT, 'renumber incomplete: active reference has NULL seq_no');
END;

DROP TRIGGER trg_refs_valid_required_insert;

CREATE TRIGGER trg_refs_valid_required_insert
BEFORE INSERT ON "references"
WHEN NEW.deleted_at IS NULL
 AND (
    NEW.document_id IS NULL
    OR (
        NEW.seq_no IS NULL
        AND NOT EXISTS (
            SELECT 1 FROM renumber_guard g WHERE g.document_id = NEW.document_id
        )
    )
 )
BEGIN
    SELECT RAISE(ABORT, 'active reference requires document_id and seq_no');
END;

DROP TRIGGER trg_refs_valid_required_update;

CREATE TRIGGER trg_refs_valid_required_update
BEFORE UPDATE OF document_id, seq_no, deleted_at ON "references"
WHEN NEW.deleted_at IS NULL
 AND (
    NEW.document_id IS NULL
    OR (
        NEW.seq_no IS NULL
        AND NOT EXISTS (
            SELECT 1 FROM renumber_guard g WHERE g.document_id = NEW.document_id
        )
    )
 )
BEGIN
    SELECT RAISE(ABORT, 'active reference requires document_id and seq_no');
END;
