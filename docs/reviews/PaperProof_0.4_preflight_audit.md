# PaperProof 0.4 预检审计报告（Preflight Audit · 修订版）

- **版本：** 0.4 审计与设计（按已确认决策 D-01~D-05 修订）。**本轮只出文档，不改业务代码、不执行迁移、不连正式库、不动 Git。**
- **依据：** `database/schema.sql`（SCHEMA_VERSION=2302）、`PaperProof_2.3_PDR.md`（第 8/11/13/14 章）、生产代码、`config.py`、既有测试与 `docs/decisions/`、`docs/revisions/` 草案。
- **结论先行：** 0.4 证据链（Finding 生成→学生回应/教师复核→固定报告）依赖的 `findings`/`reviews`/`attachments`/`report_snapshots` 四表**已建好且追加式约束齐全，但生产代码零写入**，按「未实现业务链路」处理。**必须迁移 2 项**（§3）：① `reviews.in_response_to_review_id`；② `findings` 去重索引纳入 `document_id`。A′/fp1 非 0.4 前置（§4）。

---

## 0. 交付与编号（D-01 已确认，本轮落地）

| 项 | 实际值 | 说明 |
|---|---|---|
| ADR 目录 | `docs/decisions/` | 无 `docs/adr/`，按实际目录落盘。 |
| 已批准 ADR | ADR-008~015 | 冻结。 |
| 既有草案 | ADR-016、ADR-017（多份）、ADR-018、ADR-019 | 待批准。 |
| **ADR-020** | **保留给 D2 `schema-2400-content-confirmation`** | 不复用、不覆盖。 |
| **0.4 四份草案（新）** | **ADR-021~024** | ADR-021 Finding 身份/版本；ADR-022 状态机/教师复核；ADR-023 学生回应/附件/审计；ADR-024 报告快照。 |
| 旧文件处置 | 上一轮 `ADR-020~023` 四份草案**保留原文件不删不改名**，仅在开头加「编号让渡说明」 | 内容已迁至 ADR-021~024，旧文件**待用户决定归档或删除**（见 §10 D-06）。 |
| 文件命名 | 沿用仓库既有 `*.DRAFT.md` + 「草案」状态标注 | 与用户给定「不带 .DRAFT」名称的差异已在本节说明。 |

### 0.1 新旧编号映射（superseded，归档保留、不删除）

| 旧编号（superseded） | 主题 | 新编号 | 新文件 |
|---|---|---|---|
| ADR-020 | Finding 身份、证据与文档版本归属 | ADR-021 | `ADR-021-finding-identity-and-versioning.DRAFT.md` |
| ADR-021 | Finding 状态机与教师复核状态 | ADR-022 | `ADR-022-finding-state-machine-and-teacher-review.DRAFT.md` |
| ADR-022 | 学生回应、附件与审计关联 | ADR-023 | `ADR-023-student-response-attachment-audit.DRAFT.md` |
| ADR-023 | 固定 HTML 证据报告快照 | ADR-024 | `ADR-024-report-snapshot.DRAFT.md` |

> ADR-020 编号归还 D2（`schema-2400-content-confirmation`），不复用、不覆盖。

---

## 1. 术语口径（D-03 已确认，与 PDR/schema 严格一致）

- Finding 五态：`open` / `student_submitted` / `awaiting_supplement` / `closed_cleared` / `closed_confirmed`。
- 教师结论：`cleared` / `confirmed` / `need_more`。
- 映射：`cleared→closed_cleared`、`confirmed→closed_confirmed`、`need_more→awaiting_supplement`；学生再提交→`student_submitted`。
- **禁止**：`closed_accepted` / `closed_valid` / `need supplement`。

---

## 2. Schema 逐表审计（字段/类型/约束/索引/外键/触发器 + 生产读写入口）

> 判定口径：**「Schema 存在」≠「链路已实现」**；`findings`/`reviews`/`attachments`/`report_snapshots` 目前生产零写入，按**未实现业务链路**处理。

### 2.1 `findings`（schema.sql L187-216）

- 字段：`id/project_id/document_id/finding_type/signal_type/reason_code/section_title/paragraph_index/char_start/char_end/quote/locations_json/ref_snapshots_json/snapshot_incomplete/trigger_reason/detection_source/llm_confidence/status/student_flag/quote_hash/created_at/updated_at`。
- 约束：`status` CHECK 五态；`detection_source` CHECK `rule_baseline/llm/manual`；`signal_type` CHECK `dangling_citation/uncited_reference/no_citation_marker`；`finding_type` CHECK `citation_structure/evidence_gap`；`quote/trigger_reason/quote_hash/paragraph_index` NOT NULL。
- 索引：唯一 `ux_findings_dedup(project_id, paragraph_index, signal_type, quote_hash)`（**缺 document_id**）；`idx_findings_project_status`；`idx_findings_document`。
- 外键：`project_id`/`document_id` 均 `ON DELETE CASCADE`。
- 触发器：`updated_at` 自动刷新（普通表）。
- **生产读写：无**（无 `INSERT`/业务 `UPDATE`）。
- **判定：只有 Schema，业务链路未实现。**
- **0.4 结论**：直接复用；**必须迁移 M-1**（去重索引纳入 `document_id`，支撑「不同版本独立」）；`quote_hash`/JSON 结构为**规范缺口**（ADR-021 冻结）。

### 2.2 `reviews`（schema.sql L220-256，PDR 8.7）

- 字段：`id/project_id/finding_id/role/action_type/round_no/statement/conclusion/reason/operator_label/idempotency_key/payload_hash/created_at/updated_at`。
- 约束：`role` CHECK `student/teacher`；`action_type` CHECK `student_submission/teacher_decision`；`conclusion` CHECK `NULL 或 cleared/confirmed/need_more`；`CHECK(updated_at=created_at)`。
- 索引：`ux_reviews_round_action(finding_id,role,action_type,round_no)`（部分）；`ux_reviews_idem(idempotency_key)`（部分）。
- 外键：`project_id`/`finding_id` `ON DELETE CASCADE`。
- 触发器：`trg_reviews_no_update`/`trg_reviews_no_delete`（append-only，Demo 受控重置除外）。
- **生产读写：无。判定：只有 Schema，业务链路未实现。**
- **0.4 结论**：直接复用；**必须迁移 M-2**（新增 `in_response_to_review_id` + 部分索引，教师复核指向具体学生回应版本）。

### 2.3 `attachments`（schema.sql L260-276，PDR 8.8）

- 字段：`id/project_id/finding_id/review_id/original_filename/stored_key/mime_type/file_ext/file_size/sha256/uploaded_by_role/created_at/updated_at`。
- 约束：`stored_key` UNIQUE；`file_size CHECK>0`；`uploaded_by_role` CHECK `student/teacher`。
- 外键：`project_id`/`finding_id` `ON DELETE CASCADE`；`review_id → reviews ON DELETE SET NULL`。
- 索引：`idx_attachments_sha256`。
- 触发器：`updated_at` 自动刷新。
- **生产读写：无。判定：只有 Schema，业务链路未实现。**
- **0.4 结论**：直接复用；`review_id` **已能**把附件挂到具体回应（ADR-023 D-03），**不加字段**；缺 `storage/attachments/` 落盘层（`config.ATTACHMENTS_DIR` 已定义，属代码）。

### 2.4 `report_snapshots`（schema.sql L330-361，PDR 8.13/13.6）

- 字段：`id/project_id/document_id/verification_batch_id/report_status/generated_at/snapshot_path/sha256/document_version/review_event_watermark/ref_state_json/citation_sync_snapshot/reference_list_sync_snapshot/created_at/updated_at`。
- 约束：`report_status` CHECK `draft/final`；`snapshot_path` UNIQUE；`sha256`/`document_version`/`review_event_watermark` NOT NULL；`CHECK(updated_at=created_at)`。
- 外键：`project_id/document_id/verification_batch_id` 均 `ON DELETE RESTRICT`。
- 触发器：`trg_rs_no_update`/`trg_rs_no_delete`（append-only）。
- **生产读写：无。判定：只有 Schema，业务链路未实现。**
- **0.4 结论**：直接复用；`document_id` 存 documents.id，`document_version` 存 `documents.sha256`（内容标识，非版本号，ADR-024 D-03）；报告落 `config.REPORTS_DIR`。

### 2.5 `projection_repairs`（schema.sql L438-465，PDR 13.5）

- 字段：`id/finding_id/before_status/after_status/repaired_at/reason/created_at/updated_at`。
- 约束：`before_status`/`after_status` CHECK 五态；append-only 触发器。
- **生产读写：无。判定：只有 Schema（0.4 状态机实现时接入）。**
- **0.4 结论**：直接复用，不需迁移。

### 2.6 `reference_confirmations`（schema.sql L401-434，PDR 11 D7）

- 字段：`id/reference_id/document_id/previous_status/confirmed_status/confirmed_by_role/confirmed_by_user_id/confirmed_by_label/actor_mode/confirmed_at/reason/created_at/updated_at`。
- 约束：`confirmed_status` CHECK `matched/inconsistent/needs_review`；FK `ON DELETE RESTRICT`；append-only 触发器。
- **生产读写：无。判定：只有 Schema。**
- **0.4 结论：D7 机器结论确认语义，0.4 不用不改**（与内容确认 A′ 是两条事件流，见 §4）。

### 2.7 `human_review_status`（`references` 表列，schema.sql L131-132）

- `NOT NULL DEFAULT 'none' CHECK('none','matched','inconsistent','needs_review')`。
- **生产 UPDATE：无。**
- **0.4 结论：D7 的「当前人工投影」，0.4 不用不改。**

### 2.8 已实现模块（非 0.4 重点）

- `projects`/`documents`/`"references"`/`renumber_guard`/`verification_records`/`verification_batches`/`reference_number_changes`：**已实现且有生产写入 + 测试**，0.4 复用。
- `project_repo.fetch_project_status`（PDR 13.6 聚合）：**已实现且测试通过**，但生产数据源（findings/report）为空，生产恒 `zero_findings`；0.4 接上写入后语义生效。

---

## 3. Migration 汇总（D-02 已确认 + 审计新增）

| # | 表 | 变更 | 类型 | 理由 |
|---|---|---|---|---|
| M-1 | `findings` | 重建 `ux_findings_dedup` 为 `(project_id, document_id, paragraph_index, signal_type, quote_hash)` | 索引 | 支撑「不同版本独立」+「同版本幂等」 |
| M-2 | `reviews` | `ADD COLUMN in_response_to_review_id INTEGER REFERENCES reviews(id)` + `idx_reviews_in_response` 部分索引 | 列 + 索引 | 教师复核指向具体学生回应版本 |

- **CHECK 暂不强制**（D-02）：`role/conclusion` 的 CHECK 待事件语义确定后评估，本轮不加。
- **`attachments` 不加字段**：`review_id` 已能关联具体回应。
- **旧数据兼容**：M-2 新列可空（历史行 NULL）；M-1 重建索引前须先检查是否存在跨 `document_id` 的同键行，若有先处置再重建。
- **事务/回滚/测试**：迁移在单事务内执行，失败回滚；配完整性测试（`integrity_check`/`foreign_key_check`）。
- `report_snapshots` **无需迁移**（复用 `document_version` 存 sha256）。

---

## 4. A′ / fp1 说明（D-04 已确认：非 0.4 前置，可后置或并行）

### 4.1 现状与审批状态

- A′（`references.edited_fields.confirmations` 数组，内容确认追加历史）与 fp1（版本化指纹，前缀 `fp1:`）定义在 `ADR-019`/`Addendum-03`，均**草案、待批准、未实现**。
- 生产代码仍为 v0（`reference_edit_service.fingerprint` 用 `sha256:` 单值，`confirmation_state` 读 `edited_fields.confirmed` 单值）。

### 4.2 与 0.4 无关的功能

- Finding 生成/状态机（写 `findings`/`reviews`）、学生回应/附件/教师复核（写 `reviews`/`attachments`）、固定证据报告（时间线读 `reviews`）——均**不读取** `edited_fields`，与 A′/fp1 **无关**。

### 4.3 未来可能依赖 A′/fp1 的功能

- 「书目内容确认历史可追溯」（谁在何时确认了什么书目内容）——唯一由 A′/fp1 承载，属 0.3 遗留改进，非 0.4 证据链。

### 4.4 如何避免未来集成破坏证据链

- 两条事件流**严格隔离**：内容确认 A 只写 `edited_fields.confirmations`，不得写 `reference_confirmations`/`human_review_status`（D7 语义）；Finding 证据链只写 `findings`/`reviews`/`attachments`/`report_snapshots`。
- 不擅改 ADR-019/Addendum-03 设计与审批记录；未来集成时若某功能确实依赖 A′/fp1，**只处理该功能**，不阻塞整体。

---

## 5. Finding 身份、版本与幂等（设计摘要，详见 ADR-021）

- 身份：`findings.id`；`finding_key = (project_id, document_id, paragraph_index, signal_type, quote_hash)`。
- 归属：`project_id` / `document_id`（版本化 documents 行）；文档版本 = `document_id → documents.sha256`，不另设 `document_version` 列。
- 类型/信号/定位/证据：`finding_type`/`signal_type`/`paragraph_index`+`char_start`/`char_end`+`locations_json`/`quote`+`quote_hash`。
- `quote_hash`：NFC + 空白折叠 + trim 的 SHA-256（不用 NFKC）。
- `ref_snapshots_json`：reference_id/seq_no/title/document_id/location；`snapshot_incomplete` 标注。
- 幂等/版本：同版本重跑→幂等不重复；不同版本**默认独立**，新版本分析**不得覆盖**旧 finding/回应/复核/报告；**跨版本关联暂不实现**。
- 边界：解析失败/API 超时等系统问题**不伪装成学生学术问题**；只针对三种 signal_type 的有限规则，不扩成自动学术不端。

---

## 6. 状态机与事件审计（设计摘要，详见 ADR-022）

- `reviews` = append-only 事实源，`findings.status` = 投影，**同事务**写入。
- 完整转移表、终态（`closed_cleared`/`closed_confirmed` 终态无重开）、重复复核（同轮唯一）、结论修正（新轮次新事件不覆盖）、补材料再复核（`need_more→awaiting_supplement→再提交→再复核`）——详见 ADR-022 D-03/D-04。
- 事务一致：投影更新与 `reviews` 写入同一 SQLite 事务，任一步失败整体回滚；页面不直写状态；`verify_projection()` 只报告、修复走 `projection_repairs` 且不改删事实源；保留并发/重试/真实库保护。

---

## 7. 回应、附件与教师复核数据关系（设计摘要，详见 ADR-023）

- `Finding → 回应 A/B/C → 教师复核 → in_response_to_review_id → 具体回应版本`。
- 每次回应独立保存不覆盖；回应关联 finding + 时间 + 提交者；附件经 `review_id` 挂到具体回应（**复用，不加字段**）；教师复核指向实际审阅的回应版本；结论三值；修正/重作=新事件；补材料后保留全部历史。
- 外键边界：FK 只保证「记录存在」；「被引用记录确为学生回应 / 同 finding / 同 project / 无循环」由**服务层在同事务内校验**（触发器暂不引入），最小方案见 ADR-023 D-04。

---

## 8. 固定 HTML 报告（设计摘要，详见 ADR-024）

- 自包含、固定快照（`review_event_watermark` 截止，打开不读库）；内容含 DOCX 信息、`document_id`+生成时 `document_sha256`、核验来源/时间/结果、Finding 原文证据、历次回应与附件、教师结论与理由、审计时间线、未解决与覆盖范围。
- 安全：用户内容 HTML 转义；不内嵌大附件；SHA-256 只作完整性标识，**不宣传防篡改**。
- 存储：`config.REPORTS_DIR`（`storage/reports/`，相对路径），按项目 ID + 快照标识组织，不写死绝对路径、不用临时目录作正式存储。
- 一致性与失败：成功记录最后写；文件写失败不留「显示成功」记录；临时文件 + 原子重命名 + 失败清理 + 备份恢复。

---

## 9. 实施顺序与端到端验收（详见实施计划）

- 顺序：① Finding 生成/证据规范/身份与幂等 → ② 学生回应、附件、教师复核与审计闭环（内部可拆「回应」「教师复核」，数据关系与闭环须完整）→ ③ 固定 HTML 报告 → ④ Demo 归档重置（可独立评估或并行）。
- 端到端路径（实施阶段执行）：上传 DOCX → 产生 Finding → 回应 A → 回应 B → 教师复核 A → 要求补充 → 回应 C → 教师再复核 → 生成报告 → 重开报告验证历史一致。
- 重点验证：Finding 幂等、多次回应不覆盖、复核准确指向指定回应、附件关联正确、状态转换合法、事件与投影一致、事务失败完整回滚、报告快照与事件范围一致、报告失败不留错误成功记录、重新分析不丢历史。**不得用单测通过或页面可展示代替端到端。**

---

## 10. 需用户批准的决策项

- **D-01（已确认）** 编号：ADR-020 归还 D2，0.4 四份为 ADR-021~024。**已落地。**
- **D-02（已确认）** migration：`reviews.in_response_to_review_id` + 索引；CHECK 暂缓；`attachments.review_id` 复用不加字段。**已落地（另见 M-1 新增项）。**
- **D-03（已确认）** 状态机唯一口径。**已落地。**
- **D-04（已确认）** A′/fp1 非前置。**已落地。**
- **D-05（已确认）** 报告存 `document_id`+生成时 `document_sha256`，`storage/reports/` 组织。**已落地。**
- **D-06（新增，待决）** 旧 ADR-020~023 四份文件（已加「编号让渡说明」）**归档还是删除**。
- **D-07（新增，待决）** M-1（`findings` 去重索引纳入 `document_id`）是否批准——审计新增的第二个迁移项，非本轮已确认范围。
- **D-08（新增，待决）** `document_version` 复用为「内容标识 SHA-256」或新增 `document_sha256` 列。

---

## 11. 风险与边界提示

1. 「表已存在 + 测试通过 + 页面可展示」都不等于「业务闭环已实现」——四张目标表生产零写入。
2. `project_repo.fetch_project_status` 逻辑已实现但生产数据源为空，恒显 `zero_findings`。
3. 0.3 的 `confirm_reference`（内容确认）与 PDR 11.2 的 `confirm_reference`（机器结论确认 D7）**同名不同语义**，0.4 不得用后者语义写 `reference_confirmations`。
4. Demo 角色切换（`app.py:36`）不代表真实认证，0.4 沿用。
5. 技术栈约束：Python 3.11 + Streamlit + SQLite；不引 FastAPI/React/PostgreSQL/任务队列；DOCX 主文档、PDF 仅附件；不做查重/AI 率/自动不端定性；核验区分 `not_found`/查询失败/信息不足/缓存；`citation_sync` 与 `reference_list_sync` 独立。
