# PaperProof 2.3 字段与结构变更清单（SCHEMA_CHANGES）

> 基线：PaperProof 2.2 数据模型（6 张核心表 + `verification_records`）
> 目标：12 张物理表（9 张核心 + 4 张 2.3 新增，其中 2 张重叠 + 1 张辅助表）
> 状态：**设计，未落库、未执行迁移**

> **文档状态更新（2026-12-22 追加，不改写下方 2.3 设计原文）**：第 1–11 节描述的是 **2.2 → 2.3 的设计状态**（基线 `user_version=2301`），**不代表当前代码/正式库的版本状态**。当前代码 `database/db.py::SCHEMA_VERSION = 2304`，并已提供 2302/2303/2304 三个增量迁移；**正式数据库仍为 2301，尚未执行任何迁移**（见 `PaperProof_2.3_OPEN_ISSUES.md` O17）。版本增量与逐项核对见第 12 节。

## 1. 表级变更总览

| 表 | 2.2 状态 | 2.3 状态 | 说明 |
|---|---|---|---|
| `projects` | 存在 | 保留 | 报告三字段废止（本设计未引入，取代者为 `report_snapshots`） |
| `documents` | 存在 | 修改 | 删除 `next_seq_no`；新增同步状态、覆盖声明、不可变约束 |
| `"references"` | 存在 | 修改 | 新增 `document_id`、`deleted_at`、`human_review_status`、标题三段 |
| `findings` | 存在 | 修改 | 新增 `document_id`、`ref_snapshots_json`、`locations_json`；废止 `ref_seq_snapshot` |
| `reviews` | 存在 | 修改 | 新增 `round_no`、`idempotency_key`、`payload_hash`；`action_type` 枚举变更 |
| `attachments` | 存在 | 保留 | 关联语义明确化（无字段变化） |
| `verification_records` | 存在 | 修改 | 新增 `batch_id`、`query_status`、`match_status` |
| `verification_batches` | 不存在 | **新增** | 核验批次 |
| `report_snapshots` | 不存在 | **新增** | 报告快照 |
| `reference_number_changes` | 不存在 | **新增** | 编号变更审计 |
| `reference_confirmations` | 不存在 | **新增** | 人工确认审计 |
| `projection_repairs` | 不存在 | **新增（辅助）** | 投影修复留痕 |
| `reset_guard` | 不存在 | **新增（辅助）** | Demo 重置受控标记 |

> 注：`projects` 的 `report_generated_at / report_snapshot_path / report_content_hash` 为上一轮设计草案字段，**未进入 2.2 正式结构**；2.3 明确以 `report_snapshots` 取代，如代码库已存在这三列，按"删除字段"处理。

## 2. 新增字段

| 表 | 字段 | 类型 | 可空 | 默认 | 约束/索引 | 用途 |
|---|---|---|---|---|---|---|
| documents | scan_coverage_json | TEXT | 是 | NULL | — | 已扫/未覆盖区域 |
| documents | citation_parse_issues_json | TEXT | 是 | NULL | — | 解析异常（含位置） |
| documents | citation_sync | TEXT | 否 | 'unknown' | CHECK 三态 | 正文映射一致性 |
| documents | citation_sync_acked_at | TEXT | 是 | NULL | — | 阅知时间 |
| documents | citation_sync_operation_id | TEXT | 是 | NULL | — | 关联重排批次 |
| documents | reference_list_sync | TEXT | 否 | 'unknown' | CHECK 三态 | 章节一致性 |
| documents | reference_list_sync_checked_at | TEXT | 是 | NULL | — | 最近检查时间 |
| documents | reference_list_sync_detail_json | TEXT | 是 | NULL | — | 四类差异清单 |
| "references" | document_id | INTEGER | 否（迁移后） | — | FK documents | 版本归属 |
| "references" | deleted_at | TEXT | 是 | NULL | 参与部分索引 | 软删除 |
| "references" | title_raw / title_main / title_sub | TEXT | 是 | NULL | — | 标题三段（副标题判定） |
| "references" | human_review_status | TEXT | 否 | 'none' | CHECK 四值 | 人工当前投影 |
| findings | document_id | INTEGER | 否 | — | FK documents | 版本归属 |
| findings | ref_snapshots_json | TEXT | 否 | '[]' | — | 结构化引用快照数组 |
| findings | snapshot_incomplete | INTEGER | 否 | 0 | CHECK(0,1) | 快照不完整标记 |
| findings | locations_json | TEXT | 是 | NULL | — | 多位置数组 |
| findings | reason_code | TEXT | 是 | NULL | — | 细分原因 |
| reviews | round_no | INTEGER | 否 | 1 | 参与唯一索引 | 轮次 |
| reviews | idempotency_key | TEXT | 是 | NULL | 部分唯一索引 | 幂等 |
| reviews | payload_hash | TEXT | 是 | NULL | — | 幂等键组成 |
| verification_records | batch_id | INTEGER | 是 | NULL | FK batches | 批次归属 |
| verification_records | query_status | TEXT | 否 | 'success' | CHECK 五值 | 查询结果 |
| verification_records | match_status | TEXT | 是 | NULL | CHECK 四值 | 单源匹配 |

## 3. 新增表

### 3.1 `reference_number_changes`

| 字段 | 类型 | 可空 | 默认 | 约束/索引 |
|---|---|---|---|---|
| id | INTEGER | 否 | — | PK |
| operation_id | TEXT | 否 | — | 索引 `idx_rnc_op` |
| document_id | INTEGER | 否 | — | FK documents CASCADE |
| reference_id | INTEGER | 否 | — | FK `"references"` CASCADE |
| old_seq | INTEGER | 是 | NULL | — |
| new_seq | INTEGER | 是 | NULL | — |
| reason | TEXT | 否 | — | CHECK 六值 |
| actor_role | TEXT | 否 | — | CHECK 三值 |
| detail_json | TEXT | 是 | NULL | — |
| changed_at | TEXT | 否 | — | — |
| created_at / updated_at | TEXT | 否 | — | `updated_at=created_at`，禁改 |

### 3.2 `reference_confirmations`

| 字段 | 类型 | 可空 | 默认 | 约束/索引 |
|---|---|---|---|---|
| id | INTEGER | 否 | — | PK AUTOINCREMENT |
| reference_id | INTEGER | 否 | — | FK `"references"` **RESTRICT** |
| document_id | INTEGER | 否 | — | FK documents **RESTRICT** |
| previous_status | TEXT | 是 | NULL | CHECK 三值或 NULL |
| confirmed_status | TEXT | 否 | — | CHECK 三值 |
| confirmed_by_role | TEXT | 否 | — | CHECK 两值 |
| confirmed_by_user_id | TEXT | 是 | NULL | 仅 authenticated |
| confirmed_by_label | TEXT | 否 | — | — |
| actor_mode | TEXT | 否 | 'demo' | CHECK 两值 |
| confirmed_at | TEXT | 否 | — | — |
| reason | TEXT | 否 | — | 应用校验 ≥10 字符 |
| created_at / updated_at | TEXT | 否 | — | `updated_at=created_at`，禁改 |

索引：`idx_rc_ref_time(reference_id, confirmed_at DESC)`、`idx_rc_doc(document_id)`。

### 3.3 `verification_batches`

字段：`id`、`project_id`(FK CASCADE)、`document_id`(FK)、`batch_status`(CHECK 六值)、`total_refs`、`done_refs`、`failed_refs`、`unresolved_failures`、`error_summary_json`、`is_current`、`started_at`、`completed_at`、`created_at`、`updated_at`。

### 3.4 `report_snapshots`

字段：`id`、`project_id`(FK **RESTRICT**)、`document_id`(FK **RESTRICT**)、`verification_batch_id`(FK **RESTRICT**)、`report_status`(CHECK draft/final)、`generated_at`、`snapshot_path`(UNIQUE)、`sha256`、`document_version`、`review_event_watermark`、`ref_state_json`、`citation_sync_snapshot`、`reference_list_sync_snapshot`、`created_at`、`updated_at`。

### 3.5 辅助表

| 表 | 字段 | 说明 |
|---|---|---|
| `projection_repairs` | id、finding_id(FK CASCADE)、before_status、after_status、repaired_at、reason、created_at、updated_at | 修复留痕，追加式 |
| `reset_guard` | id(=1)、is_resetting、project_id、token | 受控重置标记，单行 |

## 4. 删除字段

| 表 | 字段 | 原因 | 迁移动作 |
|---|---|---|---|
| documents | next_seq_no | 与"编号重排为 1..m"直接冲突 | `DROP COLUMN`（≥3.35）或表重建 |
| "references" | manual_decision | 只存最新，不满足审计 | 先迁移数据到 `reference_confirmations`，再删除 |
| "references" | manual_decision_by | 同上 | 同上 |
| "references" | manual_decision_at | 同上 | 同上 |
| "references" | manual_decision_basis | 同上 | 同上 |
| findings | ref_seq_snapshot | 单字段无法承载多引用与稳定身份 | 转换为 `ref_snapshots_json` 后删除 |
| projects | report_generated_at / report_snapshot_path / report_content_hash | 被 `report_snapshots` 取代 | 若存在则删除 |

## 5. 修改字段

| 表 | 字段 | 2.2 语义 | 2.3 语义 |
|---|---|---|---|
| reviews | action_type | （原为自由记录） | 固定 `student_submission` / `teacher_decision` |
| "references" | match_status | 最新核验状态 | **仅机器**综合结果，新增 `unverified` |
| verification_records | — | 无状态区分 | 拆为 `query_status` + `match_status` |
| documents | sha256 / content_text | 可写 | 创建后不可变（触发器） |

## 6. 外键策略汇总

| 子表.字段 | 父表 | 删除策略 | 理由 |
|---|---|---|---|
| documents.project_id | projects | CASCADE | 项目删除即清理 |
| "references".project_id | projects | CASCADE | 同上 |
| "references".document_id | documents | CASCADE | 版本删除即清理 |
| findings.project_id / document_id | projects / documents | CASCADE | 同上 |
| reviews.finding_id | findings | CASCADE | 同上 |
| attachments.finding_id | findings | CASCADE | 同上 |
| attachments.review_id | reviews | SET NULL | 保留附件 |
| verification_records.reference_id | "references" | CASCADE | 同上 |
| verification_records.batch_id | verification_batches | SET NULL | 保留查询历史 |
| report_snapshots.project_id / document_id / verification_batch_id | 对应表 | **RESTRICT** | 保护历史报告 |
| reference_confirmations.reference_id / document_id | "references" / documents | **RESTRICT** | 保护审计 |
| reference_number_changes.document_id / reference_id | documents / "references" | CASCADE | 随数据清理（Demo 重置） |
| projection_repairs.finding_id | findings | CASCADE | 同上 |

## 7. 索引与唯一约束

```sql
CREATE UNIQUE INDEX ux_documents_current_main
  ON documents(project_id) WHERE role='main' AND is_current=1;

CREATE UNIQUE INDEX ux_refs_seq_active
  ON "references"(document_id, seq_no)
  WHERE deleted_at IS NULL AND seq_no IS NOT NULL;
CREATE INDEX ix_refs_doc_active ON "references"(document_id, seq_no)
  WHERE deleted_at IS NULL;

CREATE UNIQUE INDEX ux_findings_dedup
  ON findings(project_id, paragraph_index, signal_type, quote_hash);

CREATE UNIQUE INDEX ux_reviews_round_action
  ON reviews(finding_id, role, action_type, round_no)
  WHERE action_type IN ('student_submission','teacher_decision');
CREATE UNIQUE INDEX ux_reviews_idem
  ON reviews(idempotency_key) WHERE idempotency_key IS NOT NULL;

CREATE INDEX idx_vr_ref_time ON verification_records(reference_id, query_time DESC);
CREATE INDEX idx_vr_cache ON verification_records(source_name, query_kind, query_hash, query_time DESC);
CREATE INDEX idx_vr_batch ON verification_records(batch_id);

CREATE INDEX idx_rnc_op ON reference_number_changes(operation_id);
CREATE INDEX idx_rc_ref_time ON reference_confirmations(reference_id, confirmed_at DESC);
```

## 8. 触发器

| 触发器 | 表 | 作用 |
|---|---|---|
| `trg_documents_immutable` | documents | 禁止修改 `sha256`、`content_text` |
| `trg_refs_valid_required`（INSERT/UPDATE） | "references" | 有效记录必须有 `document_id` 与 `seq_no` |
| `trg_reviews_no_update` / `trg_reviews_no_delete` | reviews | 追加式保护（DELETE 受 `reset_guard` 例外） |
| `trg_rc_no_update` / `trg_rc_no_delete` | reference_confirmations | 同上 |
| `trg_rnc_no_update` / `trg_rnc_no_delete` | reference_number_changes | 同上 |
| `trg_pr_no_update` / `trg_pr_no_delete` | projection_repairs | 同上 |
| `trg_rs_no_update` | report_snapshots | 禁止修改快照行 |
| `trg_*_updated_at` | 普通可更新表 | `AFTER UPDATE` 刷新 `updated_at`（**不得**用于审计表） |

## 9. 迁移规则

1. 备份 → 2. 盘点 → 3. 加列（可空/带默认）→ 4. 停写旧字段 → 5. 建新表 → 6. 回填 `references.document_id` → 7. 回填 `findings.document_id` → 8. 转换快照数组 → 9. 迁移旧人工确认（仅一条）→ 10. 建索引 → 11. 建触发器 → 12. 删 `next_seq_no` → 13. 删旧四字段 → 14. 一致性检查 → 15. 写 `schema_version=2.3`。

**顺序要点**：必须先回填再建触发器，否则 `trg_refs_valid_required` 会阻断回填；索引在回填后创建以避免唯一冲突。

**回填限制**：仅当 project 的主文档唯一（`COUNT(role='main' AND is_current=1)=1`）时自动回填；否则停止自动迁移并输出人工清单。**不得**把所有旧 references 绑到任意最新 document。

**快照转换**：按 `findings.document_id` + `seq_no` 匹配有效 reference；多条匹配置 `[]` 并标 `snapshot_incomplete`；reference 不存在则 `reference_id=NULL` 并标不完整；**绝不编造**。

**旧人工确认**：只还原一条，`reason` 前缀 `[迁移恢复]`，并在报告标注"迁移前仅保存最新一次人工确认状态，完整历史无法还原"。

## 10. 废弃字段与代码依赖清理

| 对象 | 清理项 | 验证方式 |
|---|---|---|
| `documents.next_seq_no` | 字段、索引、触发器、查询、DTO、文档 | `PRAGMA table_info(documents)` 无该列；全库检索 0 命中 |
| `manual_decision*` 四字段 | 字段、读写代码、报告取数逻辑 | 同上 |
| `findings.ref_seq_snapshot` | 字段、报告取数 | 同上 |
| `projects` 报告三字段 | 字段、报告服务 | 同上 |
| "恢复 = MAX+1" | 服务函数 | 代码评审 + A 组测试 |
| "追加触发重排" | 服务分支 | 6-1 测试 |
| "相似度判一致" | matcher 分支 | 匹配组测试 |

## 11. 迁移后必查项

```sql
PRAGMA table_info(documents);            -- 无 next_seq_no
PRAGMA foreign_key_check;                -- 空
SELECT COUNT(*) FROM "references" WHERE deleted_at IS NULL AND document_id IS NULL;  -- 0
SELECT COUNT(*) FROM findings WHERE document_id IS NULL;                              -- 0
SELECT document_id, seq_no, COUNT(*) FROM "references"
 WHERE deleted_at IS NULL GROUP BY document_id, seq_no HAVING COUNT(*)>1;             -- 空
SELECT COUNT(*) FROM reference_confirmations WHERE reason LIKE '[迁移恢复]%';          -- ≤ 有效文献数
```

编号连续性（每个 document）：

```sql
SELECT document_id, MIN(seq_no), MAX(seq_no), COUNT(*)
FROM "references" WHERE deleted_at IS NULL GROUP BY document_id
HAVING MIN(seq_no) <> 1 OR MAX(seq_no) <> COUNT(*);
-- 期望空
```

## 12. 版本增量变更历史（2301 → 2304）

> **事实依据**：`database/schema.sql`（当前）与 `database/migrations/0002_2301_to_2302.sql`、`0003_2302_to_2303.sql`、`0004_2303_to_2304.sql`、`rollback/0004_2304_to_2303_rollback.sql`。
> **版本口径**：代码期望 `SCHEMA_VERSION = 2304`（`database/db.py`）；**正式数据库实测 `user_version = 2301`，未执行迁移**。以下"正式库已应用"一律以实测为准。

### 12.1 2301（基线）

| 项 | 内容 |
|---|---|
| 前置版本 | 无（初始提交 `de58486` 的 `database/schema.sql`） |
| 变更内容 | 2.3 全量结构：12 张表（含 `report_snapshots` 15 列、`verification_records` 拆分 `query_status`/`match_status`、`reviews` 追加式审计、`documents` 两种同步状态与不可变触发器、`renumber_guard`） |
| 对应 Migration | 无（建库由 `scripts/init_db.py` 执行） |
| 相关 ADR | ADR-008 / 009 / 010 / 011 / 012 |
| 测试依据 | `tests/test_schema.py`、`tests/test_migrations.py` |
| 代码已实现 | 是 |
| 正式库已应用 | **是**（实测 `user_version=2301`；`report_snapshots` 15 列 + 唯一索引 + 2 个触发器，行数 0） |
| 触发器/索引 | `trg_documents_immutable`、`trg_refs_valid_required_*`、`trg_reviews_no_update/delete`、`trg_rs_no_update/delete`；`ux_findings_dedup` 此时**不含** `document_id` |

### 12.2 2302（阶段二 P1：正文引用检查诊断字段）

| 项 | 内容 |
|---|---|
| 变更版本 / 前置版本 | **2302** / 2301 |
| 变更内容 | `documents` 新增 `citation_sync_detail_json TEXT`（可空、无默认）、`citation_sync_checked_at TEXT`（可空、无默认）；**不改行、不建表** |
| 对应 Migration | `0002_2301_to_2302.sql`（仅 `ALTER TABLE ... ADD COLUMN`） |
| 相关 ADR | ADR-014（P1 引用同步）、ADR-015（语义冻结） |
| 测试依据 | `tests/test_migration_2200.py`（链式迁移）、`tests/test_migrations.py`、`tests/test_citation_sync.py`、`tests/test_app_sync_page.py` |
| 代码已实现 | 是（`sync_service` 写入诊断、页面展示） |
| 正式库已应用 | **否**（仍 2301，上述两列在正式库中**不存在**） |
| 触发器/索引/约束 | 无变化 |

### 12.3 2303（0.4 Phase 1：Finding 身份含版本身份）

| 项 | 内容 |
|---|---|
| 变更版本 / 前置版本 | **2303** / 2302 |
| 变更内容 | 重建去重索引：`DROP INDEX ux_findings_dedup` → `CREATE UNIQUE INDEX ux_findings_dedup ON findings(project_id, document_id, paragraph_index, signal_type, quote_hash)`（新增 `document_id` 维度） |
| 对应 Migration | `0003_2302_to_2303.sql` |
| 相关 ADR | ADR-020 / ADR-021（Finding 身份与版本归属，草案） |
| 测试依据 | `tests/test_migration_2302.py`（2302→2303 数据保留、幂等、失败回滚）、`tests/test_finding.py` |
| 代码已实现 | 是 |
| 正式库已应用 | **否**（正式库仍为 2301 的旧索引形状） |
| 触发约束 | 无变化；新索引比旧索引更宽松（旧约束下合法的数据在新索引下仍合法），故不存在回填冲突 |

### 12.4 2304（0.4 Phase 2A：教师结论指向具体学生回应）

| 项 | 内容 |
|---|---|
| 变更版本 / 前置版本 | **2304** / 2303 |
| 变更内容 | `reviews` 新增 `in_response_to_review_id INTEGER REFERENCES reviews(id)`（**可空**，历史行 NULL 兼容）；新增部分索引 `idx_reviews_in_response ON reviews(in_response_to_review_id) WHERE in_response_to_review_id IS NOT NULL` |
| 对应 Migration | `0004_2303_to_2304.sql`；回滚 `rollback/0004_2304_to_2303_rollback.sql`（先 `DROP INDEX` 再 `DROP COLUMN`，需 SQLite ≥ 3.35） |
| 相关 ADR | ADR-022（状态机与教师复核）、ADR-023（回应/附件/审计关联） |
| 测试依据 | `tests/test_migration_2303.py`（加列/索引、幂等、失败回滚、回滚无残留、回滚后再升级）、`tests/test_review_flow.py`、`tests/test_review_repo.py`、`tests/test_report_service.py`（报告呈现该指向） |
| 代码已实现 | 是（`review_service` 在同一写事务内校验被指向回应属于同一 Finding 且角色为学生；报告只读展示） |
| 正式库已应用 | **否**（仍 2301） |
| 约束强度说明 | 该列为**可空外键**，`NOT NULL` 仅由服务层对 `teacher_decision` 强制，**不是** CHECK 约束；库层不阻止历史/异常数据为 NULL |

### 12.5 实际结构一致性核对（schema.sql vs 三个迁移）

| 核对项 | 实际 `schema.sql` | 迁移累积结果 | 结论 |
|---|---|---|---|
| `documents.citation_sync_detail_json` / `citation_sync_checked_at` | 存在 | 0002 引入 | 一致 |
| `ux_findings_dedup(project_id, document_id, paragraph_index, signal_type, quote_hash)` | 含 `document_id` | 0003 重建 | 一致 |
| `reviews.in_response_to_review_id` + `idx_reviews_in_response`（部分索引） | 存在 | 0004 引入 | 一致 |
| 触发器集合 | `trg_rs_no_update/delete`、`trg_reviews_no_update/delete`、`trg_documents_immutable` 等 | 三个迁移均未新增/修改触发器 | 一致（无触发器增量） |
| `git diff HEAD -- database/schema.sql` | **+9 / −1**（`documents` +2、`findings` 索引 1 行改写、`reviews` +3） | 与 12.2–12.4 三处逐一对应 | **无漂移** |

> 注意：本文第 7 节的索引清单是 **2301 基线**（`ux_findings_dedup` 不含 `document_id`、无 `idx_reviews_in_response`）。为保留决策历史，**原文未改写**，当前结构以 12.3 / 12.4 / 12.5 为准。
> **2302–2304 均未在正式库执行**；迁移须按 O17 单独审批，按 2301→2302→2303→2304 顺序执行并保留回滚点。
