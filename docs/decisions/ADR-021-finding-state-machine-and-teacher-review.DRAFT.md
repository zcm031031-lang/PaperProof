> **编号让渡说明：** 本文件内容已迁至 `ADR-022-finding-state-machine-and-teacher-review.DRAFT.md`；编号 021 让渡给「Finding 身份、证据与文档版本归属」。本文件状态 **superseded**，归档保留、不删除，待用户决定是否移除。

# ADR-021 · Finding 状态机与教师复核状态（草案 v1，待批准）

- **状态：** 草案，整体待批准；**本轮只做设计，未实施代码、未改 Schema**
- **关联：** `PaperProof_2.3_PDR.md` 第 13 章（状态机与审计事件）、第 8.7 章（`reviews`）、`database/schema.sql` L205-206/L220-256、`ADR-022`（学生回应/附件/审计关联）。
- **不变更范围：** 不改 PDR 13 的冻结五态与转移表、不改 Schema/迁移（除 ADR-022 关联列）。

---

## 1. 问题

0.4 要落地「Finding 状态机」，但需先固化以下语义，避免实现时误写：

1. 五态与教师结论的**唯一术语口径**（你的任务描述中 `closed_accepted/closed_valid`、`need supplement` 与 PDR/schema 不一致）。
2. 「学生回应」与「教师复核」两套状态**如何共存而不混用**。
3. 教师结论与「具体学生回应版本」的绑定（`reviews` 缺列，属迁移）。
4. 投影修复、轮次与幂等的落库规则。

---

## 2. 决策记录

### D-01 唯一术语口径（冻结，与 PDR/schema 一致）

- 五态（`findings.status` CHECK，schema.sql L206）：
  `open` / `student_submitted` / `awaiting_supplement` / `closed_cleared` / `closed_confirmed`。
- 教师结论（`reviews.conclusion` CHECK，schema.sql L228）：
  `cleared`（予以通过）/ `confirmed`（问题成立）/ `need_more`（需补充材料）。
- **禁止**使用 `closed_accepted`/`closed_valid`/`need supplement`。若上游文案需要，仅在**页面展示文案**做映射，落库一律用上述枚举。

### D-02 状态机（沿用 PDR 13.1/13.2，不改）

| 当前状态 | 触发者 | 正式事件（`reviews`） | 写入事件 | 下一状态 | 失败处理 |
|---|---|---|---|---|---|
| open | 学生 | student_submission | INSERT reviews(student) + UPDATE findings.status | student_submitted | 唯一冲突→幂等返回既有事件；事务回滚 |
| open | 教师 | teacher_decision | **拒绝**（不写） | 不变 | 返回错误，不落库 |
| student_submitted | 教师 | teacher_decision（need_more） | INSERT reviews(teacher, need_more) + UPDATE status | awaiting_supplement | 冲突→幂等；回滚 |
| student_submitted | 教师 | teacher_decision（cleared） | INSERT reviews(teacher, cleared) + UPDATE status | closed_cleared | 同上 |
| student_submitted | 教师 | teacher_decision（confirmed） | INSERT reviews(teacher, confirmed) + UPDATE status | closed_confirmed | 同上 |
| awaiting_supplement | 学生 | student_submission | INSERT reviews(student) + UPDATE status | student_submitted | 冲突→幂等；回滚 |
| closed_cleared / closed_confirmed | 任意 | 任意正式事件 | **拒绝** | 不变 | 返回错误，不落库 |

- 前置条件（写前在**同一事务内**校验）：
  - 学生提交：当前投影必须是 `open` 或 `awaiting_supplement`；`role='student'` 时 `conclusion` 必须为 NULL。
  - 教师结论：当前投影必须是 `student_submitted`；`role='teacher'` 时 `conclusion` 必须非空且 ∈ {cleared,confirmed,need_more}；`cleared/confirmed` 时 `reason` 必填（PDR 8.7 L947）；**必须携带 `in_response_to_review_id` 指向其回应的具体 student_submission 版本**（ADR-022 D-02）。
- 事件写入与投影更新**必须同一事务**（PDR 13.3）。页面浏览/查看附件/下载报告**不产生**正式事件。

### D-03 两套状态「不混用」的实现口径

- `reviews` 是**事实源**，`findings.status` 是**投影**（PDR 13.3）。
- 「学生回应」与「教师复核」是 `reviews` 中**两列独立 append-only 事件流**（`role/action_type` 区分），各自独立追加、永不覆盖；唯一共享物是单值投影 `findings.status`。
- 页面**不得直接改 `findings.status`**；一切状态变化只能经「写 `reviews` + 同事务重算投影」进入。
- 投影不一致（如历史遗漏）由 `verify_projection()` 只报告、修复须显式入口：单事务重算 → 更新 `findings.status` → 写 `projection_repairs`（前后状态、时间、原因），**不得写入 `reviews`**（PDR 13.5）。

### D-04 轮次与幂等（沿用 PDR 13.4）

```text
round_no(学生说明) = 已完成教师正式结论数 + 1
幂等键 = sha256(finding_id | role | action_type | round_no | payload_hash)
唯一约束：ux_reviews_round_action、ux_reviews_idem
同一幂等键重复提交 → 返回既有事件
同轮不同 payload → 明确冲突，不覆盖
并发 → 由数据库唯一约束兜底
```

### D-05 教师复核关联具体回应版本（迁移，详见 ADR-022）

- 教师 `teacher_decision` 的 `in_response_to_review_id` 指向**具体学生回应版本**（非仅 finding），否则拒绝。落库与投影更新同事务。

---

## 3. 迁移需求

本 ADR 不新增迁移；「教师→学生回应版本」关联列在 ADR-022 中作为唯一强制迁移声明。

---

## 4. 待确认

- 五态 + `cleared/confirmed/need_more` 为唯一口径（决策项 D-03）。
- 「单投影 + 两事件流」理解（决策项 D-03）。
