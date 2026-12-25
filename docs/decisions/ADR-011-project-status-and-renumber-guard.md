# ADR-011：项目级状态聚合（G1）与重排临时序号租约（G6）

- **状态：** G1 / G6 已决定、已实现、已通过自动化测试；迁移 2300→2301 已在真实库执行；迁移 2200→2300 已实现但仅构造 fixture 验证；O10 压测未执行
- **日期：** 2026-12-13
- **范围：** `projects` 状态表达、`"references".seq_no` 全量重排的临时状态与并发/回滚约束、结构版本 2300→2301
- **上位文档：** `PaperProof_2.3_PDR.md`（唯一基线，本 ADR 不修改其原文）
- **配套修订：** `docs/revisions/PaperProof_2.3_PDR_Addendum_01.md`

## 0. 验证状态分级

| 标记 | 含义 |
|---|---|
| 已决定 | 方案已确定并写入文档 |
| 已实现 | 代码/DDL 已落地 |
| 已测试通过 | 有自动化测试或真实命令输出作为证据 |
| 尚未测试 | 已实现但缺少对应证据，不得写成通过 |
| 待确认 | 需要用户或真实样本确认 |
| 已知限制 | 明确不做或当前无法覆盖的范围 |

---

## 1. G1：删除 `projects.status`

### 1.1 决策

1. **删除** `projects.status` 列，不维护单一生命周期状态。
2. 项目级状态由 `findings` 与 `report_snapshots` 按 PDR 13.6 聚合为五个只读事实：
   `awaiting_student`、`awaiting_teacher`、`teacher_review_completed`、`zero_findings`、`report_generated`。
3. 五个事实**可同时成立**，不得压缩成单一枚举；混合时必须并列显示各类数量。
4. 语义边界：
   - `zero_findings` ≠ 已复核 ≠ 审查通过；
   - `teacher_review_completed` 只表示存在 finding 且全部为 `closed_*`；
   - `report_generated` 只表示存在终版快照，不表示内容正确或已审核。
5. 聚合入口固定为 [project_repo.py](file:///d:/PaperProof/repositories/project_repo.py) 与 [project_service.py](file:///d:/PaperProof/services/project_service.py)，页面层不得自行推导。

### 1.2 依据

- PDR 8.3 将 `status` 的约束写成“CHECK 见 13.6”，但 13.6 定义的是五项汇总条件，不是枚举值；原列没有 CHECK，语义不成立。
- PDR 13.6 明确要求“混合时页面必须并列显示各类数量”，单列无法表达并存状态。
- 删除后不存在“项目状态落库但与 findings 不一致”的投影问题。

### 1.3 索引决策（EXPLAIN QUERY PLAN 实测）

原索引 `idx_projects_demo(is_demo, status)` 依赖被删列。实测（SQLite 3.45.1，构造数据）：

| 数据量 / demo 比例 | 查询 | 有 `(is_demo)` 索引 | 无索引 |
|---|---|---|---|
| 200,000 / 1% | `WHERE is_demo=1 ORDER BY id` | 8.19 ms，`SEARCH ... USING INDEX` | 15.95 ms，`SCAN` |
| 200,000 / 1% | `COUNT(*) WHERE is_demo=0` | 4.62 ms，覆盖索引 | 15.43 ms，`SCAN` |
| 200,000 / 50% | `WHERE is_demo=1 ORDER BY id` | 70.73 ms | 60.04 ms（索引更慢） |
| 200,000 / 50% | `COUNT(*) WHERE is_demo=0` | 2.93 ms，覆盖索引 | 15.69 ms，`SCAN` |
| 5,000 / 10% | 上述列表查询 | ≈1.51 ms | ≈1.57 ms |

结论：**保留单列 `idx_projects_demo(is_demo)`**，但不是机械替换：
MVP 中 demo 项目占比低、`projects` 写入极少，低选择性（高 demo 占比）下索引对整表列表反而更慢；
该索引主要服务 demo 隔离过滤与计数，不用于高选择性扫描。测试 [test_project_status.py](file:///d:/PaperProof/tests/test_project_status.py) 固化“查询计划使用该索引”的行为。

### 1.4 清理范围（已实现、已测试通过）

- `database/schema.sql`：删列、改索引。
- `database/migrations/0001_2300_to_2301.sql`：`DROP INDEX` → `ALTER TABLE ... DROP COLUMN` → 重建单列索引。
- `tests/conftest.py`、`tests/test_schema.py`、`tests/test_transactions.py`、`tests/test_environment_and_connection.py`：移除对 `status` 的写入。
- 新增 `tests/test_project_status.py`：16 个用例覆盖列不存在、索引计划、五事实、并存、项目隔离、未知项目。

---

## 2. G6：`renumber_guard` 与全量重排

### 2.1 决策

`renumber_guard` 是重排期间的一次性租约：

| 字段 | 约束 | 用途 |
|---|---|---|
| `document_id` | `PRIMARY KEY`，FK documents ON DELETE CASCADE | 同一 document 最多一个有效 guard |
| `operation_id` | NOT NULL | 与本次重排审计批次一致 |
| `token` | NOT NULL，`length(token) >= 32` | 应用层生成的随机值，用于同事务归属校验 |
| `created_at` | 默认 UTC 时间戳 | 留痕 |

配套触发器（已实现、已测试通过）：

1. `trg_renumber_guard_no_update`：禁止更新 guard。
2. `trg_renumber_guard_delete_requires_complete`：目标 document 仍有有效 `seq_no IS NULL` 行时禁止删除 guard。
3. `trg_refs_valid_required_insert` / `trg_refs_valid_required_update`：仅当**同一 document** 存在 guard 时允许临时 `seq_no=NULL`；无 guard 的普通 INSERT/UPDATE 仍拒绝；guard 不放宽其他 document；UPDATE 触发器只作用于 `document_id / seq_no / deleted_at`，不拦截无关字段更新，也不阻止软删除。

### 2.2 应用层与触发器的边界（必须按此表述）

- 应用层负责：生成 `operation_id` 与随机 `token`；在同一连接、同一 `BEGIN IMMEDIATE` 事务内创建 guard；校验 token 归属；提交前断言；删除 guard 并复查。
- 触发器负责：只读取 `OLD/NEW` 与库内 `renumber_guard`，控制“何时允许 NULL”“何时允许解除 guard”。
- **触发器无法读取或验证 Python 侧 token。** 本实现没有“连接级 token”机制，也不宣称触发器验证了 token。
- guard 写接口只在 [reference_service.py](file:///d:/PaperProof/services/reference_service.py) 内实现，不暴露给其他业务 Service。

### 2.3 重排事务顺序（已实现）

1. 确认连接已处于显式写事务；2. 校验 document 存在；3. 拒绝已有 guard；4. 生成 op/token；5. 建 guard；6. 按 `seq_no, id` 读取有效 references；7. 构造确定性 `old → new (1..m)` 映射；8. 校验无重复/无遗漏；9. 临时置 NULL；10. 逐条回填；11. 仅对 `old ≠ new` 写 `reference_number_changes`；12. `citation_sync='not_synced'` 并记录 operation_id；13. 重算 `reference_list_sync`；14. 校验连续唯一非 NULL；15. 校验其他 document 未变化；16. 校验审计行数与同步状态；17. 校验 token 后删除 guard；18. 复查无残留；19. 由 `write_transaction` 提交。任一步异常 → 整体回滚。

### 2.4 为什么不用负数临时编号

1. 负数仍是“看起来合法的编号”，任何事务外读取、导出或未来的快照读取都可能把 `-1` 显示给学生/教师；NULL 明确表示“临时不可用”。
2. 采用负数必须放宽 `seq_no` 的取值不变量、唯一索引与必填触发器，扩大允许状态面，增加绕过路径。
3. 负数需要额外的“全部替换完成”断言与审计过滤；NULL 天然被 PDR 9.4 的 `old_seq IS NOT NULL` 白名单排除。
4. PDR 9.3 明确写的是“临时置 `seq_no=NULL` 后回填”，负数属于偏离基线。
5. 现有部分唯一索引 `ux_refs_seq_active` 带 `seq_no IS NOT NULL` 条件，NULL 不参与唯一性，重排期间不会互相冲突。

### 2.5 并发与回滚依据

- 写事务统一 `BEGIN IMMEDIATE`，写者串行化；guard 额外防同 document 重入与异常残留。
- 重排失败由 `write_transaction` 回滚：编号、审计、两个同步状态、guard 一起复原，不会留下已提交 guard。
- guard 删除触发器保证“租约解除时编号已完整”，即使应用层遗漏断言也无法提交半完成状态（删除 guard 会失败）。
- 尚未执行真实多线程/多进程并发重排压测（O10 未执行，见 Addendum）。

### 2.6 已知限制

- `reference_list_sync` 完整重算依赖 DOCX 参考文献章节匹配（PDR 10.5），本轮未实现；重排后只能保守处理：原 `synced` 降为 `not_synced`，原 `unknown` 保持 `unknown`，**绝不**置 `synced`。
- 只实现全量重排；PDR 9.2 的末尾追加快路径尚未实现，属于后续阶段。
- 未实现连接级 token 机制（需要新的会话/连接上下文方案，未设计、未实现）。

---

## 3. 迁移 2300 → 2301

### 3.1 路径

1. 确认真实库 `data/paperproof.db` 的 `user_version=2300`（不是 2300 则停下，不猜测）。
2. `VACUUM INTO storage/backups/paperproof-<UTC>-v2300.bak`。
3. 迁移文件名编码 `<order>_<from>_to_<to>.sql`；`init_db` 校验迁移链，链断裂直接失败。
4. 整条迁移链在**单一事务**内执行；`PRAGMA integrity_check`、`foreign_key_check`、必需表/触发器、`projects.status` 不存在等检查全部通过后，才写 `user_version=2301` 并提交。
5. 任一步失败 → `ROLLBACK`，版本位、数据、G1/G6 对象均保持迁移前状态；禁止手工设置 `PRAGMA user_version=2301`。

### 3.2 真实执行证据（已测试通过）

- `[BACKUP] storage/backups/paperproof-20261213T110420366378Z-v2300.bak`
- `[MIGRATE] 0001_2300_to_2301.sql → 2301`
- `[OK] 迁移完成，schema_version=2301`
- 迁移后实测：14 张业务表（另有 `sqlite_sequence`）、19 个显式索引 + 4 个自动索引、22 个触发器，`integrity_check=ok`，`foreign_key_check=[]`，`--check-only` 返回 `problems=无`。

### 3.3 2.2 → 2.3（已实现，但仅构造 fixture 验证）

- 真实 2.2 需求基准为用户提供的 `PaperProof_2.2_PDR.md`（939 行，项目外部文档，不纳入仓库）。完整核对结论见 [ADR-012](file:///d:/PaperProof/docs/decisions/ADR-012-migration-2.2-to-2.3.md)。
- 2.2 PDR **没有列级 DDL**；也**没有** `next_seq_no`、`manual_decision*`、`document_id`、`deleted_at`、`role/is_current`、`ref_snapshots_json` 等字段。迁移按“无旧字段、无历史可迁移”处理，不删除、不伪造。
- 已实现 `2200→2300` 迁移（[0000_2200_to_2300.sql](file:///d:/PaperProof/database/migrations/0000_2200_to_2300.sql)），并接入 `init_db` 的 `from_to` 迁移链；主文档歧义/缺失时停止并输出人工清单。
- fixture 为**构造 fixture（基于 2.2 PDR 构造，非真实历史数据库）**；19 个迁移 A 测试通过，全链路 2200→2301 通过。
- **未关闭风险：完整历史链路仍未获真实 2.2 数据库验证。** fixture 通过不消除该风险。

---

## 4. 状态汇总

| 项 | 状态 |
|---|---|
| G1 删除 `projects.status` | 已决定 / 已实现 / 已测试通过 |
| G1 五事实聚合 | 已决定 / 已实现 / 已测试通过 |
| G1 索引取舍 | 已实测（EXPLAIN QUERY PLAN + 耗时），已决定保留单列索引 |
| G6 `renumber_guard` 结构 | 已实现 / 已测试通过 |
| G6 重排服务 | 已实现 / 已测试通过 |
| 触发器验证 token | 不可行，已明确边界 |
| `reference_list_sync` 完整重算 | 未实现（待 DOCX 章节匹配） |
| 末尾追加快路径 | 未实现 |
| 迁移 2300→2301 | 已实现 / 已测试通过 / 已在真实库执行 |
| 迁移 2200→2300 | 已实现 / 构造 fixture 测试通过 / **真实 2.2 库未验证** |
| 全链路 2200→2301 | 构造 fixture 已测试通过 |
| 真实 2.2 数据形态 | **未验证（未关闭风险）** |
| 多连接并发重排 / O10 压测 | 未执行（方案见 Addendum，参数待确认） |
