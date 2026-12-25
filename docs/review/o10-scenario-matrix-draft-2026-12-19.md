# O10 新场景矩阵草案（参数不冻结，2026-12-19）

- **状态：** 草案（DRAFT），未获批准；**任何参数均未冻结，不得据本文件执行正式 O10**。
- **性质：** 纯文档。本轮未执行 O10、未跑并发、未写库、未改代码/PDR/Addendum/既有 ADR、未 `git add/commit/reset`。
- **起始约束（C1）：** 不采用 §6.B 或 §6.H 作为正式矩阵（二者分别保留为“原始设计记录”“历史执行记录”）；场景 ID 见 [编号映射草案](computer:///D:/PaperProof/docs/review/o10-scenario-id-mapping-draft-2026-12-19.md)；H 项口径见 [H1–H7 核查表](computer:///D:/PaperProof/docs/review/o10-h1-h7-criteria-check-2026-12-19.md)。
- **字段口径说明：** 任务书要求“15 个字段”，其逐项列举为 14 项（ID／目标／H 项／前置库状态／数据规模／线程数／操作步骤／预期结果／核查 SQL／失败判定／证据要求／历史编号／未定参数／审批状态）。本草案按 **14 项列举字段 + 1 项补充字段“执行时点与目标库”** 共 15 个字段组织；“执行时点与目标库”是 H3/H6/H7 判定的必要项（核查表已指出历史文档缺此项）。如需改为其它第 15 项，请指示。
- **参数标记：** 「历史记录值」= 仅陈述 `de58486` 当时实际执行值，**不是**未来参数；「待决策」= 本轮不决定；「待核实」= 依据不足。

---

## 1. 全场景共用的前置条件与核查 SQL 库

### 1.1 前置条件（每个场景都必须满足）

| # | 前置条件 | 依据 |
|---|---|---|
| P-1 | 压测库为**独立导出副本**，绝对路径必须证明 ≠ `data/paperproof.db` | ADR-018 §4 第 2 项、Addendum-01 §6.A |
| P-2 | 副本 `PRAGMA user_version` 必须记录（历史为 `2301`；**当前候选为 `2302`**） | ADR-018 §5 第 3 项 |
| P-3 | 连接参数记录：`journal_mode`、`synchronous`、`busy_timeout`、`foreign_keys` | Addendum-01 §6.A |
| P-4 | 源真实库在 O10 前后记录：业务表行数、`reset_guard`、`renumber_guard`、`integrity_check`、`foreign_key_check`、`user_version`、主文件与侧车存在性/大小/mtime | ADR-018 §4 第 5 项、§6.3 |
| P-5 | **不得在真实库上清理 `renumber_guard`、不得对真实库执行任何写语句**；清理仅限副本 | 任务书 C3-H3；ADR-018 §6.4 |
| P-6 | 每场景开始前记录库文件 SHA256；结束后再记录 | ADR-018 §5 第 12 项 |

### 1.2 核查 SQL 库（沿用历史脚本原文，**未冻结**，逐条对应 H 项）

| SQL ID | 用途 | SQL（原文照录，未改写） | 来源 |
|---|---|---|---|
| `S-H1` | 有效编号重复 | `SELECT COUNT(*) FROM (SELECT 1 FROM "references" WHERE deleted_at IS NULL AND seq_no IS NOT NULL GROUP BY document_id, seq_no HAVING COUNT(*)>1)` | `o10_runner.py` `_check_db`；与 §6.C 第 1 条一致 |
| `S-H2` | 编号不连续/NULL | `SELECT COUNT(*) FROM (SELECT document_id FROM "references" WHERE deleted_at IS NULL GROUP BY document_id HAVING SUM(seq_no IS NULL)>0 OR MIN(seq_no)<>1 OR MAX(seq_no)<>COUNT(*) OR COUNT(DISTINCT seq_no)<>COUNT(*))` | 同上；**空文档（有效行 0）不计失败**（NULL 语义） |
| `S-H3` | Guard 残留 | `SELECT COUNT(*) FROM renumber_guard` | 同上；§6.C 第 5 条 |
| `S-H5` | 重复审计 | `SELECT COUNT(*) FROM (SELECT 1 FROM reference_number_changes GROUP BY operation_id, reference_id, old_seq, new_seq HAVING COUNT(*)>1)` | 同上；§6.C 第 3 条前半 |
| `S-H6` | 完整性 | `PRAGMA integrity_check` | 同上；§6.C 第 10 条 |
| `S-H7` | 外键 | `PRAGMA foreign_key_check` | 同上；§6.C 第 6 条 |
| `S-H4a` | 单 operation 审计行数 | `SELECT COUNT(*) FROM reference_number_changes WHERE operation_id = ?`（与**已记录**的服务返回值 `changed_count` 比对） | 同上；§6.C 第 3 条后半 |
| `S-H4b` | 目标文档同步态 | `SELECT citation_sync, citation_sync_operation_id FROM documents WHERE id = ?`（须 `not_synced` 且 operation_id 属于成功 operation 集合） | 同上 |
| `S-EXTRA1` | 历史脚本额外检查（文档未列） | `SELECT COUNT(*) FROM "references" WHERE deleted_at IS NULL AND document_id IS NULL` | `_check_db.active_missing_document` |
| `S-EXTRA2` | 历史脚本额外检查（文档未列） | `SELECT COUNT(*) FROM "references" r JOIN documents d ON d.id=r.document_id WHERE r.deleted_at IS NULL AND d.citation_sync='synced' AND d.citation_sync_operation_id IS NOT NULL` | `_check_db.refs_citation_synced_after_renumber` |

**重要限制（不得误读）：** `S-H4a` 是“服务返回值 vs 同一事务写入的审计表行数”，**不是**独立事实源；`S-H5` 的唯一性只有**查询级**保障，库内无唯一索引（见核查表 H4/H5）。

---

## 2. 场景 1 · `O10-RW-READ90-WRITE10-P1`

| # | 字段 | 内容 |
|---|---|---|
| 1 | 唯一场景 ID | `O10-RW-READ90-WRITE10-P1` |
| 2 | 场景目标 | 单进程读多写少下的短事务写延迟与成功率基线 |
| 3 | 对应 H 项 | H1、H2、H3、H5、H6、H7（**不涉及** H4：本场景不执行重排，无审计写入） |
| 4 | 前置数据库状态 | P-1～P-6；库内已有 N 文档 × 每文档 M 有效文献、编号连续；`renumber_guard` 空；无进行中事务 |
| 5 | 测试数据规模 | **待决策**（历史记录值：1,000 文献 = 20 文档 × 50、20 项目；50,000 文献 = 1,000 文档 × 50、1,000 项目；**历史无 findings**） |
| 6 | 并发线程数 | **待决策**（历史记录值：2 / 4 / 8 / 16，各跑一遍；ADR-018 §7.2 A-2 已指出与 §6.G.3“S1 固定 4 线程”冲突） |
| 7 | 操作步骤 | ① 预热（历史 50 ops/线程，不计入统计）；② 正式 R 轮（历史 3 轮）；③ 每线程按读 90% / 写 10% 抽样：读 = 按 `(document_id, seq_no)` 取 `raw_text`；写 = `write_transaction` 内单条 `INSERT INTO projects(title, is_demo)`；④ 每场景结束执行 `S-H1/S-H2/S-H3/S-H5/S-H6/S-H7/S-EXTRA1/S-EXTRA2` |
| 8 | 预期结果 | `success_rate` 记录值（**不设通过线**）；H1/H2/H3/H5/H6/H7 达标值：0 / 0 / 0 / 0 / `ok` / 空；`retries`、`BUSY*` 计数如实记录 |
| 9 | 数据库核查 SQL | `S-H1`、`S-H2`、`S-H3`、`S-H5`、`S-H6`、`S-H7`、`S-EXTRA1`、`S-EXTRA2`（时点见字段 15） |
| 10 | 失败判定条件 | 任一 H 项判定值不达标即场景失败；出现未归类的系统错误且未定位即失败；**性能数字不构成失败条件**（ADR-018 §3.1） |
| 11 | 原始证据要求 | 每场景每并发一份原始 JSON（含 `raw_latencies_ms`、`rounds_detail`、`errors`、`check`）；进程退出码；stdout/stderr 原文；库文件 SHA256；开始/结束时间（UTC） |
| 12 | 对应历史场景编号 | §6.B **S1**；§6.H **S1**；文件 `s1_{1000,50000}_t{2,4,8,16}.json` |
| 13 | 尚未确定的参数 | 线程数、每线程 ops、预热数、轮次、数据规模、读占比精确值、写目标表语义（`projects` 还是 `references`）、是否保留 NORMAL 对照 |
| 14 | 审批状态 | **未审批**（草案） |
| 15 | 执行时点与目标库 | H 项检查时点：**待决策**（历史为“每场景 3 轮结束后一次”，§6.C 要求“每轮结束后”）；目标库：**压测副本**（不得为真实库） |

---

## 3. 场景 2 · `O10-RW-READ10-WRITE90-P1`

| # | 字段 | 内容 |
|---|---|---|
| 1 | 唯一场景 ID | `O10-RW-READ10-WRITE90-P1` |
| 2 | 场景目标 | 单进程写主导下的锁等待吸收、重试路径与成功率 |
| 3 | 对应 H 项 | H1、H2、H3、H5、H6、H7 |
| 4 | 前置数据库状态 | 同场景 1 |
| 5 | 测试数据规模 | **待决策**（历史记录值同场景 1） |
| 6 | 并发线程数 | **待决策**（历史记录值：2/4/8/16） |
| 7 | 操作步骤 | 同场景 1，读占比改为 10%（历史 0.1）；每场景结束执行核查 SQL 集合 |
| 8 | 预期结果 | 同场景 1；另须单独统计 `BUSY` / `BUSY_SNAPSHOT` / `LOCKED` 与业务拒绝数（§6.D） |
| 9 | 数据库核查 SQL | `S-H1`、`S-H2`、`S-H3`、`S-H5`、`S-H6`、`S-H7`、`S-EXTRA1`、`S-EXTRA2` |
| 10 | 失败判定条件 | 同场景 1；另：把业务拒绝混入系统错误率即判定口径错误（§6.D） |
| 11 | 原始证据要求 | 同场景 1；另须保留 `errors` 分类计数与 `sqlite_errorname` 原文 |
| 12 | 对应历史场景编号 | §6.B **S3**；§6.H **S2**（**编号冲突**）；文件 `s2_*`；NORMAL 对照 `s2n_*_t8.json` |
| 13 | 尚未确定的参数 | 同场景 1；另：是否保留 NORMAL 对照（历史 1 组，仅性能参考）；重试是否会被触发（历史负载下为 0 次） |
| 14 | 审批状态 | **未审批**（草案） |
| 15 | 执行时点与目标库 | 同场景 1（待决策 / 副本） |

---

## 4. 场景 3 · `O10-RW-BAL50-P1`

| # | 字段 | 内容 |
|---|---|---|
| 1 | 唯一场景 ID | `O10-RW-BAL50-P1` |
| 2 | 场景目标 | 单进程 50/50 均衡负载（“常见页面负载”） |
| 3 | 对应 H 项 | H1、H2、H3、H5、H6、H7 |
| 4 | 前置数据库状态 | 同场景 1 |
| 5 | 测试数据规模 | **待决策**（**历史无此场景执行记录**） |
| 6 | 并发线程数 | **待决策**（§6.B 记为 1×8） |
| 7 | 操作步骤 | 同场景 1，读占比 50% |
| 8 | 预期结果 | 同场景 1 |
| 9 | 数据库核查 SQL | 同场景 1 |
| 10 | 失败判定条件 | 同场景 1 |
| 11 | 原始证据要求 | 同场景 1 |
| 12 | 对应历史场景编号 | §6.B **S2**；§6.H **无对应**（历史 `s2_*` 实为 10/90 高写）→ **无历史执行证据** |
| 13 | 尚未确定的参数 | 全部（线程数、ops、轮次、规模） |
| 14 | 审批状态 | **未审批**（草案）；是否纳入门禁**待决策** |
| 15 | 执行时点与目标库 | 待决策 / 副本 |

---

## 5. 场景 4 · `O10-RW-BAL50-P2`

| # | 字段 | 内容 |
|---|---|---|
| 1 | 唯一场景 ID | `O10-RW-BAL50-P2` |
| 2 | 场景目标 | 多进程 50/50 均衡负载下的跨进程锁竞争 |
| 3 | 对应 H 项 | H1、H2、H3、H5、H6、H7 |
| 4 | 前置数据库状态 | 同场景 1；另需确认两个子进程使用**同一副本路径**且各自建连 |
| 5 | 测试数据规模 | **待决策**（历史记录值同场景 1 两档） |
| 6 | 并发线程数 | **待决策**（历史记录值：2 进程 × 4 线程；§6.G.3“S4 固定 8 线程”口径需对齐） |
| 7 | 操作步骤 | ① 父进程启动 P 个子进程；② 每子进程执行同场景 1 的混合负载；③ 合并各子进程**原始延迟样本**后重新计算分位值（不取摘要最大值）；④ 核查 SQL 集合 |
| 8 | 预期结果 | 合并后 H 项达标；子进程退出码全部记录；`success_rate` 为合并值 |
| 9 | 数据库核查 SQL | `S-H1`、`S-H2`、`S-H3`、`S-H5`、`S-H6`、`S-H7`、`S-EXTRA1`、`S-EXTRA2` |
| 10 | 失败判定条件 | 任一子进程非 0 退出且未定位；H 项不达标；分位值用“取子进程最大摘要”代替原始样本合并即口径错误 |
| 11 | 原始证据要求 | 父汇总 + **每个子进程**原始 JSON 与退出码；进程启动命令原文；库文件 SHA256 |
| 12 | 对应历史场景编号 | §6.B **S4**；§6.H **S3**（**编号冲突**）；文件 `mp_*.json`、`mp_child_{0,1}.json` |
| 13 | 尚未确定的参数 | 进程数、每进程线程数、ops、轮次、规模、是否含 NORMAL 对照 |
| 14 | 审批状态 | **未审批**（草案） |
| 15 | 执行时点与目标库 | 待决策 / 副本 |

---

## 6. 场景 5 · `O10-RN-MULTIDOC`

| # | 字段 | 内容 |
|---|---|---|
| 1 | 唯一场景 ID | `O10-RN-MULTIDOC` |
| 2 | 场景目标 | 并发重排**不同**文档：编号守恒、互不波及、审计归属正确 |
| 3 | 对应 H 项 | H1、H2、H3、H4、H5、H6、H7 |
| 4 | 前置数据库状态 | 副本内至少有 K 个文档，每文档有可确定顺序的有效编号；`renumber_guard` 空；记录重排前每文档有效编号映射（用于事后复核 `old_seq`） |
| 5 | 测试数据规模 | **待决策**（**历史无此场景**；§6.B 记为“全量重排 ≥50 文献/文档、每线程 50 ops”） |
| 6 | 并发线程数 | **待决策**（§6.B 记为 1×4） |
| 7 | 操作步骤 | ① 为每个线程分配**不同**目标文档；② 每线程循环调用重排服务（`manual_reorder`）；③ 记录每次返回的 `operation_id` 与 `changed_count`；④ 结束后执行核查 SQL 集合 + 跨文档编号守恒比对（重排前后其他文档编号映射不变） |
| 8 | 预期结果 | 每次重排要么完整成功、要么明确业务拒绝；任何文档编号零交错、零重复；其他文档编号映射零变化 |
| 9 | 数据库核查 SQL | `S-H1`～`S-H7` + `S-H4a` + `S-H4b`；另需"每 operation 审计行数 = 该次 `changed_count`"逐 operation 查询；另需"重排前后其他 document 有效编号映射不变"比对（历史脚本内为服务内断言 `others_before == others_after`，能否用 SQL 独立复核**待核实**） |
| 10 | 失败判定条件 | H1/H2/H3/H5/H6/H7 不达标；任一 operation 审计行数 ≠ 记录值；其他文档编号发生变化 |
| 11 | 原始证据要求 | 每 operation 的 `operation_id` + `changed_count` 原始记录（**必须先记录**，否则 H4 无法复核）；原始延迟样本；库文件 SHA256；SQL 输出原文 |
| 12 | 对应历史场景编号 | §6.B **S5**；§6.H **无**（缺号）→ **无历史执行证据**；历史脚本无多文档重排子命令 |
| 13 | 尚未确定的参数 | 全部；另：是否需新增驱动能力（多文档并发重排）属**实现范围待决策** |
| 14 | 审批状态 | **未审批**（草案）；是否纳入门禁**待决策** |
| 15 | 执行时点与目标库 | 待决策 / 副本 |

---

## 7. 场景 6 · `O10-RN-SAMEDOC`

| # | 字段 | 内容 |
|---|---|---|
| 1 | 唯一场景 ID | `O10-RN-SAMEDOC` |
| 2 | 场景目标 | 并发重排**同一**文档：guard 冲突/串行化、编号零交错、审计与同步态一致 |
| 3 | 对应 H 项 | H1、H2、H3、H4、H5、H6、H7 |
| 4 | 前置数据库状态 | 副本内目标文档有效编号**可确定顺序**；建议含“编号有空档”的夹具以产生真实变更（历史做法：`2,4,…,100`，属测试夹具，不是产品接口）；`renumber_guard` 空 |
| 5 | 测试数据规模 | **待决策**（历史记录值：目标文档 50 条有效文献；1,000/50,000 两档库） |
| 6 | 并发线程数 | **待决策**（历史记录值：4） |
| 7 | 操作步骤 | ① 预热与正式使用**不同**文档（避免预热消耗空档）；② 每线程循环调用重排服务；③ 记录 `operation_id`、`changed_count`、`RenumberGuardConflict` 计数；④ 结束后执行核查 SQL 集合 + 末态 `citation_sync` 归属检查 |
| 8 | 预期结果 | 全部成功或明确业务拒绝；`RenumberGuardConflict` 计数如实记录（历史为 0，原因：`BEGIN IMMEDIATE` 已串行化）；审计行数逐 operation 相符；目标文档 `citation_sync='not_synced'` 且 operation_id 属于成功集合 |
| 9 | 数据库核查 SQL | `S-H1`～`S-H7` + `S-H4a`（逐 operation）+ `S-H4b`（目标文档） |
| 10 | 失败判定条件 | 任一 H 项不达标；审计行数不符；`citation_sync` 仍为 `synced` 而存在 operation_id；出现编号交错 |
| 11 | 原始证据要求 | 每次重排的 `operation_id`/`changed_count` 原始记录；`RenumberGuardConflict` 计数与异常原文；原始延迟样本；库文件 SHA256 |
| 12 | 对应历史场景编号 | §6.B **S6**；§6.H **S4**（**编号冲突**）；文件 `rn_{1000,50000}.json` |
| 13 | 尚未确定的参数 | 线程数、ops、预热数、轮次、目标文档条数、夹具构造方式、是否保留幂等重排（0 变更）用例 |
| 14 | 审批状态 | **未审批**（草案） |
| 15 | 执行时点与目标库 | 待决策 / 副本 |

---

## 8. 场景 7 · `O10-AP-END`

| # | 字段 | 内容 |
|---|---|---|
| 1 | 唯一场景 ID | `O10-AP-END` |
| 2 | 场景目标 | 并发末尾追加：不改已有编号、不触发全量重排、不修改 `citation_sync`、不产生重排审计行 |
| 3 | 对应 H 项 | H1、H2、H3、H5、H6、H7（H4 仅需“零审计行/零部分提交”的否定式核查） |
| 4 | 前置数据库状态 | 副本内目标文档编号**必须从 1 开始连续**（末加快路径前置）；`renumber_guard` 空；记录追加前 `citation_sync` 与其 operation_id |
| 5 | 测试数据规模 | **待决策**（**历史无此场景**；§6.B 记为每线程 100 ops） |
| 6 | 并发线程数 | **待决策**（§6.B 记为 1×4） |
| 7 | 操作步骤 | ① 每线程循环调用**末尾追加**接口；② 记录每次返回；③ 结束后核查编号连续、末态编号最大值 = 原最大值 + 追加成功数、`citation_sync` 与 operation_id 是否按 PDR 9.2 保持 |
| 8 | 预期结果 | 编号连续且无重复；已有编号零变化；`citation_sync` 保持原值；`reference_number_changes` 无 `reason='manual_reorder'` 的新行 |
| 9 | 数据库核查 SQL | `S-H1`、`S-H2`、`S-H3`、`S-H5`、`S-H6`、`S-H7`；另需：`SELECT COUNT(*),MAX(seq_no) FROM "references" WHERE document_id=? AND deleted_at IS NULL`；`SELECT citation_sync, citation_sync_operation_id FROM documents WHERE id=?`；`SELECT COUNT(*) FROM reference_number_changes WHERE document_id=? AND reason='manual_reorder'` |
| 10 | 失败判定条件 | 编号出现重复/空档；已有编号被改；`citation_sync` 被写成 `not_synced`（若 PDR 9.2 要求保持）；出现重排审计行 |
| 11 | 原始证据要求 | 接口返回原始记录；追加成功计数；原始延迟样本；库文件 SHA256；SQL 输出原文 |
| 12 | 对应历史场景编号 | §6.B **S7**；§6.H **未执行**（“冻结基线无 append 接口”，未用替代测试顶替）→ 无历史执行证据 |
| 13 | 尚未确定的参数 | 全部；另：**当前工作区存在 `append_reference`（`services/reference_service.py:355`，未提交）**，是否以该实现为判定对象**待决策**（需先冻结接口与验收口径） |
| 14 | 审批状态 | **未审批**（草案）；是否纳入本轮门禁**待决策** |
| 15 | 执行时点与目标库 | 待决策 / 副本 |

---

## 9. 场景 8–10 · `O10-CRASH-PRE-COMMIT` / `O10-CRASH-MID-COMMIT` / `O10-CRASH-POST-COMMIT`

三个场景共用同一套字段，差异只在“强杀时点”与“期望落盘行数”。为避免重复，按字段逐条给出三列对照。

| # | 字段 | `O10-CRASH-PRE-COMMIT` | `O10-CRASH-MID-COMMIT` | `O10-CRASH-POST-COMMIT` |
|---|---|---|---|---|
| 1 | 唯一场景 ID | `O10-CRASH-PRE-COMMIT` | `O10-CRASH-MID-COMMIT` | `O10-CRASH-POST-COMMIT` |
| 2 | 场景目标 | `COMMIT` 前强杀 → 期望 0 行落盘 | `COMMIT` 执行中强杀 → 期望原子（0 或全量） | `COMMIT` 返回后、客户端确认前强杀 → 期望全量保留 |
| 3 | 对应 H 项 | H3、H6、H7（+ 九条“异常退出后已提交数据丢失”，**不入 H1–H7**） | 同左 | 同左 |
| 4 | 前置数据库状态 | 每轮从**干净副本**复制（不得复用上一轮），`-wal`/`-shm` 先清理；记录基线 SHA256 | 同左 | 同左 |
| 5 | 测试数据规模 | **待决策**（历史记录值：每轮 20,000 行、50k 基线库；合计 20 轮 = 7/6/7） | 同左 | 同左 |
| 6 | 并发线程数 | 子进程数 **待决策**（§6.B 记 2×1，历史上实际为单子进程逐轮强杀） | 同左 | 同左 |
| 7 | 操作步骤 | ① 子进程 `BEGIN IMMEDIATE` + 批量 INSERT；② 打印 `READY` 后父进程 `kill`；③ 重新打开库检查 | ① 子进程执行 `COMMIT` 前打印 `COMMITTING`；② 父进程立即 `kill`（历史延迟约 1 ms）；③ 重新打开检查 | ① 子进程打印 `COMMITTING` → `COMMIT` 返回后打印 `COMMITTED <ms>`；② 父进程 `kill`；③ 重新打开检查 |
| 8 | 预期结果 | 行数 = 0；`integrity_check=ok`；`foreign_key_check` 空；`renumber_guard=0`；重开 `journal_mode=wal` | 行数 ∈ {0, 全量}；其余同左 | 行数 = 全量；其余同左 |
| 9 | 数据库核查 SQL | `PRAGMA integrity_check`；`PRAGMA foreign_key_check`；`SELECT COUNT(*) FROM renumber_guard`；`SELECT COUNT(*) FROM projects WHERE title LIKE ?`（按前缀限定本次轮次）；`PRAGMA journal_mode` | 同左 | 同左 |
| 10 | 失败判定条件 | 出现 1～全量-1 的“部分提交”；guard 残留；`integrity_check` 非 `ok`；外键违规；`journal_mode` 非 `wal`（**是否把 `journal_mode` 列为失败条件待决策**） | 同左 | 行数 < 全量 |
| 11 | 原始证据要求 | 每轮：崩溃前库副本、强杀前 `-wal`/`-shm` 状态、子进程 stdout（含标记行）、父进程强杀时间差、重开后的 SQL 输出原文、退出码/信号 | 同左 | 同左 |
| 12 | 对应历史场景编号 | §6.B **S8**；§6.H **S6**（**编号冲突**）；`kill_50000.json` → `mode=before`（7 轮） | 同（`mode=during`，6 轮） | 同（`mode=after`，7 轮） |
| 13 | 尚未确定的参数 | 总轮数、行数、子进程数、强杀延迟策略（历史“`READY` 后 50 ms”“`COMMITTING` 后 1 ms”固定值）、是否覆盖 `synchronous` 变体 | 同左 | 同左 |
| 14 | 审批状态 | **未审批**（草案） | 未审批（草案） | 未审批（草案） |
| 15 | 执行时点与目标库 | 每轮结束（H3/H6/H7 必检）；目标库 = 当轮副本 | 同左 | 同左 |

**限制（强制记录）：** 进程强杀 ≠ 断电；历史上未测试掉电场景，本矩阵亦不得据其结果外推断电语义。

---

## 10. 场景 11 · `O10-IDEM-DUP`

| # | 字段 | 内容 |
|---|---|---|
| 1 | 唯一场景 ID | `O10-IDEM-DUP` |
| 2 | 场景目标 | 同一 `idempotency_key` 重复提交只产生一条业务结果（§6.G.1 九条之一，**不属 H1–H7**） |
| 3 | 对应 H 项 | 无直接对应（H1–H7 不含此项，ADR-018 §3.4）；仅间接影响 H6/H7 的库一致性 |
| 4 | 前置数据库状态 | 副本；业务唯一键/幂等键可写入（`reviews(idempotency_key)` 存在部分唯一索引，其他表**待核实**） |
| 5 | 测试数据规模 | **待决策**（历史无记录） |
| 6 | 并发线程数 | **待决策**（历史无记录） |
| 7 | 操作步骤 | ① 用同一幂等键并发/重放提交；② 记录每次返回与错误分类；③ 核查业务表行数 |
| 8 | 预期结果 | 业务结果行数 = 1；重复提交返回既有结果或明确业务拒绝，不产生第二条业务结果 |
| 9 | 数据库核查 SQL | 按业务唯一键 `SELECT COUNT(*) ... GROUP BY <幂等键>` 必须 ≤ 1；`PRAGMA integrity_check`；`PRAGMA foreign_key_check`（具体 SQL **待决策**，本轮不新写业务 SQL） |
| 10 | 失败判定条件 | 出现两条及以上业务结果；错误被误计为系统错误 |
| 11 | 原始证据要求 | 每次提交的键、返回、错误码原文；最终表行数 SQL 输出；库文件 SHA256 |
| 12 | 对应历史场景编号 | **无**（§6.B/§6.H 均无此场景） |
| 13 | 尚未确定的参数 | 覆盖哪些业务表/接口；幂等键语义；并发度；是否与 H 项分开出报告（ADR-018 §3.4 要求分开） |
| 14 | 审批状态 | **未审批**（草案）；是否纳入门禁**待决策** |
| 15 | 执行时点与目标库 | 待决策 / 副本 |

---

## 11. 矩阵层面的未决参数汇总（不冻结）

| # | 参数 | 历史记录值（仅陈述） | 冲突/风险 | 状态 |
|---|---|---|---|---|
| Q-1 | 线程数 | S1/S2 各 2/4/8/16；多进程 2×4；重排 4 | §6.G.3 记“S1/S3/S4 固定 4/8/8”，与 §6.H 不一致 | 待决策 |
| Q-2 | 每线程 ops | 200（S1/S2）、100（多进程）、20（重排） | 历史脚本的“写”= 插 `projects` 行，**不是**写 `references` | 待决策 |
| Q-3 | 预热 | 50/线程（重排为 50 次/线程，另起文档） | §6.E 记“每场景先跑 50 次/线程” | 待决策 |
| Q-4 | 轮次 | 3 轮正式（强杀 20 轮，7/6/7） | — | 待决策 |
| Q-5 | 数据规模 | 1,000 / 50,000 文献；每文档 50；每文档 1 项目；**无 findings** | §6.A/§6.G.3 记“5 项目×200 文献、200 findings”与“1 项目×50,000、10,000 findings”，与实际脚本不符 | 待决策 + 待核实 |
| Q-6 | 读写比 | 0.9 / 0.1 / 0.5 | §6.B 的“50/50 单进程”历史未执行 | 待决策 |
| Q-7 | `synchronous` | FULL（正式）+ NORMAL（1 组对照） | NORMAL 仅性能参考，不作验收 | 待决策 |
| Q-8 | 随机种子 | `20261213`（脚本内固定）；`projects` 标题用 `uuid4` | 可复现性受 `uuid4` 影响 | 待决策 |
| Q-9 | 检查时点 | 每场景 3 轮结束后一次（强杀每轮） | §6.C 要求“每轮结束后”；两处冲突 | 待决策 |
| Q-10 | 性能阈值 | §6.G.2 建议值（全部“待批准”） | ADR-018 §3.1 明确性能不作门禁 | 待决策 |
| Q-11 | 证据目录 | 历史 `<LOCAL_TEMP>/o10/results/` | ADR-018 §5 改为 `<LOCAL_CONTROLLED_DIR>/o10/results/<candidate-id>/`，且不纳入 Git | 已决策（位置）/ 本轮不执行备份 |
