# ADR-022 · Finding 状态机与教师复核状态（草案 v1，待批准）

- **状态：** 草案，整体待批准；**本轮只做设计，未实施代码、未改 Schema**
- **编号：** 由原 ADR-021 迁入（D-01 已确认）。
- **关联：** `PaperProof_2.3_PDR.md` 第 13 章、第 8.7 章；`database/schema.sql` L205-206/L220-256；`ADR-023`（学生回应/附件/审计关联）。
- **不变更范围：** 不改 PDR 13 冻结五态与转移表；不改 Schema（教师→回应版本关联列在 ADR-023 声明）。

---

## 1. 问题

0.4 要落地 Finding 状态机，须先固化：唯一术语口径、两套事件流与单投影的关系、完整转移表（含终态/重开/重复复核/结论修正/补材料再复核）、事务一致性与投影修复规则。

---

## 2. 决策记录

### D-01 唯一术语口径（与 PDR/schema 严格一致）

- Finding 五态（`findings.status` CHECK，schema.sql L206）：
  `open` / `student_submitted` / `awaiting_supplement` / `closed_cleared` / `closed_confirmed`。
- 教师结论（`reviews.conclusion` CHECK，schema.sql L228）：
  `cleared`（予以通过）/ `confirmed`（问题成立）/ `need_more`（需补充材料）。
- 结论 → 投影映射：
  `cleared → closed_cleared`、`confirmed → closed_confirmed`、`need_more → awaiting_supplement`；学生再提交 → `student_submitted`。
- **禁止**：`closed_accepted` / `closed_valid` / `need supplement`。落库一律用上述枚举；页面文案若需映射，仅限展示层。

### D-02 两套事件流 + 单投影

- `reviews` = **append-only 事实源**；`findings.status` = **投影**（PDR 13.3）。
- 「学生回应事件」（`role='student'`、`action_type='student_submission'`）与「教师复核事件」（`role='teacher'`、`action_type='teacher_decision'`）是**两列独立事件流**，各自追加、永不覆盖；唯一共享物是单值投影 `findings.status`。
- 页面**不得直写 `findings.status`**；一切变化只能经「写 `reviews` + 同事务重算投影」。

### D-03 完整状态转换表

| 当前状态 | 操作者 | 触发事件 | 前置条件 | 新状态 | 数据库写入 | 失败处理 |
|---|---|---|---|---|---|---|
| open | 学生 | 提交说明 | 当前投影 ∈ {open, awaiting_supplement} | student_submitted | INSERT reviews(student) + UPDATE findings.status | 唯一冲突→幂等返回既有事件；否则事务回滚 |
| open | 教师 | 提交结论 | — | 不变 | 无 | **拒绝**，不落库 |
| student_submitted | 教师 | need_more | 投影=student_submitted；conclusion=need_more；reason 必填；in_response_to_review_id 指向本 finding 的学生回应 | awaiting_supplement | INSERT reviews(teacher, need_more) + UPDATE status | 冲突→幂等；回滚 |
| student_submitted | 教师 | cleared | 同上，conclusion=cleared | closed_cleared | INSERT reviews(teacher, cleared) + UPDATE status | 同上 |
| student_submitted | 教师 | confirmed | 同上，conclusion=confirmed | closed_confirmed | INSERT reviews(teacher, confirmed) + UPDATE status | 同上 |
| awaiting_supplement | 学生 | 再提交说明 | 投影=awaiting_supplement | student_submitted | INSERT reviews(student) + UPDATE status | 冲突→幂等；回滚 |
| closed_cleared / closed_confirmed | 任意 | 任意正式事件 | — | 不变 | 无 | **拒绝**，不落库 |

### D-04 终态 / 重开 / 重复复核 / 结论修正 / 补材料

- **终态**：`closed_cleared`、`closed_confirmed` 为**终态**，拒绝一切正式事件（PDR 13.2）。
- **新证据能否重开**：PDR 2.3 冻结语义下**无「重开」正式事件**。需要重评只能走「新文档版本重新分析 → 新 `document_id` → 新 finding」（ADR-021 D-05 版本独立），或另立 ADR/Addendum。**0.4 不得私自加「重开」事件**。
- **重复复核**：同一轮学生回应的第二次教师结论，被 `ux_reviews_round_action` 拒绝（同 `finding_id+role+action_type+round_no` 唯一）。这是**有意设计**：一轮学生回应只对应一个教师结论；要改变结论须走「need_more → 学生补材料再提交 → 新轮次 → 教师再复核」。
- **结论修正**：append-only 禁止 UPDATE，教师「修正/重作」= 新轮次的新 `teacher_decision` 事件，旧结论永久保留，不覆盖。若未来确需「同轮重作」，需改唯一索引语义 → 另立 ADR，**0.4 不做**。
- **补材料触发再次复核**：`need_more → awaiting_supplement → 学生再提交 → student_submitted → 教师再复核`，此前回应与复核历史全部保留。

### D-05 轮次与幂等（沿用 PDR 13.4）

```text
round_no(学生说明) = 已完成教师正式结论数 + 1
教师结论的 round_no = 其回应的学生回应轮次（经 in_response_to_review_id 对齐）
幂等键 = sha256(finding_id | role | action_type | round_no | payload_hash)
唯一约束：ux_reviews_round_action、ux_reviews_idem
同一幂等键重复提交 → 返回既有事件；同轮不同 payload → 明确冲突，不覆盖；并发由唯一约束兜底
```

### D-06 事务一致性与投影修复

- `reviews` 写入与 `findings.status` 投影更新**同一 SQLite 事务**（PDR 13.3），任一步失败整体回滚，不产生半提交。
- 页面查看/下载/预览**不产生**正式事件。
- 事件↔投影一致性检查：`verify_projection()` 默认**只报告**不一致，不改数据。
- 修复须显式入口：单事务重算 → 更新 `findings.status` → 写 `projection_repairs`（前后状态、时间、原因）；**不得改/删 `reviews`**（PDR 13.5）。
- 保留既有并发（BEGIN IMMEDIATE + busy_timeout + 重试）、`db.assert_no_external_io` 与真实库守卫。

---

## 3. 迁移需求

本 ADR 不新增迁移；`reviews.in_response_to_review_id` 在 ADR-023 声明。

---

## 4. 待确认

- 五态 + `cleared/confirmed/need_more` 唯一口径（决策项 D-03）。
- 「终态无重开、结论修正=新轮次新事件」语义（D-04）是否接受。
