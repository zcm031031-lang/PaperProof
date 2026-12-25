-- ============================================================================
-- PaperProof 2.2 schema fixture
--
-- 性质：**构造 fixture（基于 2.2 PDR 构造，非真实历史数据库）**。
--       2.2 PDR（用户提供的 2.2 版需求基准，939 行）没有列级 DDL，
--       本文件只依据其 8.1/8.2/8.3/8.4、5.2、5.7、5.8、13.2 的文字要求构造。
--
-- 明确**不包含** 2.3 才有的字段/概念（2.2 原文无依据）：
--   references/findings.document_id、references.seq_no、references.deleted_at、
--   documents.role/is_current、documents.next_seq_no、manual_decision*、
--   ref_snapshots_json、human_review_status、reference_confirmations、
--   reference_number_changes、verification_batches、report_snapshots、
--   projection_repairs、reset_guard、renumber_guard、round_no、idempotency_key。
--
-- 章节依据：
--   8.1  L576-L594  六张核心表 + verification_records；报告动态生成，无报告表
--   8.2  L596-L608  关系、外键、当前主文档"概念"（未给字段名）
--   8.3  L610-L622  所有核心表 created_at/updated_at、UTC、自动刷新
--   8.4  L624-L634  source_type/source_name/query_time、逐次查询记录
--   5.2  L176-L200  raw/confirmed/origin/edited_fields、核验基于确认后数据
--   5.7  L374-L392  附件独立表、多附件、SHA-256、uploaded_by_role
--   5.8  L407-L415  教师三种结论
--   13.2 L911-L913  is_demo 示例
--
-- 构造假设（未获真实样本验证，详见测试报告"差距清单"）：
--   1. 列名/类型由本 fixture 拟定；2.2 原文未给出。
--   3. references.match_status 采用 2.2 5.4 的四种状态。
--   4. findings.status 采用 2.2 工作流的五个人工命名，迁移时映射到 2.3 五态。
--   5. reviews.action_type 采用 student_statement / teacher_review，
--      迁移时映射到 2.3 的 student_submission / teacher_decision。
--   6. findings.ref_seq_snapshot 为 INTEGER（依据 2.3 PDR 15.2 第 8 步对 2.2 的假设；
--      2.2 原文未定义该列，属构造）。
-- ============================================================================

-- ---------------------------------------------------------------- projects（8.1 L582）
CREATE TABLE projects (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT    NOT NULL,
    status     TEXT    NOT NULL,
    is_demo    INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1)),
    created_at TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX p22_idx_projects_demo ON projects(is_demo, status);

-- ---------------------------------------------------------------- documents（8.1 L583, 8.2 L598）
CREATE TABLE documents (
    id                 INTEGER PRIMARY KEY,
    project_id         INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    original_filename  TEXT    NOT NULL,
    stored_key         TEXT    NOT NULL UNIQUE,
    mime_type          TEXT    NOT NULL,
    file_ext           TEXT    NOT NULL,
    file_size          INTEGER NOT NULL CHECK (file_size > 0),
    sha256             TEXT    NOT NULL,
    parse_status       TEXT    NOT NULL CHECK (parse_status IN ('pending', 'success', 'partial', 'failed')),
    parse_message      TEXT,
    content_text       TEXT,
    parse_summary_json TEXT,
    created_at         TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at         TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX p22_idx_documents_project ON documents(project_id);

-- ---------------------------------------------------------------- "references"（8.1 L584, 5.2, 8.4）
CREATE TABLE "references" (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id     INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    raw_text       TEXT    NOT NULL,
    confirmed_text TEXT,
    origin         TEXT    NOT NULL CHECK (origin IN ('auto', 'manual')),
    edited_fields  TEXT,
    title          TEXT,
    authors        TEXT,
    venue          TEXT,
    year           INTEGER,
    doi            TEXT,
    match_status   TEXT    NOT NULL DEFAULT 'needs_review'
                   CHECK (match_status IN ('matched', 'inconsistent', 'not_found', 'needs_review')),
    confidence     REAL    CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
    diff_json      TEXT,
    source_type    TEXT    CHECK (source_type IS NULL OR source_type IN ('live_api', 'local_cache', 'demo_data')),
    source_name    TEXT    CHECK (source_name IS NULL OR source_name IN ('Crossref', 'OpenAlex')),
    query_time     TEXT,
    created_at     TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at     TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX p22_idx_refs_project ON "references"(project_id);
CREATE INDEX p22_idx_refs_doi ON "references"(doi);

-- ---------------------------------------------------------------- findings（8.1 L585, 5.6）
CREATE TABLE findings (
    id                INTEGER PRIMARY KEY,
    project_id        INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    finding_type      TEXT    NOT NULL CHECK (finding_type IN ('citation_structure', 'evidence_gap')),
    signal_type       TEXT    NOT NULL CHECK (signal_type IN ('dangling_citation', 'uncited_reference', 'no_citation_marker')),
    section_title     TEXT,
    paragraph_index   INTEGER NOT NULL,
    char_start        INTEGER,
    char_end          INTEGER,
    quote             TEXT    NOT NULL,
    ref_seq_snapshot  INTEGER,
    trigger_reason    TEXT    NOT NULL,
    detection_source  TEXT    NOT NULL CHECK (detection_source IN ('rule_baseline', 'llm', 'manual')),
    llm_confidence    REAL,
    status            TEXT    NOT NULL DEFAULT 'pending'
                      CHECK (status IN ('pending', 'student_explained', 'teacher_confirmed',
                                        'teacher_cleared', 'teacher_need_more')),
    student_flag      TEXT    CHECK (student_flag IS NULL OR student_flag = 'misreport'),
    quote_hash        TEXT    NOT NULL,
    created_at        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX p22_idx_findings_project_status ON findings(project_id, status);

-- ---------------------------------------------------------------- reviews（8.1 L586, 8.2 L606-L607, 5.8）
CREATE TABLE reviews (
    id             INTEGER PRIMARY KEY,
    project_id     INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    finding_id     INTEGER NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
    role           TEXT    NOT NULL CHECK (role IN ('student', 'teacher')),
    action_type    TEXT    NOT NULL CHECK (action_type IN ('student_statement', 'teacher_review')),
    statement      TEXT,
    conclusion     TEXT    CHECK (conclusion IS NULL OR conclusion IN ('cleared', 'confirmed', 'need_more')),
    reason         TEXT,
    operator_label TEXT,
    created_at     TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at     TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX p22_idx_reviews_finding ON reviews(finding_id);

-- ---------------------------------------------------------------- attachments（8.1 L587, 5.7, 8.2 L603-L605）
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

CREATE INDEX p22_idx_attachments_sha256 ON attachments(sha256);

-- ---------------------------------------------------------------- verification_records（8.1 L589-L592, 8.4）
CREATE TABLE verification_records (
    id                    INTEGER PRIMARY KEY,
    reference_id          INTEGER NOT NULL REFERENCES "references"(id) ON DELETE CASCADE,
    source_type           TEXT    NOT NULL CHECK (source_type IN ('live_api', 'local_cache', 'demo_data')),
    source_name           TEXT    NOT NULL CHECK (source_name IN ('Crossref', 'OpenAlex')),
    query_time            TEXT    NOT NULL,
    query_status          TEXT    NOT NULL DEFAULT 'success'
                          CHECK (query_status IN ('success', 'error', 'timeout', 'rate_limited', 'invalid_response')),
    match_status          TEXT    CHECK (match_status IS NULL OR match_status IN ('matched', 'inconsistent', 'not_found', 'needs_review')),
    candidates_json       TEXT,
    diff_json             TEXT,
    response_summary_json TEXT,
    created_at            TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at            TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX p22_idx_vr_ref_time ON verification_records(reference_id, query_time DESC);

-- ---------------------------------------------------------------- updated_at 自动刷新（8.3 L618-L620）
CREATE TRIGGER p22_projects_updated_at AFTER UPDATE ON projects
FOR EACH ROW WHEN NEW.updated_at IS OLD.updated_at
BEGIN
    UPDATE projects SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = NEW.id;
END;

CREATE TRIGGER p22_documents_updated_at AFTER UPDATE ON documents
FOR EACH ROW WHEN NEW.updated_at IS OLD.updated_at
BEGIN
    UPDATE documents SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = NEW.id;
END;

CREATE TRIGGER p22_refs_updated_at AFTER UPDATE ON "references"
FOR EACH ROW WHEN NEW.updated_at IS OLD.updated_at
BEGIN
    UPDATE "references" SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = NEW.id;
END;

CREATE TRIGGER p22_findings_updated_at AFTER UPDATE ON findings
FOR EACH ROW WHEN NEW.updated_at IS OLD.updated_at
BEGIN
    UPDATE findings SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = NEW.id;
END;

CREATE TRIGGER p22_reviews_updated_at AFTER UPDATE ON reviews
FOR EACH ROW WHEN NEW.updated_at IS OLD.updated_at
BEGIN
    UPDATE reviews SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = NEW.id;
END;

CREATE TRIGGER p22_attachments_updated_at AFTER UPDATE ON attachments
FOR EACH ROW WHEN NEW.updated_at IS OLD.updated_at
BEGIN
    UPDATE attachments SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = NEW.id;
END;

CREATE TRIGGER p22_vr_updated_at AFTER UPDATE ON verification_records
FOR EACH ROW WHEN NEW.updated_at IS OLD.updated_at
BEGIN
    UPDATE verification_records SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = NEW.id;
END;
