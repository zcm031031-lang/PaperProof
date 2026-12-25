# ADR-024 · 固定 HTML 证据报告快照（草案 v1，待批准）

- **状态：** 草案，整体待批准；**本轮只做设计，未实施代码、未改 Schema**
- **编号：** 由原 ADR-023 迁入（D-01 已确认）。
- **关联：** `PaperProof_2.3_PDR.md` 第 8.13/13.6 章；`database/schema.sql` L330-361；`config.py`（`STORAGE_DIR`/`REPORTS_DIR`）。
- **不变更范围：** 不改 Schema/迁移；不改 PDR 冻结条款。

---

## 0. 文档状态说明（2026-12-22 追加；下方第 1–4 节保持决策时原文，未改写）

| 维度 | 决策时（2026-12-20，保留下方原文） | 当前实施状态（2026-12-22） |
|---|---|---|
| 文档状态 | 草案 v1，整体待批准；只做设计 | 决策 D-01–D-07 已实施；本文档**仍为草案，不等于已正式批准** |
| 代码 | 未实施 | 已实施：`services/report_service.py`、`repositories/report_repo.py`、`ui/views.py::render_report_page`、`app.py` 路由 |
| Schema | 未改 | **未新增列**：沿用 2301 既有 `report_snapshots`（15 列 + `trg_rs_no_update`/`trg_rs_no_delete`）；`reviews.in_response_to_review_id` 由迁移 **0004_2303_to_2304.sql** 引入（属 Phase 2A，本 ADR 仅消费该字段） |
| 迁移 | 无强制迁移 | 本 ADR **无新增迁移**；0004 属 Phase 2A。**正式库仍 2301，未执行迁移**（见 OPEN_ISSUES O17） |
| 验收 | 无 | Phase 3 在 0.4 已批准范围内验收通过；全量 602 项：**599 passed / 3 skipped / 0 failed** |

### 0.1 实际实施落点与证据

| 决策 | 实现位置 | 证据 |
|---|---|---|
| D-01 自包含 / 固定快照 | `report_service.render_html`（内嵌 JSON、无外部资源）；`read_snapshot` 只读原文件 | `test_html_is_self_contained`、`test_watermark_excludes_later_events`、`test_gate_and_snapshot_share_the_same_view` |
| D-02 快照内容最小集 | `render_html` 各区块 + `ref_state_json` | `test_generate_persists_snapshot_row_and_file`、`test_html_embeds_ref_state_watermark_generated_at_and_batch` |
| D-03 文档标识 | `document_version = documents.sha256`（64 位十六进制，非版本号） | 同上（断言 64 hex 且不等于 v1/v2） |
| D-04 存储路径 | `REPORTS_DIR/{project_id}/{uuid4}.html`；白名单正则 + 根目录包含判定 | `test_snapshot_path_is_relative_and_inside_reports_dir`、`test_read_snapshot_rejects_invalid_paths`（符号链接分支 skip） |
| D-05 一致性与原子写 | 取数→门禁→渲染→`.tmp`→flush+fsync→校验→拒绝覆盖→`os.replace`→重读算 sha256→校验通过才 INSERT | `test_insert_failure_removes_file_and_reports_diagnosable_error`、`test_existing_target_is_never_overwritten`、`test_incomplete_write_is_rejected`、`test_write_failure_is_explicit` |
| D-06 安全边界 | 全量 HTML 转义；不内嵌附件正文；文案不宣称防篡改 | `test_user_content_is_escaped`、`test_html_is_self_contained` |
| D-07 与 PDR 13.6 | 五事实不混用；`zero_findings` 注明“不代表已复核” | `test_g4_zero_findings_passes_but_is_not_reviewed` |

### 0.2 尚未实现与范围限制

- **G1 第二条路径未实现**（“学生已确认处理解析问题”）：已按 **0.4 范围排除 / PDR 2.3 已知偏差**登记为 OPEN_ISSUES **O16**；未新增字段、未推断确认。
- 历史快照列表/打开/四类异常展示属 0.4 范围内实现；超长正文只告警不截断；`report_snapshots` 无 `project_id` 索引（全表扫描，当前数据量可接受）。
- **符号链接 / junction 路径逃逸用例在 Windows 无权限环境被 skip**，该分支未获实证，不得声称已完整验证。
- `sha256` 仅作完整性/内容标识，不构成防篡改证明、可信时间戳或身份证明。
- **正式库 2301 / 代码 2304**：本功能所用 `report_snapshots` 在 2301 已存在，但应用要求 2304；正式库迁移属 **O17 独立发布阻塞**，本轮未迁移。

### 0.3 与决策原文的差异（如实记录）

- D-03 的备选“新增 `document_sha256` 列”**未采用**，按默认方案复用 `document_version` 存 `documents.sha256`。
- D-05 “INSERT 失败则删除已写文件”实现为 **best-effort**；删除失败会写入含相对路径的可诊断日志，不静默。
- D-05 的“备份/恢复策略”未在本轮落地（`storage/reports` 未纳入自动备份），仍为遗留项。

---

## 1. 问题

证据报告要「可说明、可复核、可追溯」且**固定**：打开不读最新库；内容含文档、核验、Finding 证据、回应、结论、时间线、未解决与覆盖；且文件与 `report_snapshots` 记录必须一致、失败不留假成功记录。

---

## 2. 决策记录

### D-01 自包含、固定快照

- 报告为**自包含 HTML**，生成时把全部数据固化进 HTML；**打开不读数据库、不发网络请求**。
- 快照固定：`review_event_watermark`（快照时 `reviews.id` 的 MAX）作为**截止标识**，后续新增回应/结论**不改变**既有快照。

### D-02 快照内容（最小集）

| 区块 | 内容 |
|---|---|
| 文档信息 | 原始 DOCX `original_filename`、`file_size`、`sha256`、`document_id`、生成时 `document_sha256` |
| 核验信息 | 来源/查询时间/结果（`verification_records`：source_name、query_status、match_status、query_time、http_status） |
| Finding 证据 | `quote`（原文）、`quote_hash`、`section_title`、`paragraph_index`、`signal_type`、`trigger_reason`、`ref_snapshots_json`、`snapshot_incomplete` 标注 |
| 学生回应 | 历次 `student_submission`（statement、created_at、round_no）及附件信息（original_filename、mime_type、file_size、sha256、上传角色） |
| 教师结论 | 历次 `teacher_decision`（conclusion、reason、in_response_to_review_id 指向的具体回应、created_at） |
| 审计时间线 | 按 `created_at` 升序的 reviews + attachments 合并时间线 |
| 未解决与覆盖范围 | 未 closed 的 finding 清单；检测覆盖说明（仅方括号/上标数字引用，不判定引用是否支持观点/是否读过文献） |

### D-03 文档标识（D-05 已确认）

- 同时保存 `document_id` 与**生成时 `document_sha256`**（= `documents.sha256`）。
- SHA-256 是**内容标识**，不是版本 ID；**无独立版本编号时不虚构 `document_version`**。
- 落库：`report_snapshots.document_id`（已有列）存 documents.id；`report_snapshots.document_version`（已有 NOT NULL 列）**存 `documents.sha256`**，并明确文档为「文档内容标识（SHA-256），非版本号」。
- 备选（如需字段名更清晰）：新增 `document_sha256` 列并弃用 `document_version` 名——属可选小迁移，本 ADR 默认**复用现有列、不迁移**。

### D-04 报告存储路径（D-05 已确认）

- 写入**现有本地存储根**下的独立 `reports/` 子目录：`config.REPORTS_DIR = STORAGE_DIR / "reports"`（相对 `BASE_DIR`，**不写死绝对路径**）。
- 组织：`reports/{project_id}/{snapshot_key}.html`（按项目 ID + 快照标识；快照标识在写文件前由应用生成唯一 token）。
- **不用临时目录作正式存储**；临时文件仅在正式目录内短暂存在，落定后移除。

### D-05 文件与 `report_snapshots` 记录的一致性 + 原子写

```text
render HTML → 写 reports/{project_id}/{snapshot_key}.html.tmp
    → os.replace → reports/{project_id}/{snapshot_key}.html（同目录原子重命名）
    → 计算 HTML 文件 sha256
    → INSERT report_snapshots(snapshot_path, sha256, document_id, document_version=documents.sha256, ...)
```

- **成功记录最后写**：文件未写成功则**不写** `report_snapshots` 记录；写文件成功后 INSERT 失败则**删除已写文件**（best-effort）。
- 一致性：`report_snapshots.sha256` == HTML 文件内容哈希；`snapshot_path` UNIQUE；`document_id`/`document_version` 与生成时读取一致。
- 失败清理：任一步失败删除 `.tmp`/落定文件，不留「显示成功的记录」。
- 备份/恢复：`config.BACKUPS_DIR` 纳入报告目录备份策略（实施阶段定）。

### D-06 安全与边界

- **HTML 转义**：所有用户可控内容（`quote`、`statement`、`reason`、`original_filename` 等）拼入 HTML 前转义 `& < > " '`。
- **不内嵌大附件**：仅元数据/存储键或受控引用，不搬文件正文。
- **SHA-256 ≠ 防篡改证明**：只作完整性/内容标识，报告文案不得宣称「防篡改/不可抵赖」。
- 生成时取**一致快照**：单只读事务读齐 findings/reviews/attachments/verification/参考文献状态，避免混合时点。

### D-07 与项目级汇总的关系（PDR 13.6）

- `report_generated` = 存在终版快照（`report_status='final'`）；`zero_findings` ≠ 已复核；`teacher_review_completed` 只表示全部 finding 为 `closed_*`。页面并列展示各类数量，不混用。

---

## 3. 迁移需求

**无强制迁移**。默认复用 `document_version` 列存 `documents.sha256`；如需独立 `document_sha256` 列属可选小迁移，另议。

---

## 4. 待确认

- `document_version` 复用为「内容标识 SHA-256」是否接受，或是否新增 `document_sha256` 列。
- `reports/{project_id}/{snapshot_key}.html` 组织与快照标识生成约定。
