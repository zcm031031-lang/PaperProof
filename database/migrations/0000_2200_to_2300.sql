-- 迁移 2200 → 2300（PaperProof 2.2 → 2.3 结构）
--
-- 依据：PaperProof_2.3_PDR.md 15.2/15.3/15.4、2.2 PDR 8.1–8.4。
-- 2.2 fixture 为构造 fixture（非真实历史数据库），2.2 PDR 没有列级 DDL。
--
-- 2.2 原文核对结论（详见 docs/decisions/ADR-012）：
--   1. 2.2 没有 next_seq_no、manual_decision*、references/findings.document_id、
--      references.seq_no、references.deleted_at、documents.role/is_current。
--   2. 2.2 没有报告表（8.1 L594：报告动态生成）、没有批次/人工确认审计/编号变更审计。
--   3. 因此本迁移不删除 next_seq_no / manual_decision*，也不生成任何
--      reference_confirmations；不伪造历史。
--
-- 步骤（PDR 15.2，顺序保持一致）：
--   1. 表重建（先改名保留原表，建新表并显式列复制；回滚由外层事务保证）
--   2. 回填 references.document_id（仅主文档唯一时）
--   3. 回填 findings.document_id（同条件；不唯一时前置检查已停止）
--   4. 快照 ref_seq_snapshot → ref_snapshots_json（15.3）
--   5. 旧人工确认：2.2 无旧字段 ⇒ 0 条
--   6. 建新表、索引、触发器、外键
--   7. 删除旧表
--   8. 版本位由 scripts/init_db.py 在全部检查通过后写 2300
--
-- 本文件不含 BEGIN/COMMIT，由 init_db 在单一事务内逐条执行。

-- ================================================================ 0. 保留旧表
ALTER TABLE projects RENAME TO _p22_projects;
ALTER TABLE documents RENAME TO _p22_documents;
ALTER TABLE "references" RENAME TO _p22_references;
ALTER TABLE findings RENAME TO _p22_findings;
ALTER TABLE reviews RENAME TO _p22_reviews;
ALTER TABLE attachments RENAME TO _p22_attachments;
ALTER TABLE verification_records RENAME TO _p22_verification_records;

-- ================================================================ 1. 2300 新表
CREATE TABLE projects (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    title            TEXT    NOT NULL,
    student_label    TEXT,
    teacher_label    TEXT,
    status           TEXT    NOT NULL,
    is_demo          INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1)),
    demo_key         TEXT    UNIQUE,
    analysis_sections TEXT,
    created_at       TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at       TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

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
    reference_list_sync               TEXT    NOT NULL DEFAULT 'unknown' CHECK (reference_list_sync IN ('unknown', 'not_synced', 'synced')),
    reference_list_sync_checked_at    TEXT,
    reference_list_sync_detail_json   TEXT,
    is_current                        INTEGER NOT NULL DEFAULT 1 CHECK (is_current IN (0, 1)),
    created_at                        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at                        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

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
    CHECK (updated_at = created_at)
);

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

CREATE TABLE reset_guard (
    id           INTEGER PRIMARY KEY CHECK (id = 1),
    is_resetting INTEGER NOT NULL DEFAULT 0 CHECK (is_resetting IN (0, 1)),
    project_id   INTEGER,
    token        TEXT
);

INSERT INTO reset_guard (id, is_resetting, project_id, token) VALUES (1, 0, NULL, NULL);

-- ================================================================ 2. 数据搬迁（显式列名）

-- 2.1 projects：2.2 无 student_label/teacher_label/demo_key/analysis_sections
INSERT INTO projects (id, title, student_label, teacher_label, status, is_demo,
                      demo_key, analysis_sections, created_at, updated_at)
SELECT id, title, NULL, NULL, status, is_demo, NULL, NULL, created_at, updated_at
FROM _p22_projects;

-- 2.2 documents：主文档唯一（前置检查保证每项目 ≤1 份）；
--     解析摘要 parse_summary_json 在 2.3 无对应列，未迁移（保留原文/状态/消息）。
INSERT INTO documents (id, project_id, role, original_filename, stored_key, mime_type,
                       file_ext, file_size, sha256, parse_status, parse_message,
                       content_text, outline_json, para_map_json, title_extracted,
                       abstract_extracted, scan_coverage_json, citation_parse_issues_json,
                       citation_sync, citation_sync_acked_at, citation_sync_operation_id,
                       reference_list_sync, reference_list_sync_checked_at,
                       reference_list_sync_detail_json, is_current, created_at, updated_at)
SELECT id, project_id, 'main', original_filename, stored_key, mime_type,
       file_ext, file_size, sha256, parse_status, parse_message,
       content_text, NULL, NULL, NULL,
       NULL, NULL, NULL,
       'unknown', NULL, NULL,
       'unknown', NULL,
       NULL, 1, created_at, updated_at
FROM _p22_documents;

-- 2.3 references：document_id 由所属项目唯一文档回填；seq_no 按 id 顺序分配 1..m。
--     2.2 无 title_raw/title_main/title_sub/human_review_status/deleted_at。
INSERT INTO "references" (id, project_id, document_id, seq_no, deleted_at,
                          raw_text, confirmed_text, origin, edited_fields,
                          title_raw, title_main, title_sub, title, authors, venue, year, doi,
                          match_status, human_review_status, confidence, diff_json,
                          source_type, source_name, query_time, created_at, updated_at)
SELECT r.id, r.project_id,
       (SELECT d.id FROM _p22_documents d WHERE d.project_id = r.project_id),
       ROW_NUMBER() OVER (PARTITION BY r.project_id ORDER BY r.id),
       NULL,
       r.raw_text, r.confirmed_text, r.origin, r.edited_fields,
       NULL, NULL, NULL, r.title, r.authors, r.venue, r.year, r.doi,
       r.match_status, 'none', r.confidence, r.diff_json,
       r.source_type, r.source_name, r.query_time, r.created_at, r.updated_at
FROM _p22_references r;

-- 2.4 findings：document_id 回填；status 映射 2.2 工作流 → 2.3 五态；
--     快照按 15.3：唯一命中才建立 reference_id，否则 [] + snapshot_incomplete=1。
INSERT INTO findings (id, project_id, document_id, finding_type, signal_type, reason_code,
                      section_title, paragraph_index, char_start, char_end, quote,
                      locations_json, ref_snapshots_json, snapshot_incomplete,
                      trigger_reason, detection_source, llm_confidence, status,
                      student_flag, quote_hash, created_at, updated_at)
SELECT f.id, f.project_id,
       (SELECT d.id FROM _p22_documents d WHERE d.project_id = f.project_id),
       f.finding_type, f.signal_type, NULL,
       f.section_title, f.paragraph_index, f.char_start, f.char_end, f.quote,
       NULL,
       CASE
           WHEN f.ref_seq_snapshot IS NULL THEN '[]'
           WHEN (SELECT COUNT(*) FROM "references" r
                 WHERE r.document_id = (SELECT d.id FROM _p22_documents d WHERE d.project_id = f.project_id)
                   AND r.seq_no = f.ref_seq_snapshot) = 1
           THEN (SELECT json_array(json_object(
                        'reference_id', r.id,
                        'seq_no', r.seq_no,
                        'title', r.title,
                        'document_id', r.document_id,
                        'location', json_object(
                            'paragraph_index', f.paragraph_index,
                            'char_start', f.char_start,
                            'char_end', f.char_end)))
                 FROM "references" r
                 WHERE r.document_id = (SELECT d.id FROM _p22_documents d WHERE d.project_id = f.project_id)
                   AND r.seq_no = f.ref_seq_snapshot
                 LIMIT 1)
           ELSE '[]'
       END,
       CASE
           WHEN f.ref_seq_snapshot IS NULL THEN 0
           WHEN (SELECT COUNT(*) FROM "references" r
                 WHERE r.document_id = (SELECT d.id FROM _p22_documents d WHERE d.project_id = f.project_id)
                   AND r.seq_no = f.ref_seq_snapshot) = 1 THEN 0
           ELSE 1
       END,
       f.trigger_reason, f.detection_source, f.llm_confidence,
       CASE f.status
           WHEN 'pending' THEN 'open'
           WHEN 'student_explained' THEN 'student_submitted'
           WHEN 'teacher_confirmed' THEN 'closed_confirmed'
           WHEN 'teacher_cleared' THEN 'closed_cleared'
           WHEN 'teacher_need_more' THEN 'awaiting_supplement'
           ELSE 'open'
       END,
       f.student_flag, f.quote_hash, f.created_at, f.updated_at
FROM _p22_findings f;

-- 2.5 reviews：action_type 映射；round_no 按 (finding, role, action) 的 created_at, id 编号；
--     2.3 审计表要求 updated_at = created_at。
INSERT INTO reviews (id, project_id, finding_id, role, action_type, round_no,
                     statement, conclusion, reason, operator_label,
                     idempotency_key, payload_hash, created_at, updated_at)
SELECT r.id, r.project_id, r.finding_id, r.role,
       CASE r.action_type
           WHEN 'student_statement' THEN 'student_submission'
           WHEN 'teacher_review' THEN 'teacher_decision'
       END AS mapped_action,
       ROW_NUMBER() OVER (
           PARTITION BY r.finding_id, r.role,
                        CASE r.action_type
                            WHEN 'student_statement' THEN 'student_submission'
                            WHEN 'teacher_review' THEN 'teacher_decision'
                        END
           ORDER BY r.created_at, r.id
       ),
       r.statement, r.conclusion, r.reason, r.operator_label,
       NULL, NULL, r.created_at, r.created_at
FROM _p22_reviews r;

-- 2.6 attachments：列结构一致，直接搬迁
INSERT INTO attachments (id, project_id, finding_id, review_id, original_filename,
                         stored_key, mime_type, file_ext, file_size, sha256,
                         uploaded_by_role, created_at, updated_at)
SELECT id, project_id, finding_id, review_id, original_filename,
       stored_key, mime_type, file_ext, file_size, sha256,
       uploaded_by_role, created_at, updated_at
FROM _p22_attachments;

-- 2.7 verification_records：2.2 无 query_kind/query_hash/batch_id；
--     query_kind 统一 'bibliographic_search'（不臆造 DOI 查询）；
--     query_hash 用 legacy 值避免与真实缓存键冲突；
--     2.2 response_summary_json 在 2.3 无同名列，暂映射到 best_candidate_json（有损，见 ADR-012）。
INSERT INTO verification_records (id, reference_id, batch_id, source_type, source_name,
                                  query_kind, query_status, match_status, query_hash,
                                  query_value, query_time, http_status, latency_ms,
                                  candidates_json, best_candidate_json, diff_json,
                                  error_code, error_message, created_at, updated_at)
SELECT id, reference_id, NULL, source_type, source_name,
       'bibliographic_search', query_status, match_status,
       'legacy-2200:' || id || ':' || source_name || ':' || query_time,
       NULL, query_time, NULL, NULL,
       candidates_json, response_summary_json, diff_json,
       NULL, NULL, created_at, updated_at
FROM _p22_verification_records;

-- 2.8 初次编号留痕（PDR 5.10 initial：old_seq=NULL，new_seq=分配编号）
INSERT INTO reference_number_changes (operation_id, document_id, reference_id,
                                      old_seq, new_seq, reason, actor_role, changed_at)
SELECT 'migrate-2200-' || project_id, document_id, id,
       NULL, seq_no, 'initial', 'system',
       strftime('%Y-%m-%dT%H:%M:%fZ','now')
FROM "references";

-- 2.9 2.2 无人工确认旧字段 ⇒ reference_confirmations 保持 0 条（不伪造历史）
--     2.2 无批次/报告快照/投影修复 ⇒ 对应表保持空。

-- ================================================================ 3. 删除旧表
DROP TABLE _p22_attachments;
DROP TABLE _p22_reviews;
DROP TABLE _p22_findings;
DROP TABLE _p22_verification_records;
DROP TABLE _p22_references;
DROP TABLE _p22_documents;
DROP TABLE _p22_projects;

-- ================================================================ 4. 索引（2300）
CREATE INDEX idx_projects_demo ON projects(is_demo, status);

CREATE UNIQUE INDEX ux_documents_current_main
    ON documents(project_id) WHERE role = 'main' AND is_current = 1;
CREATE INDEX idx_documents_project ON documents(project_id);
CREATE INDEX idx_documents_sha256 ON documents(sha256);

CREATE UNIQUE INDEX ux_refs_seq_active
    ON "references"(document_id, seq_no)
    WHERE deleted_at IS NULL AND seq_no IS NOT NULL;
CREATE INDEX ix_refs_doc_active
    ON "references"(document_id, seq_no)
    WHERE deleted_at IS NULL;
CREATE INDEX idx_refs_doi ON "references"(doi);

CREATE UNIQUE INDEX ux_findings_dedup
    ON findings(project_id, paragraph_index, signal_type, quote_hash);
CREATE INDEX idx_findings_project_status ON findings(project_id, status);
CREATE INDEX idx_findings_document ON findings(document_id);

CREATE UNIQUE INDEX ux_reviews_round_action
    ON reviews(finding_id, role, action_type, round_no)
    WHERE action_type IN ('student_submission', 'teacher_decision');
CREATE UNIQUE INDEX ux_reviews_idem
    ON reviews(idempotency_key) WHERE idempotency_key IS NOT NULL;

CREATE INDEX idx_attachments_sha256 ON attachments(sha256);

CREATE INDEX idx_vr_ref_time ON verification_records(reference_id, query_time DESC);
CREATE INDEX idx_vr_cache ON verification_records(source_name, query_kind, query_hash, query_time DESC);
CREATE INDEX idx_vr_batch ON verification_records(batch_id);

CREATE INDEX idx_rnc_op ON reference_number_changes(operation_id);
CREATE INDEX idx_rc_ref_time ON reference_confirmations(reference_id, confirmed_at DESC);
CREATE INDEX idx_rc_doc ON reference_confirmations(document_id);

-- ================================================================ 5. 触发器（2300）

CREATE TRIGGER trg_documents_immutable
BEFORE UPDATE OF sha256, content_text ON documents
WHEN OLD.sha256 IS NOT NEW.sha256 OR OLD.content_text IS NOT NEW.content_text
BEGIN
    SELECT RAISE(ABORT, 'immutable document content');
END;

-- 2300 版：尚无 renumber_guard，有效行必须同时有 document_id 与 seq_no。
CREATE TRIGGER trg_refs_valid_required_insert
BEFORE INSERT ON "references"
WHEN NEW.deleted_at IS NULL AND (NEW.document_id IS NULL OR NEW.seq_no IS NULL)
BEGIN
    SELECT RAISE(ABORT, 'active reference requires document_id and seq_no');
END;

CREATE TRIGGER trg_refs_valid_required_update
BEFORE UPDATE ON "references"
WHEN NEW.deleted_at IS NULL AND (NEW.document_id IS NULL OR NEW.seq_no IS NULL)
BEGIN
    SELECT RAISE(ABORT, 'active reference requires document_id and seq_no');
END;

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
