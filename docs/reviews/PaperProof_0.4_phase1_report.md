# PaperProof 0.4 · Phase 1 交付报告（Finding 身份、生成与幂等）

- **状态：** Phase 1 已完成并自测通过，**停下，不进入 Phase 2**。
- **范围：** Finding 身份/`finding_key`、`quote_hash` 计算规范、`ref_snapshots_json` 结构、新去重索引 migration、创建/查询/幂等。
- **边界：** 未实现「扫描 DOCX 识别三种 signal_type」的 detection 层；未做 reviews/attachments（Phase 2）；未做报告（Phase 3）。未连正式库、未做 git 操作。

---

## 1. 实施前检查结论（有边界，不重开全面审计）

1. **Finding 索引/document_id**：`document_id = documents.id`（`INTEGER PRIMARY KEY`），不同文档版本经 `demote_current_main` + `insert_document` 产生新行、新 id，且 `documents.sha256/content_text` 由不可变触发器保护 ⇒ 版本独立且不可覆盖。新索引五个字段（`project_id/document_id/paragraph_index/signal_type/quote_hash`）在 `findings` 中**全部 NOT NULL**，无 NULL 语义问题。历史 `document_id` 由 schema NOT NULL 保证完整。旧数据不丢失：旧索引比新索引更严格，已满足旧索引的数据必然满足新索引，重建**不会**触发唯一冲突。
2. **reviews/attachments**：`in_response_to_review_id` 与 `attachments.review_id` 复用属 Phase 2；schema 已确认 `attachments.review_id → reviews(id) ON DELETE SET NULL` 可把附件挂到具体回应，无需新增字段。Phase 1 不触碰。
3. **报告字段**：`report_snapshots.document_version` 生产代码**零赋值**（仅测试夹具写入 `'v1'`），无既有语义冲突；复用为 `documents.sha256` 安全。属 Phase 3。
4. **迁移安全**：仅重建索引、不改行；`0003` 在单一事务执行、失败整体回滚。旧库副本用**构造 fixture**（非复制主库）在 `tmp_path` 验证 `integrity_check=ok` 与 `foreign_key_check` 为空。

## 2. 数据库变更与 migration 说明

- `SCHEMA_VERSION`：`2302 → 2303`。
- 变更：`ux_findings_dedup` 由 `(project_id, paragraph_index, signal_type, quote_hash)` 改为 `(project_id, document_id, paragraph_index, signal_type, quote_hash)`。
- migration 文件：`database/migrations/0003_2302_to_2303.sql`（DROP 旧索引 + CREATE 新索引，无数据改动）。
- 新库初始化（`apply_schema`）与旧库升级（migration）最终结构一致；`scripts/init_db.py` 无需改动（`_verify` 不校验索引列）。

## 3. 修改文件清单

**代码（改）**
- `database/schema.sql` — 去重索引纳入 `document_id`。
- `database/db.py` — `SCHEMA_VERSION = 2303`。

**代码（新增）**
- `database/migrations/0003_2302_to_2303.sql`
- `repositories/finding_repo.py` — `insert_finding` / `fetch_finding` / `fetch_by_key` / `list_findings`。
- `services/finding_service.py` — `normalize_quote` / `compute_quote_hash` / `create_finding`（幂等）/ `get_finding` / `list_findings`。

**测试（新增）**
- `tests/test_finding.py`（12 项）
- `tests/test_migration_2302.py`（3 项）

**测试（改，随 SCHEMA_VERSION 升级同步）**
- `tests/test_migration_2200.py` — `test_plan_has_four_continuous_steps`；失败回滚测试补 `0003` 迁移。
- `tests/test_migrations.py` — 版本字面量 `2302 → 2303`；失败回滚测试补 `0003` 迁移。

**文档（superseded/映射，不删除）**
- `docs/decisions/ADR-020/021/022/023-*.DRAFT.md` — 标 `superseded`。
- `docs/reviews/PaperProof_0.4_preflight_audit.md` — 新增 §0.1 新旧编号映射。

## 4. 测试结果

- 新增测试：**15 项**，全部通过。
- 全量回归：**418 passed，2 skipped，0 failed**（Python 3.11.9 / SQLite，隔离临时库，未触碰 `data/paperproof.db`）。

## 5. 关键结果

- **同版本幂等**：`create_finding` 同键二次调用返回既有 Finding（`created=False`，同 id），库中仅 1 行。
- **跨文档版本独立**：同一 project 两个文档版本、相同 `quote` → 两个独立 Finding（旧索引下会被拒绝，新索引下正确成立）。
- **migration 保数据**：2302→2303 后 finding 保留，`integrity_check=ok`、`foreign_key_check` 为空，备份文件名含 `v2302`。
- **migration 失败回滚**：注入失败语句后整体回滚，`user_version` 仍 2302，旧索引未残留删除。
- **校验边界**：非法枚举/空 quote/跨 project/文档不存在 → 各自抛 `FindingError` 子类，不落库。

## 6. 与 PDR 2.3 的一致性检查

- Finding 五态、`status` 默认 `'open'`、`findings.status` 作为投影、`reviews` append-only 事实源——**均未改动**；Phase 1 只创建 `open` Finding。
- 唯一差异：PDR 8.6 字面索引为 `(project_id, paragraph_index, signal_type, quote_hash)`，本次改为加入 `document_id`。此为**已批准的 ADR-021 设计变更**，经 `0003` migration 落地，PDR 原文未改。
- 不生成学术问题 Finding 的边界（解析失败/API 超时走各自错误字段）已在 `finding_service` 文档明确，detection 层遵守。

## 7. 未解决问题

1. **detection 层未实现**：`create_finding` 是生成原语；「扫描 DOCX → 识别 dangling/uncited/no_marker → 调 create_finding」是后续阶段（② 前置）。
2. **`reviews.in_response_to_review_id` 迁移未做**：属 Phase 2 前置。
3. **`report_snapshots.document_version` 复用未落地**：属 Phase 3。

## 8. 下一阶段开工条件

- **Phase 2 可开工**，但需先执行 `reviews.in_response_to_review_id` migration（+`idx_reviews_in_response`），并在其上实现 `review_service`。
- 本 Phase 1 **停下**，不自动进入 Phase 2。
