> **编号让渡说明：** 本文件内容已迁至 `ADR-024-report-snapshot.DRAFT.md`；编号 023 让渡给「学生回应、附件与审计关联」。本文件状态 **superseded**，归档保留、不删除，待用户决定是否移除。

# ADR-023 · 固定 HTML 证据报告快照（草案 v1，待批准）

- **状态：** 草案，整体待批准；**本轮只做设计，未实施代码、未改 Schema**
- **关联：** `PaperProof_2.3_PDR.md` 第 8.13/13.6 章（`report_snapshots`/项目级汇总）、`database/schema.sql` L330-361、`ADR-020`/`ADR-022`。
- **不变更范围：** 不改 Schema/迁移、不改 PDR 冻结条款。

---

## 1. 问题

0.4 的证据报告要满足「可说明、可复核、可追溯」，且报告本身必须**固定**：打开时不得动态读库（否则后续回应会改变历史报告语义）。需固化快照内容、字段取值与安全边界。

---

## 2. 决策记录

### D-01 自包含、固定快照

- 报告为**自包含 HTML 文件**，生成时把全部所需数据**固化进 HTML**；**打开时不读数据库、不发网络请求**。
- 快照一旦生成即固定；后续新增学生回应/教师结论**不改变**既有快照（由 `review_event_watermark` 保证只覆盖到生成时刻）。

### D-02 快照内容（最小集）

| 区块 | 内容 |
|---|---|
| 文档信息 | DOCX `original_filename`、`file_size`、`sha256`、解析状态与版本（`document_version`） |
| 核验信息 | 核验来源/时间/结果（`verification_records`：source_name、query_status、match_status、query_time、http_status） |
| Finding 证据 | `quote`（原文）、`quote_hash`、`section_title`、`paragraph_index`、`signal_type`、`trigger_reason`、`ref_snapshots_json`、`snapshot_incomplete` 标注 |
| 学生回应 | 历次 student_submission（statement、created_at、round_no）及其附件信息（original_filename、mime_type、file_size、sha256、上传角色） |
| 教师结论 | 历次 teacher_decision（conclusion、reason、in_response_to_review_id 指向的具体回应、created_at） |
| 审计时间线 | 按 `created_at` 升序的 reviews + attachments 合并时间线 |
| 未解决事项与覆盖范围 | 未 closed 的 finding 清单；检测覆盖范围说明（仅方括号/上标数字引用，不判定引用是否支持观点、是否读过文献） |

### D-03 `report_snapshots` 元数据取值（冻结）

| 字段 | 取值 |
|---|---|
| `report_status` | `draft`（草稿）/ `final`（终版） |
| `generated_at` | 生成时间（UTC ISO） |
| `snapshot_path` | 唯一落盘路径（`storage/reports/{project_id}-{ts}.html`） |
| `sha256` | HTML 文件内容 SHA-256（仅完整性/定位） |
| `document_version` | `documents.sha256`（文档内容不可变，唯一确定版本） |
| `review_event_watermark` | 生成时 `reviews.id` 的 `MAX`（无 reviews 时为 0） |
| `ref_state_json` | 生成时参考文献状态快照 |
| `citation_sync_snapshot` / `reference_list_sync_snapshot` | 生成时两同步状态快照 |

### D-04 安全与边界

- **HTML 转义**：所有用户可控内容（`quote`、`statement`、`reason`、`original_filename` 等）在拼入 HTML 前转义（`& < > " '`）。
- **不内嵌大附件**：附件只写元数据/存储键或受控下载链接，不把文件内容搬进 HTML。
- **SHA-256 ≠ 防篡改证明**：哈希只表述「内容完整性/定位」，报告与文案不得宣称「防篡改/不可抵赖」（无可信时间戳/签名）。
- 报告读取受限于项目/文档归属，不跨项目。

### D-05 与项目级汇总的关系（PDR 13.6）

- `report_generated` = 存在终版快照（`report_status='final'`）；`zero_findings` 不等于「已复核」；`teacher_review_completed` 只表示全部 finding 为 `closed_*`。报告页面须并列展示各类数量，不混用。

---

## 3. 迁移需求

**无 schema 迁移**。`document_version`/`review_event_watermark` 为取值规范，服务层实现；报告正文在 `snapshot_path` 指向的文件内，`report_snapshots` 仅存元数据。

---

## 4. 待确认

- `document_version = documents.sha256` 是否可接受。
- 快照落盘目录 `storage/reports/` 与命名约定。
