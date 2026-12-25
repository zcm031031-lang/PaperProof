> **编号让渡说明：** 本文件内容已迁至 `ADR-023-student-response-attachment-audit.DRAFT.md`；编号 022 让渡给「Finding 状态机与教师复核状态」。本文件状态 **superseded**，归档保留、不删除，待用户决定是否移除。

# ADR-022 · 学生回应、附件与审计关联（草案 v1，待批准）

- **状态：** 草案，整体待批准；**本轮只做设计，未实施代码、未改 Schema**
- **关联：** `PaperProof_2.3_PDR.md` 第 8.7/8.8 章（`reviews`/`attachments`）、第 13 章（状态机）、`database/schema.sql` L220-276、`ADR-021`。
- **不变更范围：** 不改 PDR 13 状态机、不改既有表约束（除本文声明的唯一迁移）。

---

## 1. 问题

0.4 的「学生回应 + 附件 + 教师复核」闭环需要解决：

1. 教师复核必须**关联具体学生回应版本**（非仅 Finding），但 `reviews` 无此列。
2. 学生每次回应**独立保留、不覆盖历史**，且附件要**关联到具体那条回应**。
3. 附件落盘、SHA-256、上传角色与弱关联（`review_id ON DELETE SET NULL`）的语义。
4. 关键操作与 `reviews` **同事务**完成。

---

## 2. 决策记录

### D-01 闭环流程（冻结）

```text
Finding → 学生查看 → 提交说明 + 附件 → 教师查看证据 → 独立复核 → 结论 → 审计事件
```

- 学生提交说明 + 附件、教师结论，都是**正式事件**，写入 `reviews`。
- 查看、下载报告、预览附件**不产生**正式事件（PDR 13.3）。

### D-02 唯一强制迁移：教师结论关联具体学生回应版本

- 在 `reviews` 新增可空列：
  ```sql
  in_response_to_review_id INTEGER REFERENCES reviews(id)
  ```
- 语义：仅 `role='teacher'`、`action_type='teacher_decision'` 的行**必须**非空，指向其回应的 `student_submission` 行的 `reviews.id`；`role='student'` 行为 NULL。
- 可选配套索引（`teacher_decision` 按回应版本回查）：
  ```sql
  CREATE INDEX idx_reviews_in_response ON reviews(in_response_to_review_id)
      WHERE in_response_to_review_id IS NOT NULL;
  ```
- 可选配套约束（把 PDR 8.7 L964 规则落库）：
  ```sql
  CHECK (NOT (role = 'student' AND conclusion IS NOT NULL))
  -- 教师结论非空由服务层校验（因 need_more/cleared/confirmed 均非空，teacher 行 conclusion 必非空）
  ```
- 写前校验 `in_response_to_review_id` 确为**同一 finding 下的 student_submission 行**，否则拒绝。

### D-03 学生回应独立保留、不覆盖历史

- 每次学生提交 = 新 `reviews` 行（新 `round_no`，按 ADR-021 D-04 计算）。
- **不覆盖**任何历史 student_submission；历史行由 append-only 触发器保护（`trg_reviews_no_update`/`no_delete`）。
- 附件经 `attachments.review_id` 关联到**具体那条回应**；同一条回应可 0..N 附件。

### D-04 附件落盘与关联

- 落盘层（`storage/attachments/`，本轮设计不实现）：`stored_key` 由服务生成（唯一），落盘后计算 `sha256`、`file_size(>0)`、`mime_type`、`file_ext`。
- `uploaded_by_role ∈ {student, teacher}`：记录**上传者角色**；教师复核时也可上传证据附件。
- `review_id` 弱关联 `reviews ON DELETE SET NULL`：仅 Demo 受控重置删除 `reviews` 时触发置空，普通业务不删 `reviews`（append-only）。
- `original_filename` 仅展示，报告渲染必须 **HTML 转义**（PDR 8.8 L974）。
- `sha256` 只描述内容完整性/去重定位，**不描述为防篡改证明**。

### D-05 同事务保证（学生提交 / 教师结论）

```text
submit_student_response(finding_id, statement, attachments[]):
  BEGIN IMMEDIATE
    校验投影 ∈ {open, awaiting_supplement}（ADR-021 D-02）
    INSERT reviews(role=student, action_type=student_submission, round_no=..., statement, payload_hash, idempotency_key)
    FOR a IN attachments: INSERT attachments(..., review_id=新 reviews.id)
    UPDATE findings SET status='student_submitted'（投影）
  COMMIT

decide_teacher(finding_id, conclusion, reason, in_response_to_review_id):
  BEGIN IMMEDIATE
    校验投影 = student_submitted；校验 in_response_to_review_id 为同 finding 的 student_submission
    INSERT reviews(role=teacher, action_type=teacher_decision, conclusion, reason, in_response_to_review_id, ...)
    UPDATE findings SET status=映射(conclusion)（cleared→closed_cleared; confirmed→closed_confirmed; need_more→awaiting_supplement）
  COMMIT
```

- 任一写入失败 → 整体回滚，不产生半提交。
- 写事务内**禁止外部 I/O**（HTTP/文件网络），文件落盘须在写事务**之外**完成（先落盘+算 hash，再进事务写元数据）；数据库侧沿用 `db.assert_no_external_io` 约束。

### D-06 审计时间线

- 报告/审计时间线由 `reviews`（append-only）+ `attachments` 按 `created_at` 顺序读取；`findings.status` 不用于时间线（只做当前投影）。

---

## 3. 迁移需求

- **必须**：`reviews` 新增 `in_response_to_review_id INTEGER REFERENCES reviews(id)`（可空）。
- **可选**：`idx_reviews_in_response` 部分索引；`CHECK(NOT(role='student' AND conclusion IS NOT NULL))`。

---

## 4. 待确认

- `in_response_to_review_id` 命名与是否随附可选 CHECK/索引（决策项 D-02）。
- 附件存储目录与密钥命名约定（`storage/attachments/`）。
