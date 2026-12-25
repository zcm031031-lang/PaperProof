# PaperProof 0.4 · Phase 2A 交付报告（Reviews 数据层）

- **状态：** Phase 2A 已完成并自测通过。**停下，不进入 2B/2C**；未做报告导出、未做 Demo 归档。
- **范围：** `reviews` 关联列迁移、Review Repository、append-only 校验、事件与投影同事务、迁移正向/回滚/关联/幂等/原子性测试。
- **边界：** 未做页面、未做附件挂接事务、未做 `verify_projection` / `projection_repairs`（均属 2B/2C）。未连正式库、未做任何 git 操作。

---

## 1. 先读后改的核对结论

| 核对项 | 实际形态（动手前） | 结论 |
|---|---|---|
| `reviews` 列 | 14 列：`id/project_id/finding_id/role/action_type/round_no/statement/conclusion/reason/operator_label/idempotency_key/payload_hash/created_at/updated_at` | 无 `in_response_to_review_id`、无同名列、无同类索引 |
| 约束 | `role ∈ {student,teacher}`、`action_type ∈ {student_submission,teacher_decision}`、`conclusion` NULL 或 `cleared/confirmed/need_more`、`CHECK(updated_at=created_at)` | 与 PDR 8.7 一致，不改 |
| 唯一索引 | `ux_reviews_round_action(finding_id,role,action_type,round_no)`（部分）、`ux_reviews_idem(idempotency_key)`（部分） | 保留；本列无覆盖索引 |
| 触发器 | `trg_reviews_no_update`、`trg_reviews_no_delete`（Demo 受控重置例外） | **已生效，本次无需补**；`tests/test_review_repo.py` 与既有 `test_schema.py` 双重覆盖 |
| `attachments.review_id` | `INTEGER REFERENCES reviews(id) ON DELETE SET NULL` | **已能关联具体学生回应，不新增字段** |
| 迁移目录 | `0000~0003`，脚本不含 BEGIN/COMMIT，由 `init_db` 包在单一事务内 | 沿用该约定 |
| 回滚可行性 | 实测 SQLite 3.45.1：`DROP COLUMN` 在**先删索引**后可删除带内联外键的列 | 回滚用 DROP COLUMN，不重建表 |

---

## 2. 修改文件清单

### 代码（改）
| 文件 | 说明 |
|---|---|
| [schema.sql](file:///d:/PaperProof/database/schema.sql) | `reviews` 增 `in_response_to_review_id INTEGER REFERENCES reviews(id)`（置于列尾，使新建库与迁移库列顺序一致）+ `idx_reviews_in_response` 部分索引 |
| [db.py](file:///d:/PaperProof/database/db.py) | `SCHEMA_VERSION`：`2303 → 2304` |

### 代码（新增）
| 文件 | 说明 |
|---|---|
| [0004_2303_to_2304.sql](file:///d:/PaperProof/database/migrations/0004_2303_to_2304.sql) | `ALTER TABLE reviews ADD COLUMN ...` + 建索引 |
| [0004_2304_to_2303_rollback.sql](file:///d:/PaperProof/database/migrations/rollback/0004_2304_to_2303_rollback.sql) | `DROP INDEX` + `ALTER TABLE ... DROP COLUMN` |
| [review_repo.py](file:///d:/PaperProof/repositories/review_repo.py) | SQL 读写 + 关联校验 + 投影更新；**不含** UPDATE/DELETE 事件的接口 |
| [review_service.py](file:///d:/PaperProof/services/review_service.py) | 事件追加 + 投影同事务；幂等键构造；结论→状态映射 |

### 测试（新增）
| 文件 | 项数 |
|---|---|
| [test_review_repo.py](file:///d:/PaperProof/tests/test_review_repo.py) | 23 |
| [test_migration_2303.py](file:///d:/PaperProof/tests/test_migration_2303.py) | 5 |

### 测试（改，均为版本链同步，未删改业务断言）
| 文件 | 改动与原因 |
|---|---|
| [test_migration_2200.py](file:///d:/PaperProof/tests/test_migration_2200.py) | 原 `test_plan_has_three_continuous_steps` 断言完整迁移链；链路新增 `0004` 后该字面量必失效 → 改名 `test_plan_has_continuous_steps` 并追加 `("0004_2303_to_2304.sql", 2304)`；失败回滚测试的迁移副本目录补 `0004`（否则规划阶段即断链，测不到回滚） |
| [test_migrations.py](file:///d:/PaperProof/tests/test_migrations.py) | `db.SCHEMA_VERSION == 2303` → `== 2304`（2 处，目标版本变了）；失败回滚测试的迁移副本补 `0004`；`_make_2300_fixture` 增加反向还原新列/新索引 |
| [test_migration_2302.py](file:///d:/PaperProof/tests/test_migration_2302.py) | 同上：版本字面量 → 2304；失败测试副本补 `0004`；fixture 反向还原新列 |
| [test_schema.py](file:///d:/PaperProof/tests/test_schema.py) | `EXPECTED_INDEXES` 增加 `idx_reviews_in_response`（纯增量，原断言不动） |

> fixture 反向还原 `0004` 新列是必须的：`_make_2300_fixture` / `_make_2302_fixture` 都由**当前** `schema.sql` 建库再降级，否则迁移会报 `duplicate column name: in_response_to_review_id`（这是本轮实际遇到的失败，已修）。

---

## 3. Migration：内容、版本与回滚

**内容**（[0004_2303_to_2304.sql](file:///d:/PaperProof/database/migrations/0004_2303_to_2304.sql)）
```sql
ALTER TABLE reviews ADD COLUMN in_response_to_review_id INTEGER REFERENCES reviews(id);
CREATE INDEX idx_reviews_in_response
    ON reviews(in_response_to_review_id)
    WHERE in_response_to_review_id IS NOT NULL;
```
- 版本：`user_version 2303 → 2304`（由 `init_db` 在校验全部通过后写入）。
- 旧数据兼容：新列可空、无默认值 ⇒ **历史行该列为 NULL**，不改任何既有行。
- 失败：整条链在单一事务内，任一步失败整体回滚，`user_version` 保持 2303；`init_db` 先做 `VACUUM INTO` 备份（文件名含 `v2303`）。

**回滚**（[rollback/0004_2304_to_2303_rollback.sql](file:///d:/PaperProof/database/migrations/rollback/0004_2304_to_2303_rollback.sql)）
```sql
DROP INDEX idx_reviews_in_response;
ALTER TABLE reviews DROP COLUMN in_response_to_review_id;
```
- 方案选择：**DROP COLUMN，不重建表**。实测 SQLite 3.45.1 允许删除带内联外键的列，但**必须先删索引**，否则报 `error in index ... after drop column`。不重建表可避免触发器/唯一索引/外键被重建，也不会触发 `attachments.review_id` 的 `ON DELETE SET NULL`。
- 回滚后状态：`reviews` 恢复 14 列、`idx_reviews_in_response` 消失、`ux_reviews_round_action`/`ux_reviews_idem`/两个 append-only 触发器保持不变、`user_version = 2303`、`integrity_check=ok`、`foreign_key_check` 为空、数据行数不变。
- 脚本本身不写版本位（与正向迁移一致），由调用方在同一事务内写回 2303。已测试「回滚后再次正向迁移」成功，证明双向可执行、无残留。

---

## 4. Repository 接口与事件关联规则

**写入 / 查询**
| 接口 | 说明 |
|---|---|
| `insert_review(conn, ...)` | 追加事件；`created_at/updated_at` 由库默认值取同一时间戳 |
| `fetch_review(conn, id)` | 单条读取 |
| `fetch_by_idempotency_key(conn, key)` | 幂等回读 |
| `list_by_finding / list_by_document / list_by_project` | 按 Finding / 文档版本（经 `findings.document_id` 关联）/ 项目查询，按 `id` 升序即事件序 |
| `count_teacher_decisions(conn, finding_id)` | 轮次计算 |
| `fetch_finding(conn, id)` | 读取投影状态与归属（不放宽为整表读） |
| `validate_response_target(conn, project_id, finding_id, target_review_id)` | 关联校验（见下） |
| `update_finding_status(conn, id, new_status, expected_status)` | 投影更新，带乐观并发保护；返回 0 表示状态已被改动 |

**不提供** `update_review` / `delete_review` / upsert —— 已用测试断言接口面不含改删，数据库触发器仍是最终兜底。

**事件关联规则（外键只保证「记录存在」，其余靠校验）**
| 规则 | 由谁保证 |
|---|---|
| 被引用 review 存在 | FK `in_response_to_review_id → reviews(id)` |
| 被引用记录**确为学生回应**（`role='student' AND action_type='student_submission'`） | `validate_response_target` |
| 复核与回应**属同一 finding** | `validate_response_target` |
| **不跨项目** | `validate_response_target`（对比 review 行与 finding 的 `project_id`） |
| 无自指/非法链 | 隐含保证：新行 id 尚未产生；目标必须是 student_submission，教师结论不可能被引用为回应对象 |

**事件与投影同事务**（`db.write_transaction`，`BEGIN IMMEDIATE` + busy 重试 + 正式库守卫）
- `append_student_submission`：`open|awaiting_supplement` → `student_submitted`；`round_no = 已完成教师结论数 + 1`。
- `append_teacher_decision`：`student_submitted` → 映射（`cleared→closed_cleared`、`confirmed→closed_confirmed`、`need_more→awaiting_supplement`）；`round_no` 取被引用学生回应的轮次；`cleared/confirmed` 必须有理由；必须提供 `in_response_to_review_id`。
- 幂等：`idempotency_key = sha256(finding_id|role|action_type|round_no|payload_hash)`；重复提交返回既有事件（`created=False`），**幂等判定先于状态判定**（否则第一次成功后重试会被自身投影挡住）；同轮不同内容抛 `ReviewConflictError`，不覆盖。

---

## 5. 测试清单与完整结果

**新增（28 项）**
- 迁移正向：加列 + 加索引、历史行新列为 NULL、`integrity_check`/`foreign_key_check`、外键列表含自引用、备份名含 `v2303`、`user_version=2304`。
- 迁移幂等：二次 `initialize` 输出 `[SKIP]`。
- 迁移失败：注入失败语句 → 整体回滚，列/索引未残留、`user_version=2303`、数据不丢。
- 回滚：结构恢复、索引消失、既有索引与触发器未破坏、`integrity_check` 通过、数据保留、`user_version=2303`。
- 回滚后再次正向迁移成功。
- 写入/查询：`created_at == updated_at`、按 finding/document/project 查询。
- append-only：`UPDATE`/`DELETE` 均被触发器拒绝；接口面无改删。
- 关联校验：合法通过；不存在、跨 finding、跨项目、目标为教师结论 —— 全部拒绝。
- 学生提交：投影推进、空说明拒绝、closed 拒绝、不存在 finding 拒绝、同内容重复提交幂等（1 行）。
- 教师结论：`cleared/confirmed/need_more` 三种映射；`cleared` 缺理由拒绝；非 `student_submitted` 拒绝；跨 finding 目标拒绝。
- 完整往返：回应 A → 需补充 → 回应 B → 通过，事件序列 `[student,teacher,student,teacher]`、轮次 `[1,1,2,2]`、`in_response_to_review_id` 精确指向、历史回应未被覆盖。
- 冲突：同轮不同内容 `ReviewConflictError`，投影不变、事件数不变。
- 原子性：事件写入成功但投影失败（`update_finding_status` 返回 0）→ 整体回滚，0 条事件、状态仍 `open`。

**全量回归：446 passed，2 skipped，0 failed**（Python 3.11.9 / SQLite 3.45.1；全部隔离临时库或构造 fixture，未连接 `data/paperproof.db`）。

---

## 6. 未解决问题与风险

1. **`verify_projection()` / `projection_repairs` 未实现**（2B）：目前投影只靠同事务的乐观条件更新保证；历史漂移的检出不属本阶段。
2. **附件挂接未实现**（2B）：`attachments.review_id` 复用方案已确认，但「先落盘算 hash → 再进事务写元数据」的编排未写。
3. **`reviews` 的 `role/conclusion` CHECK 仍未加**（D-02 已确认暂缓）：目前靠服务层校验；若绕过服务层直接写库，可写入 `role='student'` 且 `conclusion` 非空的行。是否补 CHECK 需你决定。
4. **`closed_*` 终态无重开事件**（ADR-022 D-04 已定）：新证据只能靠新文档版本产生新 Finding。
5. 语义补充（幂等先于状态、教师轮次对齐、同轮冲突不覆盖）已写入 [ADR-023 §5](file:///d:/PaperProof/docs/decisions/ADR-023-student-response-attachment-audit.DRAFT.md)，**标注待批**。

---

## 7. 对 2B / 2C 的接口依赖

- **2B（学生回应/附件/教师复核闭环）**：直接调用 `review_service.append_student_submission` / `append_teacher_decision`；页面**不得**直写 `findings.status`。
- **2B 需要新增**：`verify_projection()`（只报告）、修复入口（写 `projection_repairs`）、附件落盘与 `attachment_repo`。
- **2C（固定 HTML 报告）**：时间线读取 `review_repo.list_by_finding` / `list_by_document`，教师结论的「审阅对象」取自 `in_response_to_review_id`；报告需要 `reviews.id` 的 `MAX` 作为 `review_event_watermark`。
