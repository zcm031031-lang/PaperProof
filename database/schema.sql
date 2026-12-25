-- PaperProof 2.3 数据库结构（唯一依据：PaperProof_2.3_PDR.md 第 8 章 + PaperProof_2.3_SCHEMA_CHANGES.md）
-- 约定：
--   1. "references" 为保留字，所有 SQL 必须加双引号。
--   2. 时间戳统一 UTC，格式 YYYY-MM-DDTHH:MM:SS.SSSZ，由 strftime('%Y-%m-%dT%H:%M:%fZ','now') 生成。
--   3. 追加式审计表：updated_at 插入时等于 created_at，UPDATE/DELETE 由触发器拒绝（Demo 受控重置除外）。
--   4. 本文件只含结构，不含 PRAGMA 与会话参数（由 database/db.py 与 scripts/init_db.py 负责）。

-- ---------------------------------------------------------------- 1. projects

CREATE TABLE projects (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    title            TEXT    NOT NULL,
    student_label    TEXT,
    teacher_label    TEXT,
    -- G1：不维护单一生命周期状态列。项目级状态由 findings / report_snapshots
    --     按 PDR 13.6 聚合为五个事实（见 repositories/project_repo.py），不落库。
    is_demo          INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1)),
    demo_key         TEXT    UNIQUE,
    analysis_sections TEXT,
    created_at       TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at       TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

-- G1：原 (is_demo, status) 随 status 删除。是否保留单列 (is_demo) 由 EXPLAIN QUERY PLAN 实测决定：
--   200k 行 / 1% demo：索引 8.19ms、全表扫描 15.95ms；COUNT 4.62ms / 15.43ms。
--   200k 行 / 50% demo：列表 70.73ms / 60.04ms（索引反而更慢），COUNT 2.93ms / 15.69ms。
--   5k 行：两者均约 1.5ms，无差异。
-- 结论：MVP 中 demo 项目占比低、写 projects 极少，保留单列索引；不用于高选择性扫描。
CREATE INDEX idx_projects_demo ON projects(is_demo);

-- ---------------------------------------------------------------- 2. documents

CREATE TABLE documents (
    id                                INTEGER PRIMARY KEY,
    project_id                        INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    role                              TEXT    NOT NULL DEFAULT 'main' CHECK (role IN ('main', 'supplement')),
    original_filename                 TEXT    NOT NULL,
    stored_key                        TEXT    NOT NULL UNIQUE,
    mime_type                         TEXT    NOT NULL,
    file_ext                          TEXT    NOT NULL,
    file_size                         INTEGER NOT NULL CHECK (file_size > 0),
    sha256                            TEXT    NOT NULL,
    parse_status                      TEXT    NOT NULL CHECK (parse_status IN ('pending', 'success', 'partial', 'failed')),
    parse_message                     TEXT,
    content_text                      TEXT,
    outline_json                      TEXT,
    para_map_json                     TEXT,
    title_extracted                   TEXT,
    abstract_extracted                TEXT,
    scan_coverage_json                TEXT,
    citation_parse_issues_json        TEXT,
    citation_sync                     TEXT    NOT NULL DEFAULT 'unknown' CHECK (citation_sync IN ('unknown', 'not_synced', 'synced')),
    citation_sync_acked_at            TEXT,
    citation_sync_operation_id        TEXT,
    citation_sync_detail_json         TEXT,
    citation_sync_checked_at          TEXT,
    reference_list_sync               TEXT    NOT NULL DEFAULT 'unknown' CHECK (reference_list_sync IN ('unknown', 'not_synced', 'synced')),
    reference_list_sync_checked_at    TEXT,
    reference_list_sync_detail_json   TEXT,
    is_current                        INTEGER NOT NULL DEFAULT 1 CHECK (is_current IN (0, 1)),
    created_at                        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at                        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE UNIQUE INDEX ux_documents_current_main
    ON documents(project_id) WHERE role = 'main' AND is_current = 1;
CREATE INDEX idx_documents_project ON documents(project_id);
CREATE INDEX idx_documents_sha256 ON documents(sha256);

CREATE TRIGGER trg_documents_immutable
BEFORE UPDATE OF sha256, content_text ON documents
WHEN OLD.sha256 IS NOT NEW.sha256 OR OLD.content_text IS NOT NEW.content_text
BEGIN
    SELECT RAISE(ABORT, 'immutable document content');
END;

-- ---------------------------------------------------------------- 2.5 renumber_guard（G6）
-- 重排期间的一次性租约（仅应用层可写）：
--   1. document_id 为主键 ⇒ 同一 document 最多一个有效 guard；
--   2. 行只在重排的单一 BEGIN IMMEDIATE 事务内存在，成功则删除，失败随事务回滚；
--   3. token 由应用层生成并保存在此表，用于同事务内的归属校验；
--      触发器只能读取 OLD/NEW 与本表，**无法**验证 Python 侧 token。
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

-- 仍有有效参考文献 seq_no 为 NULL 时禁止删除 guard：
-- 从数据库层保证"租约解除 ⇒ 编号已回填完整"。
CREATE TRIGGER trg_renumber_guard_delete_requires_complete
BEFORE DELETE ON renumber_guard
WHEN EXISTS (
    SELECT 1 FROM "references"
    WHERE document_id = OLD.document_id AND deleted_at IS NULL AND seq_no IS NULL
)
BEGIN
    SELECT RAISE(ABORT, 'renumber incomplete: active reference has NULL seq_no');
END;


-- ---------------------------------------------------------------- 3. "references"

CREATE TABLE "references" (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id          INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    document_id         INTEGER REFERENCES documents(id) ON DELETE CASCADE,
    seq_no              INTEGER,
    deleted_at          TEXT,
    raw_text            TEXT    NOT NULL,
    confirmed_text      TEXT,
    origin              TEXT    NOT NULL CHECK (origin IN ('auto', 'manual')),
    edited_fields       TEXT,
    title_raw           TEXT,
    title_main          TEXT,
    title_sub           TEXT,
    title               TEXT,
    authors             TEXT,
    venue               TEXT,
    year                INTEGER,
    doi                 TEXT,
    match_status        TEXT    NOT NULL DEFAULT 'unverified'
                        CHECK (match_status IN ('unverified', 'matched', 'inconsistent', 'not_found', 'needs_review')),
    human_review_status TEXT    NOT NULL DEFAULT 'none'
                        CHECK (human_review_status IN ('none', 'matched', 'inconsistent', 'needs_review')),
    confidence          REAL    CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
    diff_json           TEXT,
    source_type         TEXT    CHECK (source_type IS NULL OR source_type IN ('live_api', 'local_cache', 'demo_data')),
    source_name         TEXT    CHECK (source_name IS NULL OR source_name IN ('Crossref', 'OpenAlex')),
    query_time          TEXT,
    created_at          TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at          TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE UNIQUE INDEX ux_refs_seq_active
    ON "references"(document_id, seq_no)
    WHERE deleted_at IS NULL AND seq_no IS NOT NULL;
CREATE INDEX ix_refs_doc_active
    ON "references"(document_id, seq_no)
    WHERE deleted_at IS NULL;
CREATE INDEX idx_refs_doi ON "references"(doi);

-- G6：有效行在重排事务内允许临时 seq_no=NULL，但必须存在同一 document 的 renumber_guard。
-- 触发器只能看到库内 guard；token 归属校验由应用层在同一事务内完成。
-- 未持有 guard 的普通 INSERT/UPDATE 仍不得写入 NULL；guard 不覆盖其他 document。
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

-- ---------------------------------------------------------------- 4. findings

CREATE TABLE findings (
    id                  INTEGER PRIMARY KEY,
    project_id          INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    document_id         INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    finding_type        TEXT    NOT NULL CHECK (finding_type IN ('citation_structure', 'evidence_gap')),
    signal_type         TEXT    NOT NULL CHECK (signal_type IN ('dangling_citation', 'uncited_reference', 'no_citation_marker')),
    reason_code         TEXT,
    section_title       TEXT,
    paragraph_index     INTEGER NOT NULL,
    char_start          INTEGER,
    char_end            INTEGER,
    quote               TEXT    NOT NULL,
    locations_json      TEXT,
    ref_snapshots_json  TEXT    NOT NULL DEFAULT '[]',
    snapshot_incomplete INTEGER NOT NULL DEFAULT 0 CHECK (snapshot_incomplete IN (0, 1)),
    trigger_reason      TEXT    NOT NULL,
    detection_source    TEXT    NOT NULL CHECK (detection_source IN ('rule_baseline', 'llm', 'manual')),
    llm_confidence      REAL,
    status              TEXT    NOT NULL DEFAULT 'open'
                        CHECK (status IN ('open', 'student_submitted', 'awaiting_supplement', 'closed_cleared', 'closed_confirmed')),
    student_flag        TEXT    CHECK (student_flag IS NULL OR student_flag = 'misreport'),
    quote_hash          TEXT    NOT NULL,
    created_at          TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at          TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE UNIQUE INDEX ux_findings_dedup
    ON findings(project_id, document_id, paragraph_index, signal_type, quote_hash);
CREATE INDEX idx_findings_project_status ON findings(project_id, status);
CREATE INDEX idx_findings_document ON findings(document_id);

-- ---------------------------------------------------------------- 5. reviews（追加式）

CREATE TABLE reviews (
    id              INTEGER PRIMARY KEY,
    project_id      INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    finding_id      INTEGER NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
    role            TEXT    NOT NULL CHECK (role IN ('student', 'teacher')),
    action_type     TEXT    NOT NULL CHECK (action_type IN ('student_submission', 'teacher_decision')),
    round_no        INTEGER NOT NULL DEFAULT 1,
    statement       TEXT,
    conclusion      TEXT    CHECK (conclusion IS NULL OR conclusion IN ('cleared', 'confirmed', 'need_more')),
    reason          TEXT,
    operator_label  TEXT,
    idempotency_key TEXT,
    payload_hash    TEXT,
    created_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    -- 0.4 Phase 2A（ADR-023 D-02）：教师复核指向其审阅的那一次学生回应事件。
    -- 追加在列尾，使 schema.sql 新建库与 ALTER TABLE ADD COLUMN 迁移后的列顺序一致。
    in_response_to_review_id INTEGER REFERENCES reviews(id),
    CHECK (updated_at = created_at)
);

CREATE UNIQUE INDEX ux_reviews_round_action
    ON reviews(finding_id, role, action_type, round_no)
    WHERE action_type IN ('student_submission', 'teacher_decision');
CREATE UNIQUE INDEX ux_reviews_idem
    ON reviews(idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX idx_reviews_in_response
    ON reviews(in_response_to_review_id)
    WHERE in_response_to_review_id IS NOT NULL;

CREATE TRIGGER trg_reviews_no_update
BEFORE UPDATE ON reviews
BEGIN
    SELECT RAISE(ABORT, 'reviews is append-only');
END;

CREATE TRIGGER trg_reviews_no_delete
BEFORE DELETE ON reviews
WHEN COALESCE((SELECT is_resetting FROM reset_guard WHERE id = 1), 0) = 0
  OR OLD.project_id IS NOT (SELECT project_id FROM reset_guard WHERE id = 1)
BEGIN
    SELECT RAISE(ABORT, 'reviews is append-only');
END;

-- ---------------------------------------------------------------- 6. attachments

CREATE TABLE attachments (
    id                INTEGER PRIMARY KEY,
    project_id        INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    finding_id        INTEGER NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
    review_id         INTEGER REFERENCES reviews(id) ON DELETE SET NULL,
    original_filename TEXT    NOT NULL,
    stored_key        TEXT    NOT NULL UNIQUE,
    mime_type         TEXT    NOT NULL,
    file_ext          TEXT    NOT NULL,
    file_size         INTEGER NOT NULL CHECK (file_size > 0),
    sha256            TEXT    NOT NULL,
    uploaded_by_role  TEXT    NOT NULL CHECK (uploaded_by_role IN ('student', 'teacher')),
    created_at        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX idx_attachments_sha256 ON attachments(sha256);

-- ---------------------------------------------------------------- 7. verification_records

CREATE TABLE verification_records (
    id                   INTEGER PRIMARY KEY,
    reference_id         INTEGER NOT NULL REFERENCES "references"(id) ON DELETE CASCADE,
    batch_id             INTEGER REFERENCES verification_batches(id) ON DELETE SET NULL,
    source_type          TEXT    NOT NULL CHECK (source_type IN ('live_api', 'local_cache', 'demo_data')),
    source_name          TEXT    NOT NULL CHECK (source_name IN ('Crossref', 'OpenAlex')),
    query_kind           TEXT    NOT NULL CHECK (query_kind IN ('doi_lookup', 'bibliographic_search', 'title_search')),
    query_status         TEXT    NOT NULL DEFAULT 'success'
                         CHECK (query_status IN ('success', 'error', 'timeout', 'rate_limited', 'invalid_response')),
    match_status         TEXT    CHECK (match_status IS NULL OR match_status IN ('matched', 'inconsistent', 'not_found', 'needs_review')),
    query_hash           TEXT    NOT NULL,
    query_value          TEXT,
    query_time           TEXT    NOT NULL,
    http_status          INTEGER,
    latency_ms           INTEGER,
    candidates_json      TEXT,
    best_candidate_json  TEXT,
    diff_json            TEXT,
    error_code           TEXT,
    error_message        TEXT,
    created_at           TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at           TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX idx_vr_ref_time ON verification_records(reference_id, query_time DESC);
CREATE INDEX idx_vr_cache ON verification_records(source_name, query_kind, query_hash, query_time DESC);
CREATE INDEX idx_vr_batch ON verification_records(batch_id);

-- ---------------------------------------------------------------- 8. verification_batches

CREATE TABLE verification_batches (
    id                  INTEGER PRIMARY KEY,
    project_id          INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    document_id         INTEGER NOT NULL REFERENCES documents(id),
    batch_status        TEXT    NOT NULL DEFAULT 'pending'
                        CHECK (batch_status IN ('pending', 'running', 'completed', 'partial', 'failed', 'interrupted')),
    total_refs          INTEGER NOT NULL DEFAULT 0,
    done_refs           INTEGER NOT NULL DEFAULT 0,
    failed_refs         INTEGER NOT NULL DEFAULT 0,
    unresolved_failures INTEGER NOT NULL DEFAULT 0,
    error_summary_json  TEXT,
    is_current          INTEGER NOT NULL DEFAULT 0 CHECK (is_current IN (0, 1)),
    started_at          TEXT,
    completed_at        TEXT,
    created_at          TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at          TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

-- ---------------------------------------------------------------- 9. report_snapshots（追加式）

CREATE TABLE report_snapshots (
    id                             INTEGER PRIMARY KEY,
    project_id                     INTEGER NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    document_id                    INTEGER NOT NULL REFERENCES documents(id) ON DELETE RESTRICT,
    verification_batch_id          INTEGER REFERENCES verification_batches(id) ON DELETE RESTRICT,
    report_status                  TEXT    NOT NULL CHECK (report_status IN ('draft', 'final')),
    generated_at                   TEXT    NOT NULL,
    snapshot_path                  TEXT    NOT NULL UNIQUE,
    sha256                         TEXT    NOT NULL,
    document_version               TEXT    NOT NULL,
    review_event_watermark         INTEGER NOT NULL,
    ref_state_json                 TEXT    NOT NULL,
    citation_sync_snapshot         TEXT    NOT NULL,
    reference_list_sync_snapshot   TEXT    NOT NULL,
    created_at                     TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at                     TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    CHECK (updated_at = created_at)
);

CREATE TRIGGER trg_rs_no_update
BEFORE UPDATE ON report_snapshots
BEGIN
    SELECT RAISE(ABORT, 'report_snapshots is append-only');
END;

CREATE TRIGGER trg_rs_no_delete
BEFORE DELETE ON report_snapshots
WHEN COALESCE((SELECT is_resetting FROM reset_guard WHERE id = 1), 0) = 0
  OR OLD.project_id IS NOT (SELECT project_id FROM reset_guard WHERE id = 1)
BEGIN
    SELECT RAISE(ABORT, 'report_snapshots is append-only');
END;

-- ---------------------------------------------------------------- 10. reference_number_changes（追加式）

CREATE TABLE reference_number_changes (
    id           INTEGER PRIMARY KEY,
    operation_id TEXT    NOT NULL,
    document_id  INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    reference_id INTEGER NOT NULL REFERENCES "references"(id) ON DELETE CASCADE,
    old_seq      INTEGER,
    new_seq      INTEGER,
    reason       TEXT    NOT NULL
                 CHECK (reason IN ('initial', 'append', 'insert', 'delete', 'restore', 'manual_reorder')),
    actor_role   TEXT    NOT NULL CHECK (actor_role IN ('student', 'teacher', 'system')),
    detail_json  TEXT,
    changed_at   TEXT    NOT NULL,
    created_at   TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at   TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    CHECK (updated_at = created_at)
);

CREATE INDEX idx_rnc_op ON reference_number_changes(operation_id);

CREATE TRIGGER trg_rnc_no_update
BEFORE UPDATE ON reference_number_changes
BEGIN
    SELECT RAISE(ABORT, 'reference_number_changes is append-only');
END;

CREATE TRIGGER trg_rnc_no_delete
BEFORE DELETE ON reference_number_changes
WHEN COALESCE((SELECT is_resetting FROM reset_guard WHERE id = 1), 0) = 0
  OR (SELECT d.project_id FROM documents d WHERE d.id = OLD.document_id)
     IS NOT (SELECT project_id FROM reset_guard WHERE id = 1)
BEGIN
    SELECT RAISE(ABORT, 'reference_number_changes is append-only');
END;

-- ---------------------------------------------------------------- 11. reference_confirmations（追加式）

CREATE TABLE reference_confirmations (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    reference_id          INTEGER NOT NULL REFERENCES "references"(id) ON DELETE RESTRICT,
    document_id           INTEGER NOT NULL REFERENCES documents(id) ON DELETE RESTRICT,
    previous_status       TEXT    CHECK (previous_status IS NULL OR previous_status IN ('matched', 'inconsistent', 'needs_review')),
    confirmed_status      TEXT    NOT NULL CHECK (confirmed_status IN ('matched', 'inconsistent', 'needs_review')),
    confirmed_by_role     TEXT    NOT NULL CHECK (confirmed_by_role IN ('student', 'teacher')),
    confirmed_by_user_id  TEXT,
    confirmed_by_label    TEXT    NOT NULL,
    actor_mode            TEXT    NOT NULL DEFAULT 'demo' CHECK (actor_mode IN ('demo', 'authenticated')),
    confirmed_at          TEXT    NOT NULL,
    reason                TEXT    NOT NULL,
    created_at            TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at            TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    CHECK (updated_at = created_at)
);

CREATE INDEX idx_rc_ref_time ON reference_confirmations(reference_id, confirmed_at DESC);
CREATE INDEX idx_rc_doc ON reference_confirmations(document_id);

CREATE TRIGGER trg_rc_no_update
BEFORE UPDATE ON reference_confirmations
BEGIN
    SELECT RAISE(ABORT, 'reference_confirmations is append-only');
END;

CREATE TRIGGER trg_rc_no_delete
BEFORE DELETE ON reference_confirmations
WHEN COALESCE((SELECT is_resetting FROM reset_guard WHERE id = 1), 0) = 0
  OR (SELECT d.project_id FROM documents d WHERE d.id = OLD.document_id)
     IS NOT (SELECT project_id FROM reset_guard WHERE id = 1)
BEGIN
    SELECT RAISE(ABORT, 'reference_confirmations is append-only');
END;

-- ---------------------------------------------------------------- 12. projection_repairs（追加式）

CREATE TABLE projection_repairs (
    id            INTEGER PRIMARY KEY,
    finding_id    INTEGER NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
    before_status TEXT    NOT NULL
                  CHECK (before_status IN ('open', 'student_submitted', 'awaiting_supplement', 'closed_cleared', 'closed_confirmed')),
    after_status  TEXT    NOT NULL
                  CHECK (after_status IN ('open', 'student_submitted', 'awaiting_supplement', 'closed_cleared', 'closed_confirmed')),
    repaired_at   TEXT    NOT NULL,
    reason        TEXT    NOT NULL,
    created_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    CHECK (updated_at = created_at)
);

CREATE TRIGGER trg_pr_no_update
BEFORE UPDATE ON projection_repairs
BEGIN
    SELECT RAISE(ABORT, 'projection_repairs is append-only');
END;

CREATE TRIGGER trg_pr_no_delete
BEFORE DELETE ON projection_repairs
WHEN COALESCE((SELECT is_resetting FROM reset_guard WHERE id = 1), 0) = 0
  OR (SELECT f.project_id FROM findings f WHERE f.id = OLD.finding_id)
     IS NOT (SELECT project_id FROM reset_guard WHERE id = 1)
BEGIN
    SELECT RAISE(ABORT, 'projection_repairs is append-only');
END;

-- ---------------------------------------------------------------- 辅助：reset_guard（单行）

CREATE TABLE reset_guard (
    id           INTEGER PRIMARY KEY CHECK (id = 1),
    is_resetting INTEGER NOT NULL DEFAULT 0 CHECK (is_resetting IN (0, 1)),
    project_id   INTEGER,
    token        TEXT
);

-- 必须预置唯一行：若该行缺失，COALESCE(...,0) 仍会拒绝删除，但显式预置更可读。
INSERT INTO reset_guard (id, is_resetting, project_id, token) VALUES (1, 0, NULL, NULL);

-- ---------------------------------------------------------------- 普通表 updated_at 自动刷新（8.15）
-- 审计表（reviews / reference_number_changes / reference_confirmations / report_snapshots / projection_repairs）不得部署此触发器。

CREATE TRIGGER trg_projects_updated_at AFTER UPDATE ON projects
FOR EACH ROW WHEN NEW.updated_at IS OLD.updated_at
BEGIN
    UPDATE projects SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_documents_updated_at AFTER UPDATE ON documents
FOR EACH ROW WHEN NEW.updated_at IS OLD.updated_at
BEGIN
    UPDATE documents SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_refs_updated_at AFTER UPDATE ON "references"
FOR EACH ROW WHEN NEW.updated_at IS OLD.updated_at
BEGIN
    UPDATE "references" SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_findings_updated_at AFTER UPDATE ON findings
FOR EACH ROW WHEN NEW.updated_at IS OLD.updated_at
BEGIN
    UPDATE findings SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_attachments_updated_at AFTER UPDATE ON attachments
FOR EACH ROW WHEN NEW.updated_at IS OLD.updated_at
BEGIN
    UPDATE attachments SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_vr_updated_at AFTER UPDATE ON verification_records
FOR EACH ROW WHEN NEW.updated_at IS OLD.updated_at
BEGIN
    UPDATE verification_records SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_vb_updated_at AFTER UPDATE ON verification_batches
FOR EACH ROW WHEN NEW.updated_at IS OLD.updated_at
BEGIN
    UPDATE verification_batches SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = NEW.id;
END;
