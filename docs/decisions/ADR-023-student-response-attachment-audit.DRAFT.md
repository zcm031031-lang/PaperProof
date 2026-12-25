# ADR-023 · 学生回应、附件与审计关联（草案 v1，待批准）

- **状态：** 草案，整体待批准；**本轮只做设计，未实施代码、未改 Schema**
- **编号：** 由原 ADR-022 迁入（D-01 已确认）。
- **关联：** `PaperProof_2.3_PDR.md` 第 8.7/8.8 章、第 13 章；`database/schema.sql` L220-276；`ADR-022`（状态机）。
- **不变更范围：** 不改 PDR 13 状态机；本文声明唯一强制迁移。

---

## 1. 问题

「Finding → 回应 A/B/C → 教师复核 → 指向具体回应版本」的数据关系需要明确：教师复核指向具体学生回应、附件挂到具体回应、每次回应独立保留、外键到底能保证什么。

---

## 2. 决策记录

### D-01 数据关系（冻结）

```text
Finding → 回应 A/B/C（reviews.student_submission，各自独立、不覆盖）
    ↘ 附件（attachments，经 review_id 挂到具体回应）
教师复核（reviews.teacher_decision）→ in_response_to_review_id → 具体回应版本
```

- 每次回应独立保存：新 `reviews` 行（新 `round_no`），不覆盖历史；历史由 append-only 触发器保护。
- 回应关联：`reviews.finding_id`（归属 finding）+ `created_at`（提交时间）+ `operator_label`（提交者展示标识）。
- 附件：`attachments.finding_id`（归属）+ `attachments.review_id`（**挂到具体回应**，非仅 finding）。
- 教师结论三值 `cleared/confirmed/need_more`；修正/重作 = 新事件，不覆盖旧事件；补材料后保留此前全部历史。

### D-02 唯一强制迁移：`reviews.in_response_to_review_id`

```sql
ALTER TABLE reviews ADD COLUMN in_response_to_review_id INTEGER REFERENCES reviews(id);
CREATE INDEX idx_reviews_in_response ON reviews(in_response_to_review_id)
    WHERE in_response_to_review_id IS NOT NULL;
```

- 语义：仅 `role='teacher' AND action_type='teacher_decision'` 的行**必须非空**，指向其回应的 `student_submission` 的 `reviews.id`；学生行为 NULL。
- **CHECK 暂不强制**（D-02 已确认：待事件语义确定后评估，本轮不加 `role/conclusion` CHECK）。
- 索引先查现有（`ux_reviews_round_action`/`ux_reviews_idem` 均非本列），**本列无索引，需新增**，避免重复创建。
- 旧数据兼容：新列可空，历史行 NULL 即可；迁移在 BEGIN 事务内，失败回滚；配完整性测试。

### D-03 附件复用 `review_id`，不加字段

- `attachments.review_id INTEGER REFERENCES reviews(id) ON DELETE SET NULL` **已能**把附件关联到**具体回应**（把 `review_id` 设为该 `student_submission` 的 id）。**能复用，不加字段**。
- 教师复核上传的证据附件同样经 `review_id` 挂到其 `teacher_decision` 行（弱关联，PDR 8.8）。
- `finding_id` NOT NULL 保证附件始终归属某 finding；`review_id` 可空（上传顺序：先写 review 取 id，再写 attachment）。

### D-04 外键能保证什么 / 不能保证什么（最小方案，不假设 FK 足够）

| 需求 | FK 保证 | 还需什么 | 落地 |
|---|---|---|---|
| 被引用 review 存在 | `in_response_to_review_id → reviews(id)` ✓ | — | 已由 FK 保证 |
| 被引用记录**确为学生回应事件** | ✗（FK 不辨 role/action_type） | 校验 `role='student' AND action_type='student_submission'` | **服务层校验**（同事务） |
| 复核与回应**属同一 finding** | ✗ | 校验 `被引用行.finding_id = 当前 finding_id` | **服务层校验** |
| **不跨项目错连** | ✗ | 校验 `被引用行.project_id = 当前 project_id` | **服务层校验** |
| 无循环/非法关联 | ✗ | 方向约束：teacher→student，且被引用行必须是 student_submission | **服务层校验**（teacher 不可指向 teacher） |
| 附件归属具体回应 | `review_id → reviews(id)` ✓ | 校验 `attachments.finding_id = 被引用 review.finding_id` | **服务层校验** |

- **结论**：FK 只保证「记录存在」；角色/同 finding/同 project/无循环 全部**服务层在同一写事务内校验**，未通过即拒绝（不落库）。**触发器暂不引入**（D-02「CHECK 暂不强制」口径一致；服务层校验足够，触发器可后续按需评估）。

### D-05 同事务保证（学生提交 / 教师结论）

```text
submit_student_response(finding_id, statement, attachments[]):
  BEGIN IMMEDIATE
    校验投影 ∈ {open, awaiting_supplement}（ADR-022 D-03）
    INSERT reviews(student, student_submission, round_no, statement, payload_hash, idempotency_key)
    FOR a IN attachments: INSERT attachments(finding_id, review_id=新 reviews.id, ...)
    UPDATE findings SET status='student_submitted'
  COMMIT

decide_teacher(finding_id, conclusion, reason, in_response_to_review_id):
  BEGIN IMMEDIATE
    校验投影=student_submitted；校验 in_response_to_review_id 为同 finding+同 project 的 student_submission
    INSERT reviews(teacher, teacher_decision, conclusion, reason, in_response_to_review_id, ...)
    UPDATE findings SET status=映射(conclusion)
  COMMIT
```

- 任一失败整体回滚，无半提交。
- 文件落盘/算 hash 在写事务**之外**完成（`db.assert_no_external_io` 禁止写事务内 HTTP/文件 I/O）；事务内只写元数据。
- 附件落盘目录：`config.ATTACHMENTS_DIR`（`storage/attachments/`，相对 `BASE_DIR`，不写死绝对路径）。

### D-06 审计时间线

- 报告/审计时间线由 `reviews` + `attachments` 按 `created_at` 升序读取；`findings.status` 不用于时间线。

---

## 3. 迁移需求

- **必须**：`reviews.in_response_to_review_id`（可空）+ `idx_reviews_in_response` 部分索引。
- **不加**：`attachments` 不加字段（复用 `review_id`）；`reviews` 不加 CHECK（暂缓）。
- 与 ADR-021 M-1（`findings` 去重索引）合并为一个迁移文件时一并审批。

---

## 4. 待确认

- `in_response_to_review_id` 命名与索引方案。
- 服务层校验（非触发器）承担「角色/同 finding/同 project/无循环」的最小方案是否接受。

---

## 5. 实现注记（Phase 2A 已落地，语义补充**待批**）

以下三点是落地时补小的语义细节，均从 PDR 13.4 直接推导，改动范围仅限数据层：

1. **幂等判定先于状态判定**：同一 `idempotency_key` 的重复提交（网络重试、页面重复点击）返回既有事件（`created=False`），而不是因为投影已被本次事件推进而报「状态不允许」。若不这样处理，「重复提交返回既有事件」在第一次成功后必然退化为状态错误。
2. **教师结论的轮次对齐**：`teacher_decision.round_no` 取其所引用 `student_submission` 的 `round_no`（而非「已完成教师结论数 + 1」），使 `ux_reviews_round_action` 精确表达「一轮回应只对应一条教师结论」。
3. **同轮不同内容**：唯一索引冲突时不做 upsert、不覆盖，抛 `ReviewConflictError`；并发下同幂等键则先回读既有事件。

以上三条不影响 §2 已批准的 D-01~D-06，若你要求改动，仅需回退这三处数据层行为。

---

## 6. Finding 层补充：`uncited_reference` 的无段落定位（台账草稿，**待批**）

> 本节记录 Phase 2B 收尾新增的两条语义，属 ADR-021（Finding 身份）与本 ADR 的交界。
> 审批后可合并进 ADR-021 或独立成 ADR-025，**当前已实现**，故必须先批准或回退。

### 6.1 `paragraph_index = -1` 语义

- PDR 8.6 要求 `findings.paragraph_index NOT NULL`，但 `uncited_reference` 的对象是
  **参考文献条目**，没有正文段落位置；PDR 15.3 也承认「无引用类 finding」允许空
  `locations`。为满足 NOT NULL 且**不伪造正文位置**，引入哨兵值 `-1`。
- 约束：`-1` **仅允许** `uncited_reference`；其他 `signal_type` 传入 `-1` 由
  `finding_service.create_finding` 抛 `FindingError`。
- 展示：`finding_service.location_label()` 对 `-1` 返回「参考文献条目」，其余返回
  「第 N 段」。UI、报告、教师复核必须使用该函数，**不得显示「第 -1 段」**。
- `char_start`/`char_end` 保持 `NULL`（无可靠正文区间），`locations_json` 改为承载
  条目身份：`{"reference_id", "seq_no", "document_id", "locator": "reference_entry"}`。
- `ref_snapshots_json` 保持 `[]`（PDR 15.3 明确允许），**不编造正文引用快照**。

### 6.2 去重身份并入 `quote_hash`

- PDR 8.6 把 `quote_hash` 定义为**去重键**（不是内容完整性证明）。既有唯一索引
  `ux_findings_dedup(project_id, document_id, paragraph_index, signal_type, quote_hash)`
  不含 `reference_id`，两条**原文逐字相同**但 `reference_id` 不同的条目会撞同一键，
  第二条被静默并成一条。
- 采用最小修复：`quote_hash = sha256(normalize_quote(quote) + U+001F + identity)`，
  其中仅 `uncited_reference` 传 `identity = "reference_id:<id>"`；其余信号不传
  `identity`，哈希与 0.4 Phase 1 完全一致（历史行零影响，**无需迁移**）。
- 稳定身份用 `reference_id`，**不用 `seq_no`**：重排只改 `seq_no`，`reference_id` 不变，
  因此重排后重复检测仍幂等。
- 已知代价：`quote_hash` 不再是「仅由 quote 决定的纯函数」；任何以
  `compute_quote_hash(quote) == stored_hash` 做完整性校验的代码，都必须对
  `uncited_reference` 传入同一 `identity`。当前无此类消费方。

### 6.3 未采用的替代方案（需索引变更，**未实施，等批准**）

| 方案 | 做法 | 语义 | 历史数据 | 迁移/回滚 |
|---|---|---|---|---|
| B：`findings` 增列 `reference_id` + 重建唯一索引 | `(project_id, document_id, paragraph_index, signal_type, quote_hash, reference_id)` | 身份显式可查、可 JOIN；`quote_hash` 保持纯函数 | 存量行 `reference_id` 为 NULL；NULL 在 SQLite 唯一索引中互不相等，需改部分索引或统一填 `-1` 哨兵 | 需递增 SCHEMA_VERSION、`ALTER TABLE ADD COLUMN` + 重建索引、回滚需 DROP COLUMN + 重建旧索引；旧库升级须验证 `integrity_check`/`foreign_key_check` |
| C：`quote_hash` 内嵌身份（**已采用**） | 键公式变化，不动结构 | 身份体现在哈希内，不可直接 JOIN | 零影响 | 无需迁移；回退仅需停用 `identity` 参数 |

若后续需要「按 `reference_id` 直接查询谁的未引用提示」或做统计聚合，建议再评估方案 B；
当前展示链路经 `locations_json` 已可取得 `reference_id`，不构成阻塞。

---

## 7. Phase 2C 落地注记（**待批**）

1. **附件只能挂到学生回应事件**（`action_type='student_submission'`）。该约束由
   `attachment_service` 在读取与写入两个事务内各校验一次；数据库层**没有**触发器兜底，
   若绕过服务层直接 INSERT，仍可把附件挂到教师结论上。建议后续评估
   `BEFORE INSERT` 触发器（需新迁移，未实施）。
2. **`attachments` 缺少 `review_id` / `finding_id` 索引**：当前按 `review_id IN (...)`
   查询在 MVP 数据量下可接受（附件量级为个位到百位）。若后续附件量大，再补索引；
   属 migration 范围，未实施。
3. **投影校验只读**：`verify_projection()` 只报告不一致，`repaired` 恒为 0；
   `projection_repairs` 仍无任何写入方。任何自动修复都必须另立 ADR 并记录修复审计。
4. **页面角色**：学生端与教师端是两个独立页面，靠侧边栏「演示身份」记录
   `operator_label`；**不做**服务端权限校验（Demo 明确不实现真实认证）。
5. 附件 SHA-256 仅作完整性辅助；页面文案已显式声明「不代表文件真实、作者身份或
   研究过程真实」。

