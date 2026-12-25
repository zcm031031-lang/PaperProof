# ADR-012：2.2 → 2.3 迁移（user_version 2200 → 2300）

- **状态：** 已实现；**构造 fixture** 测试通过；**未获真实 2.2 数据库验证**
- **日期：** 2026-12-13
- **依据：** 用户提供的 `PaperProof_2.2_PDR.md`（939 行，2.2 版；项目外部文档，不纳入仓库）
- **上位文档：** `PaperProof_2.3_PDR.md` 15.2–15.5；本 ADR 不修改原始 PDR
- **相关：** `database/migrations/0000_2200_to_2300.sql`、`tests/fixtures/schema_2200.sql`、`tests/test_migration_2200.py`

## 0. 结论先行

1. 2.2 PDR **没有列级 DDL**：只规定六张核心表、`verification_records` 的用途与若干关键字段；没有给出任何一张表的完整字段清单。
2. 2.2 PDR **没有** `next_seq_no`、`manual_decision*`、`references/findings.document_id`、`references.seq_no`、`references.deleted_at`、`documents.role`、`documents.is_current`、`ref_snapshots_json`、`reference_confirmations`、`report_snapshots`、`verification_batches`、`projection_repairs`、`reset_guard`、`renumber_guard`。
3. 因此迁移按“**无旧字段、无历史可迁移**”处理：不删除 `next_seq_no`、不迁移 `manual_decision*`、不生成任何 `reference_confirmations`。
4. 本轮 fixture 是**构造 fixture（基于 2.2 PDR 构造，非真实历史数据库）**；fixture 通过不等于真实 2.2 库通过。
5. **未关闭风险：完整历史链路（真实 2.2 数据）仍未获真实数据库验证。** 该风险不因 fixture 测试通过而消除。

## 1. 2.2 真实结构核对结论（逐项）

| 项 | 2.2 原文依据 | 2.2 是否存在 | 真实名称/说明 |
|---|---|---|---|
| 六张核心表 | 8.1 L576–L594 | 是 | projects、documents、references、findings、reviews、attachments |
| 核验历史表 | 8.1 L589–L592 | 是 | verification_records（逐次查询，不覆盖最新结果） |
| 报告表 | 8.1 L594 | **否** | “报告首版根据业务记录动态生成，不必单独建报告表” |
| `projects.status` | 8.1 L582 “当前流程状态” | 是（概念） | 未给出枚举值 |
| `projects.is_demo` | 8.1 L582 “演示标记”；13.2 L912 示例 | 是（概念） | 原文明确以 `is_demo` 为例 |
| 当前主文档 | 8.2 L598–L599 | 是（概念） | “可以限制每个项目只有一份当前有效论文主文档，但应保留文档记录”；**未给字段名** |
| `documents.role` / `is_current` | — | **否** | 2.2 原文没有这两个字段名 |
| `documents.next_seq_no` | — | **否** | 2.3 PDR 15.2 的假设，2.2 PDR 无此字段 |
| references 原始/确认文本、自动/手动来源 | 5.2 L193–L196 | 是（概念） | 未给列名；fixture 使用 raw_text/confirmed_text/origin/edited_fields |
| references 四种核验状态 | 5.4 L251–L258 | 是 | matched / inconsistent / not_found / needs_review |
| references 来源字段 | 8.4 L626–L630 | 是 | source_type、source_name、query_time |
| `references.seq_no` | 5.3 L204–L215（仅方括号引用示例） | **无字段依据** | 2.2 只说正文用 [1][2]，未定义参考文献编号列 |
| `references.document_id` | — | **否** | 8.2 仅以 project 关联 |
| `references.deleted_at` | — | **否** | 2.2 无软删除概念 |
| `references.manual_decision*` | — | **否** | 2.2 PDR 无此四字段；2.3 PDR 15.2 只是假设 |
| findings 原文位置/依据/状态 | 5.6 L332–L350、8.1 L585 | 是（概念） | 未给列名；fixture 按 5.6 构造 |
| `findings.ref_seq_snapshot` | — | **无原文依据** | 仅在 2.3 PDR 15.2 第 8 步被假定；fixture 按该假设构造，已列入差距清单 |
| `findings.ref_snapshots_json` | — | **否** | 2.3 新增 |
| reviews 角色/操作/说明/结论/理由 | 8.2 L606–L607、5.8 L407–L415 | 是（概念） | 未给枚举名；教师三结论为 cleared/confirmed/need_more 语义 |
| attachments 字段与多附件 | 5.7 L374–L392、8.2 L603–L605 | 是 | 文件名、存储键、MIME、扩展名、大小、上传时间、finding/review、上传角色、SHA-256 |
| verification_records 逐次来源/状态/候选/差异 | 8.1 L589–L592、8.4 L632–L634 | 是（概念） | 未给 query_kind/query_hash 等列名 |
| 批次 / 报告快照 / 编号变更 / 人工确认审计 / 投影修复 / reset_guard | — | **否** | 全部为 2.3 新增 |

## 2. 构造 fixture 与真实库的差距清单（未验证项）

1. **没有真实 2.2 数据库**：fixture 由 2.2 PDR 文字构造，列名、类型、索引名、触发器名均为构造。
2. 2.2 `findings.ref_seq_snapshot` 是否存在无法从 2.2 PDR 证实；fixture 按 2.3 PDR 15.2 的假设构造。
3. 2.2 `findings.status` 的五个取值（pending / student_explained / teacher_confirmed / teacher_cleared / teacher_need_more）由 2.2 工作流推导；真实 2.2 可能使用别的枚举或存 JSON。
4. 2.2 `reviews.action_type` 的两个取值（student_statement / teacher_review）为构造；真实名称未知。
5. 2.2 `references` 的显示顺序是否等于 `id` 顺序未知；迁移按 id 顺序分配 `seq_no`，若真实库顺序不同，编号与快照匹配会偏移。
6. 2.2 的 `ref_seq_snapshot` 若为文本/数组而非整数，fixture 与迁移不适用。
7. 2.2 的 `documents.parse_summary_json` 是 fixture 对“解析结果摘要”的构造；真实字段名未知。
8. 2.2 的 `verification_records.response_summary_json` 是构造；2.3 无同名列，迁移有损映射到 `best_candidate_json`。
9. 2.2 时间戳格式/精度、是否所有表都有触发器、主文档唯一性的真实实现方式均未验证。
10. 2.2 是否存在重复编号、重复文献、空主文档等脏数据未知；迁移对“多文档/主文档缺失/未知枚举”选择停止并给人工清单。

## 3. 迁移设计（2200 → 2300）

### 3.1 前置检查（`scripts/init_db.py::_precheck_2200`）

- 必需表/列存在；若出现 2.3 表则拒绝按 2.2 迁移（版本位可疑）。
- `foreign_key_check` 必须为空。
- `findings.status`、`reviews.action_type`、`references.match_status`、`verification_records.query_status` 必须可映射。
- 每个项目：文档数 > 1 → 停止（主文档歧义）；文档数 = 0 且存在 references/findings → 停止（主文档缺失）。
- 停止时打印人工清单，返回退出码 2，**不备份、不迁移、不改数据**。

### 3.2 迁移步骤（PDR 15.2 顺序）

1. 旧表改名 `_p22_*` 保留原数据（便于失败回滚与列改名）。
2. 建 2300 新表；显式列名复制。
3. 回填 `references.document_id`（项目唯一文档）、`seq_no`（按 id 顺序 1..m）。
4. 回填 `findings.document_id`；`ref_seq_snapshot` → `ref_snapshots_json`：
   - 唯一命中 → 一个数组元素（reference_id / seq_no / title / document_id / location）；
   - 无命中 → `[]` + `snapshot_incomplete=1`，**不编造 reference_id**；
   - 无快照（无引用类 finding）→ `[]` + `snapshot_incomplete=0`。
5. 2.2 无人工确认旧字段 → `reference_confirmations` 0 条。
6. 建新表/索引/触发器/外键。
7. 删除 `_p22_*` 旧表。
8. 版本位由 `init_db` 在全部检查通过后写 2300，再执行 2301 迁移。

### 3.3 状态与动作映射

| 2.2 | 2.3 |
|---|---|
| findings.status `pending` | `open` |
| `student_explained` | `student_submitted` |
| `teacher_need_more` | `awaiting_supplement` |
| `teacher_confirmed` | `closed_confirmed` |
| `teacher_cleared` | `closed_cleared` |
| reviews.action_type `student_statement` | `student_submission` |
| `teacher_review` | `teacher_decision` |

`round_no` 按 `(finding_id, role, action_type)` 的 `created_at, id` 顺序重新编号；`updated_at` 置为 `created_at` 以满足 2.3 审计表 CHECK。

### 3.4 有损映射（必须记录）

- `documents.parse_summary_json` 无 2.3 对应列 → 不迁移（原文、解析状态、消息保留）。
- `verification_records.response_summary_json` → `best_candidate_json`（语义不完全等价）。
- `verification_records.query_kind` 统一 `bibliographic_search`；`query_hash` 使用 `legacy-2200:*` 前缀，避免与真实缓存键混淆。
- `reviews.updated_at` 丢失最后更新时间，统一等于 `created_at`。

## 4. 回滚与并发

- 整条迁移链在**单一事务**内执行；任一步失败 → `ROLLBACK`，`user_version` 保持 2200，旧表名、数据、索引、触发器全部复原。
- 不依赖 `PRAGMA foreign_keys=OFF`：先改名旧表、再建新表、最后删旧表，外键始终开启。
- 迁移是离线操作：执行前应停止应用；`init_db` 不提供在线迁移。
- 未执行真实并发下的迁移压测。

## 5. 状态汇总

| 项 | 状态 |
|---|---|
| 2.2 PDR 结构核对 | 已完成（依据见 §1） |
| 2200→2300 迁移脚本 | 已实现 |
| 构造 fixture 测试 | 已测试通过（19 个用例） |
| 全链路 2200→2301（fixture） | 已测试通过 |
| 真实 2.2 数据库 | **未验证（无样本）** |
| 2.2 真实枚举/字段名/顺序/脏数据形态 | **未验证（见 §2）** |
| 完整历史链路未获真实数据库验证 | **未关闭风险** |
