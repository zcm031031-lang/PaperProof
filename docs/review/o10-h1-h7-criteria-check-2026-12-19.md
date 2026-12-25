# O10 H1–H7 统计口径核查表（只读核查，2026-12-19）

- **状态：** 核查记录（草案级），未生效；不作为执行依据。
- **性质：** 纯文档。本轮未执行 O10、未跑并发、未改代码/数据库/PDR/Addendum/既有 ADR、未 `git add/commit/reset`、未打开真实库。
- **核查对象：**
  1. Addendum-01 §6.C（数据正确性检查原文）、§6.H（历史执行断言）；
  2. 历史脚本 [o10_runner.py](file:///C:/Users/Lenovo/AppData/Local/Temp/o10_runner.py)（33,551 B，SHA256 `776EBE78…41AE`）与 [run_matrix.py](file:///C:/Users/Lenovo/AppData/Local/Temp/o10/run_matrix.py)、25 份结果文件；
  3. 当前候选代码：[schema.sql](file:///D:/PaperProof/database/schema.sql)、[reference_service.py](file:///D:/PaperProof/services/reference_service.py)、[db.py](file:///D:/PaperProof/database/db.py)。
- **事实分级：** 【已确认事实】/【历史执行记录】/【本轮实际检查结果】/【推断】/【未验证】/【待决策】。
- **关联文档：** [历史证据查找报告](computer:///D:/PaperProof/docs/review/o10-historical-evidence-search-report-2026-12-19.md)、[编号映射草案](computer:///D:/PaperProof/docs/review/o10-scenario-id-mapping-draft-2026-12-19.md)、[新场景矩阵草案](computer:///D:/PaperProof/docs/review/o10-scenario-matrix-draft-2026-12-19.md)。

---

## 0. 总览

| 门槛 | §6.C 与 §6.H 是否一致 | 与历史脚本实际实现是否一致 | 当前能否判“口径已冻结” | 主要未解决项 |
|---|---|---|---|---|
| H1 零重复编号 | **不一致**（§6.H 省略过滤条件） | 脚本 = §6.C（含过滤） | **否** | 正式统计范围未确认；索引使异常态不可构造 |
| H2 零编号不连续 | 表面一致，**但“有效行”与空文档 NULL 语义未写明** | 一致（脚本排除 `deleted_at` 非空行） | **否** | 有效行定义、空文档判定未入正式条文 |
| H3 零 Guard 残留 | 对象一致，**时点不一致** | 脚本 = §6.H（每场景） | **否** | 每轮 vs 每场景未决；真实库 Guard 不得清理需入条文 |
| H4 零部分提交 | **断言方式不同** | 脚本 = §6.H（数量+归属），非 §6.C 的存在性断言 | **否** | `changed_count` 无独立事实源，只能弱复核 |
| H5 零重复审计 | 一致 | 一致（仅查询级） | **否** | 无唯一索引兜底，不得表述为数据库保证 |
| H6 `integrity_check=ok` | **时点不一致**，目标库未逐项写明 | 脚本 = 每场景；目标库=副本 | **否** | 时点、目标库需入条文 |
| H7 `foreign_key_check` 空 | 同 H6 | 同 H6 | **否** | 同 H6 |

**统一结论：** H1–H7 的**门槛名称与“必须值”**已明确（ADR-018 §2）；但**统计口径（范围/时点/对象/复核方式）没有任何一项达到“可冻结”状态**。ADR-018 §7.2 的“待核实”标记在取得脚本后**可以部分收窄**（H1 的过滤条件、H2 的空文档语义、H3 的时点、H6/H7 目标库均有脚本级答案），但**不能据此直接冻结**，因为脚本本身不是批准标准，且与 §6.C 仍有冲突。

---

## 1. H1 · 零重复编号

| 维度 | 内容 | 等级 |
|---|---|---|
| §6.C 原文 | “每轮结束后……① 重复编号：`SELECT document_id, seq_no, COUNT(*) FROM "references" WHERE deleted_at IS NULL AND seq_no IS NOT NULL GROUP BY 1,2 HAVING COUNT(*)>1` 必须为空” | 【已确认事实】 |
| §6.H 断言 | “按 `(document_id, seq_no)` 分组 `HAVING COUNT(*)>1`”——**未写过滤条件** | 【已确认事实】 |
| 脚本实际实现 | `o10_runner.py` `_check_db`：`SELECT COUNT(*) FROM (SELECT 1 FROM "references" WHERE deleted_at IS NULL AND seq_no IS NOT NULL GROUP BY document_id, seq_no HAVING COUNT(*)>1)` → **与 §6.C 逐字一致** | 【本轮实际检查结果】 |
| 子问题 1：§6.C 与 §6.H 过滤条件是否一致 | **不一致**（§6.H 文字缺过滤）。实际执行口径 = §6.C。属**文档表述缺陷**，不是脚本偏差 | 【已确认事实】 |
| 子问题 2：`deleted_at IS NULL AND seq_no IS NOT NULL` 是否属正式统计范围 | 该谓词是 §6.C 第 1 条的正式范围；它**恰好等于** `ux_refs_seq_active` 的谓词（`schema.sql:142–144`）。→ 建议确认为正式范围 | 【待决策】 |
| 子问题 3：`ux_refs_seq_active` 是否影响异常数据构造 | **影响，且是决定性的**：正常写入路径下不可能存在“同文档同 seq 的两条有效行”（违反即 `SQLITE_CONSTRAINT_UNIQUE` 2067）。要构造 H1 的失败样本，必须删索引、改库文件或关闭约束。历史脚本**无任何绕过用例**（无删索引、无 `PRAGMA writable_schema`、无直接改文件的步骤） | 【已确认事实】 |
| 推论 | 因唯一索引与 H1 谓词同谓词，**H1 在正常路径下结构性恒为 0**，检测力≈0；并发重排若出错会以约束错误（而非重复行）暴露。这点必须在 O10 报告中写明，否则“H1=0”会被误读为“并发正确性已验证” | 【推断】 |
| 子问题 4：测试 SQL 是否覆盖边界 | **未覆盖**：① 无 `deleted_at` 非空 + 同 seq 的边界；② 无 `seq_no IS NULL` 与重复混合的边界；③ 无“跨文档同 seq”（应不算重复，谓词正确但无专门用例）；④ 无绕过约束的负向用例；⑤ 无“索引缺失时的检测行为”用例 | 【本轮实际检查结果】 |
| 当前候选结构事实 | `ux_refs_seq_active`（`database/schema.sql:142–144`）仍存在；`ix_refs_doc_active`（`:145–147`）非唯一 | 【已确认事实】 |
| 判定 | **口径未冻结**；“H1=0”在历史执行中成立，但其证明力受索引限制，**不得**单独用它证明并发编号正确性 | — |

---

## 2. H2 · 零编号不连续 / NULL

| 维度 | 内容 | 等级 |
|---|---|---|
| §6.C 原文 | “② 编号不连续/NULL：每个文档有效行必须满足 `MIN(seq_no)=1`、`MAX(seq_no)=COUNT(*)`、`COUNT(DISTINCT seq_no)=COUNT(*)`、`SUM(seq_no IS NULL)=0`” | 【已确认事实】 |
| §6.H 断言 | “`SUM(seq_no IS NULL)=0`、`MIN=1`、`MAX=COUNT(*)`、`COUNT(DISTINCT)=COUNT(*)`”（同一组四条） | 【已确认事实】 |
| 脚本实际实现 | `SELECT COUNT(*) FROM (SELECT document_id FROM "references" WHERE deleted_at IS NULL GROUP BY document_id HAVING SUM(seq_no IS NULL)>0 OR MIN(seq_no)<>1 OR MAX(seq_no)<>COUNT(*) OR COUNT(DISTINCT seq_no)<>COUNT(*)` | 【本轮实际检查结果】 |
| 子问题 1：有效行定义 | 脚本口径 = `deleted_at IS NULL`（排除软删除行）；§6.C 只写“每个文档有效行”，**未在条目内定义“有效”**；§6.H 同样未写。→ 需在正式条文中写入“有效行 = `deleted_at IS NULL`” | 【待决策】 |
| 子问题 2：空文档（有效行 0）时 `min/max` 为 NULL 如何处理 | 脚本行为：该文档**根本不出现在分组结果中**（无行）；即便出现，`MIN(seq_no)<>1` 对 NULL 求值为 **NULL（非真）** → **不计入失败**。→ 与任务书“不得把空数据场景直接判失败，除非正式规范如此规定”**一致**；但该语义**只存在于脚本**，两处文档均未规定 | 【已确认事实】+【待决策】 |
| 子问题 3：计数单位 | H2 的判定值是**失败文档数**（`bad_contiguous_docs`），不是“缺失编号条数”。报告中不得混用 | 【已确认事实】 |
| 当前候选结构 | `services/reference_service.py` 内 `_assert_contiguous`（`:146–165`）对 `total == 0` **提前 return**，不判失败 → 与脚本外检同语义，形成“服务内断言 + 脚本外检查”两处一致 | 【已确认事实】 |
| 判定 | 语义层面基本自洽，但**“有效行”与空文档规则未被正式条文规定** → 口径未冻结 | — |

---

## 3. H3 · 零 Guard 残留

| 维度 | 内容 | 等级 |
|---|---|---|
| §6.C 原文 | “⑤ Guard 残留：`SELECT COUNT(*) FROM renumber_guard` 必须为 0”；时点 = “每轮结束后（以及异常退出重启后）” | 【已确认事实】 |
| §6.H 断言 | “`SELECT COUNT(*) FROM renumber_guard`”；时点 = “每个场景 3 轮结束后（强杀场景每轮）” | 【已确认事实】 |
| 脚本实际实现 | `_check_db` 中 `guard = SELECT COUNT(*) FROM renumber_guard`；`scenario` 在 **3 轮全部结束后**调用一次 `_check_db`；`multiprocess` 子进程结束后一次；`renumber` 结束后一次；`_kill_round` **每轮**检查 | 【本轮实际检查结果】 |
| 子问题 1：每轮检查还是每场景检查 | **实际 = 每场景（强杀每轮）**；§6.C 要求每轮 → **冲突未解** | 【待决策】 |
| 子问题 2：检查对象与时点 | 对象 = `renumber_guard` 全表计数（不限 document）；时点同上。缺口：**未在“重排事务提交瞬间”做事务内附加断言**（脚本层面无），仅在场景末观察 | 【已确认事实】 |
| 子问题 3：不得清理真实库 Guard | 历史 `cleanup_real.py` 只执行 `DELETE FROM projects WHERE title LIKE 'o10f-smoke-%'`（未直接删 guard），但它**确实对真实库执行了写事务**（Addendum-01 §7.1 E1）。→ 未来矩阵必须明文禁止任何真实库写/清理操作（含 `renumber_guard`、`reset_guard`），并规定“只在副本清理” | 【已确认事实】+【待决策（条文）】 |
| 结构难度 | `renumber_guard` 有主键、`trg_renumber_guard_no_update`、`trg_renumber_guard_delete_requires_complete`（`schema.sql:83–106`）→ 残留属结构上难抵达状态，H3 的检测力同样受限 | 【推断】 |
| 判定 | 对象一致、**时点冲突未解** → 口径未冻结 | — |

---

## 4. H4 · 零部分提交（重点项）

| 维度 | 内容 | 等级 |
|---|---|---|
| §6.C 原文 | “④ 部分提交：一次重排的‘编号回填 + 审计 + `citation_sync=not_synced` + operation_id’**必须同时存在**；任一缺失即失败”（**存在性断言**） | 【已确认事实】 |
| §6.H 断言 | “每个重排 operation 的 `reference_number_changes` 行数 = 该次 `changed_count`；目标文档 `citation_sync='not_synced'` 且 `citation_sync_operation_id` 属于成功 operation 集合”（**数量 + 归属断言**） | 【已确认事实】 |
| 脚本实际实现 | `S-H4a`：`SELECT COUNT(*) FROM reference_number_changes WHERE operation_id=?` 与 `result["changed_count"]` 比对，不匹配记入 `audit_rows_mismatch_events`/`audit_ops_mismatched`；`S-H4b`：末态 `citation_sync`、`citation_sync_operation_id` 归属成功集合（`o10_runner.py` 第 668–694、729–755 行） | 【本轮实际检查结果】 |
| `changed_count` 来源 | `services/reference_service.py:300` `"changed_count": len(changed)`（历史版本在 `baseline\services\reference_service.py:266`，同为 `len(changed)`） | 【已确认事实】 |
| 计算方式 | `changed = [(rid, old_seq, new_seq) for rid in ordered_ids if old_seq is None or old_seq != new_seq]`（`:233–237`）；`new_seq = 1..N` 顺序回填 | 【已确认事实】 |
| 操作范围 | **仅目标文档**：`ordered_ids`/`old_map` 来自 `_read_active(conn, document_id)` = `WHERE document_id=? AND deleted_at IS NULL`（`:112–119`）；不涉及其他文档 | 【已确认事实】 |
| 数据库持久化字段 | 库内**没有 `changed_count` 列**；持久化的是：`reference_number_changes` 每变更一行（`operation_id/document_id/reference_id/old_seq/new_seq/reason/actor_role/changed_at`）、`documents.citation_sync`、`documents.citation_sync_operation_id` | 【已确认事实】 |
| 能否用数据库实际数据独立复核 | **部分可以**：可复核 ① 每 operation 审计行数；② operation_id 是否属成功集合；③ 审计 `new_seq` 是否恰为 `1..N` 且唯一；④ 末态编号连续；⑤ `citation_sync` 末态。**不可独立复核**：⑥ “本次实际 old≠new 的条数”——`old_seq` 仅存在于审计表（由同一事务写入），重排后 `references.seq_no` 已被覆盖，无历史快照 → 与 `changed_count` 比对属“服务返回值 vs 同源审计表”的**弱独立**校验 | 【已确认事实】+【未解决】 |
| §6.C 与 §6.H 断言方式差异 | 存在性（§6.C）vs 数量+归属（§6.H）；脚本实现的是后者，且**服务内部另有存在性断言**（`_apply_renumber` 内 `:274–292`：连续回填 → 审计行数 == `len(changed)` → `citation_sync`/`operation_id` 断言）。→ 文档口径不同、代码内部两套断言并存 | 【待决策】 |
| 结论 | **不得仅凭 `changed_count` 认定 H4 通过。** 历史运行的 `audit_ops_mismatched=[]` 只能证明“返回值与审计表一致”，不能证明“无部分提交”的事实层面完整性 | 【已确认事实】 |
| 建议（不自行执行） | 正式执行前必须先固定：① 脚本记录每个 `operation_id` + `changed_count` 的**原始返回值**（否则事后无法复核）；② 独立复核 SQL 集合（上述 ①–⑤）；③ 明确“若 `old_seq` 无法独立取得，H4 结论只能为‘部分可复核’” | 【待决策】 |

---

## 5. H5 · 零重复审计

| 维度 | 内容 | 等级 |
|---|---|---|
| §6.C 原文 | “③ 重复审计：按 `(operation_id, reference_id, old_seq, new_seq)` 分组不得出现重复；每次重排 `reference_number_changes` 行数 = 实际 old≠new 数” | 【已确认事实】 |
| §6.H 断言 | 同一分组断言 | 【已确认事实】 |
| 脚本实际实现 | `SELECT COUNT(*) FROM (SELECT 1 FROM reference_number_changes GROUP BY operation_id, reference_id, old_seq, new_seq HAVING COUNT(*)>1)`；**无 WHERE 限定**（扫全表所有 operation，含 0 变更 operation） | 【本轮实际检查结果】 |
| 子问题 1：查询级唯一性 vs 数据库约束级唯一性 | **查询级**。库内仅有 `idx_rnc_op`（`schema.sql:382`，普通索引），**无唯一索引/唯一约束**；有 `trg_rnc_no_update`（禁改）与 `trg_rnc_no_delete`（除 reset_guard 外禁删）→ 追加式可保证“行不被篡改”，但**不能阻止同一 operation 重复插入相同四元组** | 【已确认事实】 |
| 子问题 2：并发下的检查范围 | 检查在**场景结束后**对全表做一次（非并发窗口内、非事务内）；因此无法发现“并发过程中短暂存在、随后被回滚”的重复 | 【已确认事实】 |
| 禁止口径 | **不得**把该查询结果描述为“数据库强制保证审计唯一”。正确表述：“查询未发现重复；该唯一性无数据库约束兜底” | 【待决策（报告措辞）】 |
| 判定 | 文档与脚本一致，但**保障层级仅为查询级** → 口径需在正式条文里写明“查询级 + 无约束兜底” | — |

---

## 6. H6 · `integrity_check = ok` / H7 · `foreign_key_check` 空

| 维度 | H6 | H7 | 等级 |
|---|---|---|---|
| §6.C 原文 | 第 10 条：`PRAGMA integrity_check` 必须为 `ok`；时点“每轮结束后（及异常退出重启后）” | 第 6 条：`PRAGMA foreign_key_check` 必须为空；时点同上 | 【已确认事实】 |
| §6.H 断言 | `ok`；时点“每个场景 3 轮结束后（强杀每轮）” | 空；时点同左 | 【已确认事实】 |
| 脚本实际实现 | `conn.execute("PRAGMA integrity_check").fetchone()[0]`，结果写入 `check.integrity` | `PRAGMA foreign_key_check` 取 `fetchall()`，结果写入 `check.fk_violations`（历史全为 `[]`） | 【本轮实际检查结果】 |
| 子问题 1：执行时点 | 脚本 = **每场景结束一次**（强杀每轮一次）；§6.C = 每轮 → **冲突未解**；另 §6.F 规定异常退出重启后按 `integrity_check → foreign_key_check → guard → …` 顺序检查（历史强杀每轮**未**按该顺序，实际顺序为 integrity → fk → 计数 → guard → journal_mode） | 同左 | 【待决策】 |
| 子问题 2：目标库 | 脚本：`_check_db(Path(args.db))` / `_kill_round(round_db, …)` → **明确是压测副本**；§6.H 表内**未逐项写明**目标库（仅首段笼统说明真实库未被指向） | 同左 | 【已确认事实】（脚本层面） |
| 子问题 3：原始输出 | 结果 JSON 的 `check.integrity`（字符串）与 `check.fk_violations`（列表）为**原文值**；`.log.json` 的 `stdout_tail` 保留同一 JSON 的尾部文本。缺口：**未保存 PRAGMA 的逐行/完整输出**（`integrity_check` 若返回多行错误，`fetchone()` 只取第一行） | 同左（`foreign_key_check` 全量 `fetchall()` 已保存） | 【已确认事实】 |
| 子问题 4：退出码 | `.log.json` 的 `rc`（本轮实测 25/25 = 0）；强杀子进程的退出码/信号**未记录**（只记录 `stderr_tail` 与 `killed_rows`），仅记录“父进程 kill 前是否看到 `COMMITTED`” | 同左 | 【本轮实际检查结果】 |
| 判定 | 目标库与时点需入正式条文；H6 的“只取第一行”属原始输出完整性缺口 | — | — |

---

## 7. 冲突登记（任务书 C4 逐项）

| # | 冲突项 | 事实 | 结论 |
|---|---|---|---|
| C4-1 | **§6.B 与 §6.H 编号冲突** | §6.B：S2=均衡 50/50、S3=高写、S4=多进程、S5=不同文档重排、S6=同文档重排、S8=异常退出；§6.H：S1=低竞争、S2=高写、S3=多进程、S4=同文档重排、S6=强杀。§6.H 自述“6.B 的编号与并发为方案初稿，实际执行口径以本段与下表为准” | 【已确认事实】历史执行按 §6.H 编号；两套编号**不得混用**；新矩阵用语义 ID 消歧（见映射草案 §3） |
| C4-2 | **§6.G.3 与 §6.H 线程数冲突** | §6.G.3：“S1/S3/S4 固定 4/8/8 线程”；§6.H：S1 跑 2/4/8/16；`run_matrix.py` 证实 S1 与 S2 **均**跑 2/4/8/16，多进程 2×4，重排 4 | 【已确认事实】冲突成立，未解；§6.G.3 本身又写“线程数 4/8/16（S2 曲线）”，与“固定 4/8/8”自相矛盾 |
| C4-3 | **§6.G.2 缺 S7 的原因** | §6.G.2 列 S1–S6、S8 无 S7；§6.B 的 S7 备注“依赖阶段二 append 接口；未实现时只能用测试脚本执行等价 INSERT，不得声称产品接口已验证” | 【推断】缺 S7 的直接原因是当时无 append 接口；“等价 INSERT”替代方案**未被采用**（§6.H 明确“未用替代测试顶替”） |
| C4-4 | **S7 是否有历史执行证据** | 无：`o10_runner.py` 无 append 子命令；结果目录无 `ap_*`/`append_*` 文件；`kill_50000.json`、`mp_*`、`rn_*` 均不含 append 断言 | 【已确认事实】**无历史执行证据** |
| C4-5 | **当前候选是否存在 append 接口** | 存在：`services/reference_service.py:355 def append_reference(...)`（工作区未提交；`git diff HEAD` 显示该文件 +611/−155 行）；`de58486` 版本**不存在**（grep 仅 `renumber`、`changed_count`） | 【已确认事实】接口存在但**未经 O10 验证**；是否作为判定对象**待决策** |
| C4-6 | **§6.C 与 §6.H 的 SQL 差异** | ① H1：§6.C 有 `deleted_at IS NULL AND seq_no IS NOT NULL`，§6.H 无（脚本=§6.C）；② H4：§6.C 存在性断言，§6.H 数量+归属（脚本=§6.H）；③ §6.C 共 10 条，历史脚本**完全实现 5 条**（#1/#2/#5/#6/#10）、**部分或替代实现 2 条**（#3 以“服务返回值”替代“实际 old≠new 数”；#4 以数量+归属替代存在性）、**未实现 3 条**（#7 数据丢失、#8 幂等、#9 页面一致性）；④ 脚本另有 `active_missing_document`、`refs_citation_synced_after_renumber` 两项**文档未列**检查 | 【已确认事实】清单见下 §8 |
| C4-7 | 未在任务书 C4 列出但同样成立的冲突 | ① 数据规模/形态：§6.A/§6.G.3 写“5 项目×200 文献、200 findings”“10,000 findings”，脚本只建 `projects/documents/references`，**无 findings**，且每文档 1 项目；② 历史“写”负载 = `INSERT INTO projects`，非写 `references`；③ §6.E.2 要求“报告 3 轮的中位数”，历史结果只存 3 轮合并样本与 `rounds_detail`，**未单独给“3 轮中位数”**；④ §6.F.4 要求“每轮保留崩溃前数据库副本与进程日志”，历史保留的是**每轮结束后**的库副本（`kill_before_*.db`/`kill_during_*.db` 等），未见“崩溃前”独立副本定义 | 【已确认事实】；均需在冻结前处理 |

---

## 8. §6.C 十条 ↔ 历史脚本 ↔ §6.G.1 九条 覆盖对照

| §6.C 条目 | 内容 | 脚本是否实现 | 对应 §6.G.1 九条（按内容，不按编号） | H 项 |
|---|---|---|---|---|
| #1 | 重复编号 | **是**（`S-H1`） | 有效编号重复 | H1 |
| #2 | 编号不连续/NULL | **是**（`S-H2`） | 有效编号不连续 / NULL | H2 |
| #3 | 重复审计 + 行数=old≠new | **部分**（`S-H5`；行数比对=服务返回值） | 审计重复 / 缺失 | H5（+H4 关联） |
| #4 | 部分提交（存在性） | **替代实现**（`S-H4a/b` 数量+归属） | 部分提交 | H4 |
| #5 | Guard 残留 | **是**（`S-H3`） | `renumber_guard` 残留 | H3 |
| #6 | 外键错误 | **是**（`S-H7`） | `foreign_key_check` | H7 |
| #7 | 数据丢失（业务键集合比对） | **否** | —（九条中无独立条目；与“异常退出后已提交数据丢失”部分相关） | 无 |
| #8 | 重复业务操作（幂等键） | **否** | 同一幂等键重复业务结果 | 无（不入 H1–H7） |
| #9 | 已提交但页面未反映（五事实比对） | **否** | 无对应条目 | 无 |
| #10 | 完整性 | **是**（`S-H6`） | `integrity_check` | H6 |
| （无） | 有效行 `document_id IS NULL` | **是**（`S-EXTRA1`） | 无 | 无 |
| （无） | 有效行所属文档 `synced` 且存在 operation_id | **是**（`S-EXTRA2`） | 无 | 无 |

**结论：** §6.C（10 条）与 §6.G.1（9 条）**编号不对应**，必须按内容对齐（与 ADR-018 §7.2 C 段一致）；历史脚本**未覆盖** §6.C #7/#8/#9，也未覆盖 §6.G.1 的“异常退出后已提交数据丢失”（该项由强杀场景的“`after` 模式 7/7 保留全量”间接涉及，但**无独立断言**）。

---

## 9. 冻结前必须关闭的清单（不自行决定）

| # | 必须关闭项 | 归属 | 当前状态 |
|---|---|---|---|
| F-1 | H1 正式统计范围（是否就是 `deleted_at IS NULL AND seq_no IS NOT NULL`）＋ 如何在唯一索引存在时验证 H1 的检测力 | H1 | 待决策 |
| F-2 | H2 “有效行”定义 + 空文档 NULL 语义写入正式条文 | H2 | 待决策 |
| F-3 | H3 检查时点（每轮 or 每场景）＋ “禁止清理真实库 Guard/`reset_guard`”入条文 | H3 | 待决策 |
| F-4 | H4 判定方法：必须记录 `changed_count` 原始返回值；明确“可独立复核 / 不可独立复核”的边界；明确不得仅凭返回值放行 | H4 | 待决策（关键阻塞项） |
| F-5 | H5 唯一性保障层级表述（查询级、无约束兜底） | H5 | 待决策（措辞） |
| F-6 | H6/H7 时点（每轮 or 每场景）＋ 每项写明目标库（副本绝对路径）＋ `integrity_check` 全量输出（不得只取首行） | H6/H7 | 待决策 |
| F-7 | 冲突 C4-1（编号）、C4-2（线程数）、C4-6（SQL 差异）在正式矩阵中一次性对齐 | 全项 | 待决策 |
| F-8 | 场景集合与参数（矩阵草案 §11 Q-1～Q-11） | 全项 | 待决策 |
| F-9 | 候选版本标识（提交号 or 工作区快照）与 `user_version`（当前为 2302，历史为 2301） | 全项 | 待决策 |

---

## 10. 本轮核查方法与限制

| 项 | 内容 |
|---|---|
| 采用方法 | 静态读文档 + 读历史脚本源码 + 只读解析结果 JSON + 读当前候选 schema/服务源码；`git ls-tree`/`hash-object` 校验副本一致性 |
| 未采用 | 未运行任何脚本/测试/SQL；未打开真实库；未打开历史测试库（避免产生侧车） |
| 时间 | 2026-12-19 18:48–19:05（UTC+08:00） |
| 退出码 | 全部只读命令 0；一次目录递归列举超时后改用分层列举（§B-1） |
| 限制 | ① 历史测试库未打开 → “每 operation 是否 50 行”“各 2 次变更”等结论只能标推断；② 无脚本哈希清单 → 脚本完整性只能靠单文件 SHA256 与本轮记录；③ 真实库前后状态无原始输出 → 不可复核 |
