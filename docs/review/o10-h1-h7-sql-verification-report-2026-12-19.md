# O10 H1–H7 SQL 与统计口径核查报告（只读，2026-12-19）

- **状态：** 核查记录（草案级）。**不冻结**任何 SQL、过滤条件、时点或统计口径；**不新写**正式 SQL。
- **性质：** 纯文档 + 只读代码/脚本阅读 + 只读解析结果 JSON。未执行任何 SQL、未打开任何数据库（含测试库与真实库）、未跑并发、未改任何文件。
- **核查对象：** [Addendum-01](file:///D:/PaperProof/docs/revisions/PaperProof_2.3_PDR_Addendum_01.md) §6.C / §6.F / §6.G.1 / §6.H；[ADR-018](file:///D:/PaperProof/docs/decisions/ADR-018-o10-release-gate-hard-criteria.DRAFT.md) §2 / §5 / §7.2 B；[schema.sql](file:///D:/PaperProof/database/schema.sql)；[reference_service.py](file:///D:/PaperProof/services/reference_service.py)；[db.py](file:///D:/PaperProof/database/db.py)；[sync_service.py](file:///D:/PaperProof/services/sync_service.py)；历史脚本 `o10_runner.py`；历史结果 JSON。
- **沿用成果：** [H1–H7 统计口径核查表](file:///D:/PaperProof/docs/review/o10-h1-h7-criteria-check-2026-12-19.md) 已给出逐项初核；本报告在其基础上**独立复核代码行号与结果数值**，并补齐 H4 的检验力分析。**不重复**其已完成的覆盖对照表。
- **证据来源等级（本报告统一使用）：**
  - `L-CODE` 已由实际代码证实
  - `L-SCHEMA` 已由 Schema 证实
  - `L-SCRIPT` 历史脚本证实
  - `L-DOC` 仅由文档描述
  - `L-NV` 尚未验证

---

## 0. 总览

| 门槛 | 门槛定义是否明确 | §6.C 与 §6.H 是否一致 | 与历史脚本是否一致 | 代码/Schema 侧事实 | 可冻结？ | 主要阻断项 |
|---|---|---|---|---|---|---|
| H1 零重复编号 | 是（ADR §2） | **否**（§6.H 漏过滤条件） | 是（脚本=§6.C） | `ux_refs_seq_active` 与 H1 谓词**同谓词**（L-SCHEMA） | **否** | 统计范围未定；唯一索引使异常态结构性不可构造 |
| H2 零编号不连续/NULL | 是 | 文字一致，**语义未写**（有效行、空文档） | 是（排除软删行） | `_assert_contiguous` 对 `total==0` 提前返回（L-CODE） | **否** | “有效行”与空文档 NULL 判定未入条文 |
| H3 零 Guard 残留 | 是 | **否**（时点：每轮 vs 每场景） | 是（=§6.H 时点） | guard 表 + 禁改/需完整禁删触发器（L-SCHEMA） | **否** | 时点未定；无事务内附加断言 |
| H4 零部分提交 | 是 | **否**（存在性 vs 数量+归属） | 是（=§6.H） | `changed_count` = `len(changed)`（L-CODE），库内无该列 | **否** | 唯一事实源是服务返回值；历史检验力极低（见 §8） |
| H5 零重复审计 | 是 | 是 | 是（全表、无 WHERE） | 无唯一索引/约束；有禁改禁删触发器（L-SCHEMA） | **否** | 仅查询级保障，需在条文中写明 |
| H6 `integrity_check=ok` | 是 | **否**（时点未统一；目标库未逐项写明） | 是（每场景/强杀每轮） | `fetchone()[0]` 只取首行（L-SCRIPT） | **否** | 时点、目标库、原始输出完整性 |
| H7 `foreign_key_check` 空 | 是 | **否**（同 H6） | 是 | `fetchall()` 全量保存（L-SCRIPT） | **否** | 时点、目标库 |

**统一结论：** 七项的“名称 + 必须值”在 ADR-018 §2 已固定，但**没有任何一项达到“可冻结”状态**。本轮未编写、未冻结任何正式 SQL。

---

## 1. H1 · 零重复编号

| 维度 | 内容 | 证据等级 |
|---|---|---|
| §6.C 原文（L132） | `SELECT document_id, seq_no, COUNT(*) FROM "references" WHERE deleted_at IS NULL AND seq_no IS NOT NULL GROUP BY 1,2 HAVING COUNT(*)>1` 必须为空 | `L-DOC` |
| §6.H 断言（L237） | “按 `(document_id, seq_no)` 分组 `HAVING COUNT(*)>1`”，**未写过滤条件** | `L-DOC` |
| 历史脚本实现（L125–L130） | `SELECT COUNT(*) FROM (SELECT 1 FROM "references" WHERE deleted_at IS NULL AND seq_no IS NOT NULL GROUP BY document_id, seq_no HAVING COUNT(*)>1)` —— **与 §6.C 逐字等价** | `L-SCRIPT` |
| 数据库约束 | `CREATE UNIQUE INDEX ux_refs_seq_active ON "references"(document_id, seq_no) WHERE deleted_at IS NULL AND seq_no IS NOT NULL`（[schema.sql L142–L144](file:///D:/PaperProof/database/schema.sql#L142-L144)） | `L-SCHEMA` |
| **关键结构事实** | H1 的过滤谓词与唯一索引谓词**完全相同** → 正常写入路径下，“同文档同 seq 的两条有效行”不可能存在（插入即 `SQLITE_CONSTRAINT_UNIQUE` 2067）。因此 **H1 在正常路径下结构性恒为 0**，检测力接近 0。 | `L-SCHEMA` + 【推断】 |
| 边界覆盖 | 历史脚本无：`deleted_at` 非空 + 同 seq 用例、`seq_no IS NULL` 与重复混合用例、跨文档同 seq 用例（应不算重复）、绕过约束的负向用例、索引缺失时的检测行为用例 | `L-SCRIPT`（无该代码） |
| 判定 | 统计范围（是否就是 `deleted_at IS NULL AND seq_no IS NOT NULL`）**未获批准**；“H1=0”不能单独证明并发编号正确性 | — |

**冻结前必须关闭：** ① 正式统计范围；② 在唯一索引存在的前提下，H1 如何获得检测力（负向用例是否允许、在哪个库上构造、是否允许删索引/关约束——后者须用户单独授权）；③ 是否要求与“索引定义谓词一致”写成条款。

---

## 2. H2 · 零编号不连续 / NULL

| 维度 | 内容 | 证据等级 |
|---|---|---|
| §6.C 原文（L133） | 每个文档**有效行**必须满足 `MIN(seq_no)=1`、`MAX=COUNT(*)`、`COUNT(DISTINCT)=COUNT(*)`、`SUM(seq_no IS NULL)=0` | `L-DOC` |
| §6.H 断言（L238） | 同一组四条 | `L-DOC` |
| 历史脚本实现（L131–L140） | `GROUP BY document_id HAVING SUM(seq_no IS NULL)>0 OR MIN(seq_no)<>1 OR MAX(seq_no)<>COUNT(*) OR COUNT(DISTINCT seq_no)<>COUNT(*)`，范围 `WHERE deleted_at IS NULL` | `L-SCRIPT` |
| 代码内同语义断言 | [`_assert_contiguous`](file:///D:/PaperProof/services/reference_service.py#L146-L165)：先查 `COUNT(*)`、NULL 数、`MIN`、`MAX`、`COUNT(DISTINCT)`；`total != expected` 或存在 NULL 即抛错；**`if total == 0: return`**（L160–L161）→ 空文档**不判失败** | `L-CODE` |
| 空文档语义 | 脚本侧：空文档不出现在分组结果中；即便出现，`MIN(NULL) <> 1` 求值为 NULL（非真）→ 不计失败。即“空文档 = 通过”，但**两处文档均未写明** | `L-SCRIPT` + 【推断】 |
| 计数单位 | 判定值是**失败文档数**（`bad_contiguous_docs`），不是“缺失编号条数” | `L-SCRIPT` |
| 判定 | 语义自洽（服务内断言与外检同语义），但“有效行”与空文档规则未入正式条文 → **未冻结** | — |

**冻结前必须关闭：** ① “有效行 = `deleted_at IS NULL`”写入条文；② 空文档（有效行 0）判为通过的规则写入条文；③ 判定值单位（文档数）写入条文。

---

## 3. H3 · 零 Guard 残留

| 维度 | 内容 | 证据等级 |
|---|---|---|
| §6.C 原文（L136） | `SELECT COUNT(*) FROM renumber_guard` 必须为 0；时点 = 每轮结束后及异常退出重启后 | `L-DOC` |
| §6.H 断言（L239） | 计数为 0；时点 = 每场景 3 轮结束后（强杀场景每轮） | `L-DOC` |
| 历史脚本实现 | `_check_db` 内 `SELECT COUNT(*) FROM renumber_guard`（L144）；`_check_db` 仅在场景/多进程/重排**结束后各一次**（L567/L619/L782）；强杀每轮（L447） | `L-SCRIPT` |
| 结构约束 | `renumber_guard` 主键 `document_id`（同一文档最多一个 guard）；`trg_renumber_guard_no_update`（禁改）；`trg_renumber_guard_delete_requires_complete`（仍有 `deleted_at IS NULL AND seq_no IS NULL` 时禁删）（[schema.sql L83–L106](file:///D:/PaperProof/database/schema.sql#L83-L106)） | `L-SCHEMA` |
| 检测力 | guard 行只在重排的单一 `BEGIN IMMEDIATE` 事务内存在，成功即删、失败随事务回滚 → 残留属“结构上难抵达”的状态；检查仅在场景末观察，**无事务内附加断言** | `L-SCHEMA` + `L-SCRIPT` + 【推断】 |
| 真实库风险 | 历史 `cleanup_real.py` 曾对真实库执行写事务（`DELETE FROM projects …`，见 Addendum-01 §7.1 E1）→ 未来必须明文禁止任何真实库清理动作（含 `renumber_guard`、`reset_guard`） | `L-SCRIPT` |
| 判定 | 对象一致、**时点冲突未解** → 未冻结 | — |

---

## 4. H4 · 零部分提交（重点项）

### 4.1 口径三方对照

| 维度 | 内容 | 证据等级 |
|---|---|---|
| §6.C 原文（L135） | “一次重排的‘编号回填 + 审计 + `citation_sync=not_synced` + operation_id’**必须同时存在**；任一缺失即失败”（**存在性断言**） | `L-DOC` |
| §6.H 断言（L240） | “每个 operation 的 `reference_number_changes` 行数 = 该次 `changed_count`；目标文档 `citation_sync='not_synced'` 且 `citation_sync_operation_id` 属于成功 operation 集合”（**数量 + 归属断言**） | `L-DOC` |
| 历史脚本实现（L668–L694、L729–L757） | 每操作：`SELECT COUNT(*) FROM reference_number_changes WHERE operation_id=?` 与 `result["changed_count"]` 比对（不一致记 `audit_rows_mismatch_events` / `audit_ops_mismatched`）；末态：`citation_sync` 与 `citation_sync_operation_id` 归属成功集合（`target_sync_ok`） | `L-SCRIPT` |
| 服务内部断言（同一事务内） | [`_apply_renumber`](file:///D:/PaperProof/services/reference_service.py#L215-L305)：`_assert_contiguous`（L274）→ 其他文档编号未变（L276–L278）→ `audit_count != len(changed)` 抛错（L280–L285）→ `citation_sync != 'not_synced'` 或 `sync_op != operation_id` 抛错（L287–L292） | `L-CODE` |

### 4.2 `changed_count` 的完整事实链（逐问回答）

| 问题 | 结论 | 证据 |
|---|---|---|
| 它是数据库字段吗？ | **不是**。库内无该列；库内持久化的是 `reference_number_changes` 行、`documents.citation_sync`、`documents.citation_sync_operation_id` | `L-SCHEMA`（[schema.sql L365–L380](file:///D:/PaperProof/database/schema.sql#L365-L380)）+ `L-CODE` |
| 在哪里计算？ | [`reference_service.py` L300](file:///D:/PaperProof/services/reference_service.py#L294-L305)：`"changed_count": len(changed)`（历史基线版本在 `baseline\services\reference_service.py` 第 266 行，同为 `len(changed)`，blob 与 `de58486` 一致） | `L-CODE` |
| 计算逻辑？ | `changed = [(rid, old_seq, new_seq) for rid in ordered_ids if old_seq is None or old_seq != new_seq]`（L233–L237）；`new_map = {rid: index+1}`（L232）；`old_map` 来自 `_read_active`（L112–L119，`WHERE document_id=? AND deleted_at IS NULL ORDER BY seq_no, id`） | `L-CODE` |
| 操作范围？ | **仅目标文档**；其他文档仅做“前后快照不得变化”的旁证（`_active_seq_map` L168–L177、L239、L276–L278） | `L-CODE` |
| 事务提交/回滚下的行为？ | `write_transaction`（[db.py L438–L471](file:///D:/PaperProof/database/db.py#L418-L473)）每次尝试**新建连接** → `BEGIN IMMEDIATE` → 回调 → 校验仍在事务内 → `COMMIT` → 返回结果。回调抛错或 `COMMIT` 失败即 `_rollback_quietly`；`busy`/`busy_snapshot` 按**整事务**重试（最多 3 次，含首次），其余错误直接抛出。**因此 `changed_count` 只在 COMMIT 成功后才会被调用方看到**；回滚情况下不存在“部分提交”的服务返回值，也**无法从返回值反推审计是否完整** | `L-CODE` |
| 与审计行的对应关系？ | 同一事务内：先 `UPDATE` 回填编号，再按 `changed` 逐条 `INSERT INTO reference_number_changes`（L257–L265），随后 `mark_citation_not_synced`（L267–L269）与 `recompute_reference_list_sync`（L270–L272）。审计行数与 `len(changed)` 在事务内被强制相等（L284–L285），不等即回滚 | `L-CODE` |
| 能否独立复核？ | **部分可以**：① 每 operation 审计行数；② operation_id 是否属成功集合；③ 审计 `new_seq` 是否恰为 `1..N` 且唯一；④ 末态编号连续；⑤ `citation_sync` 末态。**不可独立复核**：⑥ “本次实际 old≠new 的条数”——`old_seq` 只存在于同一事务写入的审计表，重排后 `references.seq_no` 已被覆盖，无历史快照。故与 `changed_count` 的比对属**服务返回值 vs 同源审计表的弱独立校验** | `L-CODE` + `L-SCHEMA` |
| 如何识别遗漏/重复/错误计数？ | 遗漏：审计行数 < `changed_count`（同源比对，弱）；重复：`(operation_id, reference_id, old_seq, new_seq)` 分组 >1（H5）；错误计数：需独立复算“实际 old≠new”——当前**无独立事实源**，除非在重排**前**导出目标文档 `(id, seq_no)` 快照并以另一路径复算 | 【推断】+ `L-NV` |

### 4.3 历史执行的实际检验力（本轮新发现，重要）

| 事实 | 证据 |
|---|---|
| `rn_1000.json`：`planned=240`、`success=240`、`audit_ops_checked=240`、`audit_ops_mismatched=[]`、`audit_rows_mismatch_events=[]` | `L-SCRIPT`（结果文件） |
| 正式重排对**同一文档**反复执行 240 次；脚本为正式目标文档造的是 `seq=2,4,…,100` 空档（L626–L652），**只有第 1 次重排产生 50 条非零变更**，其余 239 次为 0 变更（`new_seq == old_seq`） | `L-SCRIPT` |
| 预热文档另产生 1 次 50 行变更，但**预热不进入 `op_expectations` 断言集合**（L683–L689 只在 `formal=True` 时登记） | `L-SCRIPT` |
| 因此 §6.H“各含 2 次真正产生变更的重排（各 50 行）”中的 2 次 = **1 次预热 + 1 次正式**；**正式断言覆盖的非零变更仅 1 次/档** | 【推断】（由脚本逻辑与 §6.H 数字共同得出） |
| 44 个非重排场景文件的 `check` 对象**不含 H4**；H4 证据只在 `rn_*` 两个文件 | `L-SCRIPT` |

**含义：** 历史“H4=0”主要证明的是“239 次 0 变更操作的服务返回 0 与审计表 0 行一致”，而不是“部分提交不可发生”。**不得**把 `audit_ops_mismatched=[]` 当作 H4 已通过的证据。

### 4.4 H4 结论与冻结条件

- **结论：`NOT VERIFIED`（未冻结）。** 机制已明确（§4.2 全部为代码事实），但判定口径未获批准，且独立复核路径存在结构性缺口。
- **冻结前必须关闭：**
  1. 明确采用 §6.C 的存在性断言、§6.H 的数量+归属断言，还是二者的组合（并写清各自失败条件）；
  2. 强制脚本在**执行时**记录每个 `operation_id` 的原始 `changed_count` 返回值（事后不可补）；
  3. 强制在重排**前**导出目标文档 `(reference_id, seq_no)` 快照，作为“实际 old≠new 条数”的独立事实源；
  4. 明确“部分可复核”的边界并写入报告模板措辞；
  5. 明确正式轮次必须包含**多次非零变更**的 operation（否则 H4 检验力不成立）。

> 本报告**未编写**上述任何 SQL；仅为口径与流程要求。

---

## 5. H5 · 零重复审计

| 维度 | 内容 | 证据等级 |
|---|---|---|
| §6.C 原文（L134） | 按 `(operation_id, reference_id, old_seq, new_seq)` 分组不得重复；每次重排 `reference_number_changes` 行数 = 实际 old≠new 数 | `L-DOC` |
| §6.H 断言（L241） | 同一分组断言 | `L-DOC` |
| 历史脚本实现（L145–L150） | `SELECT COUNT(*) FROM (SELECT 1 FROM reference_number_changes GROUP BY operation_id, reference_id, old_seq, new_seq HAVING COUNT(*)>1)`；**无 WHERE**（全表、含 0 变更 operation） | `L-SCRIPT` |
| 数据库约束 | 只有普通索引 `idx_rnc_op`（[schema.sql L382](file:///D:/PaperProof/database/schema.sql#L382)）；**无唯一索引/唯一约束**；另有 `trg_rnc_no_update`（L384–L388）、`trg_rnc_no_delete`（L390–L397） | `L-SCHEMA` |
| 保障层级 | **追加式（行不可改/不可删，reset 场景除外）+ 查询级唯一**；数据库**不阻止**同一四元组重复插入 | `L-SCHEMA` |
| 检查时点 | 场景结束后对全表一次（非并发窗口内、非事务内）→ 无法发现“并发过程中短暂存在、随后回滚”的重复 | `L-SCRIPT` |
| 判定 | 文档与脚本一致；但不得表述为“数据库强制保证审计唯一” → **未冻结（措辞待定）** | — |

---

## 6. H6 · `integrity_check = ok` / H7 · `foreign_key_check` 空

| 维度 | H6 | H7 | 证据等级 |
|---|---|---|---|
| §6.C 原文 | 第 10 条：`PRAGMA integrity_check` 必须为 `ok`；时点“每轮结束后（及异常退出重启后）” | 第 6 条：`PRAGMA foreign_key_check` 必须为空；时点同上 | `L-DOC` |
| §6.H 断言 | `ok`；时点“每场景 3 轮结束后（强杀每轮）” | 空；时点同左 | `L-DOC` |
| 历史脚本实现 | `conn.execute("PRAGMA integrity_check").fetchone()[0]`（L151）；强杀轮 L442 | `...fetchall()`（L152）；强杀轮 L443 | `L-SCRIPT` |
| 目标库 | `_check_db(Path(args.db))`（L567/L619/L782）、`_kill_round(round_db, …)`（L440）→ **明确为压测副本**；§6.H 表内**未逐项**写明目标库 | 同左 | `L-SCRIPT` |
| 原始输出完整性 | `integrity_check` 只取**首行**，多行错误会丢行 | `fetchall()` 已全量保存 | `L-SCRIPT` |
| 时点冲突 | §6.C 每轮 vs 脚本每场景；§6.F.3 另规定重启后按 `integrity_check → foreign_key_check → guard → …` 顺序检查，历史强杀轮实际顺序为 `integrity → fk → 计数 → guard → journal_mode` | 同左 | `L-DOC` + `L-SCRIPT` |
| 判定 | 目标库与时点须入条文；H6 原始输出不完整 → **未冻结** | 同左 | — |

---

## 7. 每项 SQL 的“九要素可审计性”覆盖情况（ADR-018 §5 要求）

| 要素 | H1 | H2 | H3 | H4 | H5 | H6 | H7 |
|---|---|---|---|---|---|---|---|
| 1 测试对象（库路径+标识+表/索引） | 部分（结果 JSON 无库路径/哈希） | 同 | 同 | 同 | 同 | 同 | 同 |
| 2 数据范围 | ✅ | ✅ | ✅ | ✅ | ✅（全表） | ✅ | ✅ |
| 3 过滤条件 | 脚本有、条文未定 | 脚本有、条文未定 | 无过滤 | 无 SQL（服务值） | 无 WHERE（已写明） | — | — |
| 4 统计逻辑 | ✅ | ✅ | ✅ | **缺独立事实源** | ✅ | — | — |
| 5 预期结果 | ✅ | ✅ | ✅ | 须先定 | ✅ | ✅ | ✅ |
| 6 NULL/空数据/异常 | **未定义** | 脚本隐含、条文未定 | 不适用 | 未定义 | 未定义 | 未定义（多行错误） | 未定义 |
| 7 原始查询及输出 | 脚本有、报告未附全量 | 同 | 同 | **返回值未逐 op 留存原文** | 同 | 只首行 | ✅ |
| 8 独立复核方法 | 无 | 服务内断言（同源） | 无 | **弱独立**（见 §4.2） | 无 | 无（单点） | 无 |
| 9 判定结果（五状态） | 历史为 `PASS`（脚本自判） | 同 | 同 | 同（但检验力低） | 同 | 同 | 同 |

**结论：** 七项均**不满足**九要素全覆盖；其中 H1/H2/H4/H6 缺口最重。

---

## 8. 证据来源等级汇总

| 结论 | 等级 |
|---|---|
| H1 谓词与 `ux_refs_seq_active` 同谓词，异常态结构性恒 0 | `L-SCHEMA` + 【推断】 |
| H2 空文档不计失败 | `L-CODE`（L160–L161）+ `L-SCRIPT` |
| H3 检查时点=每场景（强杀每轮） | `L-SCRIPT` |
| H4 `changed_count` = `len(changed)`，仅目标文档，事务内强制与审计行数相等 | `L-CODE` |
| H4 历史正式断言仅覆盖 1 次非零变更/档 | 【推断】（脚本逻辑 + §6.H 数字） |
| H5 无唯一索引、有禁改禁删触发器 | `L-SCHEMA` |
| H6 只取首行、H7 全量 | `L-SCRIPT` |
| 真实库上的 H1–H7 结果 | 无（`L-NV`，本轮不得在真实库执行） |
| §6.C / §6.H 的文字口径 | `L-DOC` |
| 测试库的 `user_version`（历史 2301 / 当前 `SCHEMA_VERSION=2302`，[db.py L47](file:///D:/PaperProof/database/db.py#L47)） | `L-CODE`；历史测试库未打开 → 其实测值 `L-NV` |

---

## 9. 冻结结论

| 项 | 结论 |
|---|---|
| H1–H7 正式 SQL 是否具备冻结条件 | **否**（7/7 均不具备） |
| 是否已冻结任何 SQL | **否**；本轮未编写任何正式 SQL |
| 是否冻结任何过滤条件/时点/统计口径 | **否** |
| H4 是否已明确 | **机制明确（L-CODE），判定口径未明确（未冻结）** |
| 可否用历史“硬性正确性全 0”替代冻结 | **不可**（历史为 `de58486` 且检验力受限） |

**冻结前必须逐项关闭（汇总）：**
1. H1：统计范围 + 检测力方案 + 负向用例授权边界；
2. H2：“有效行”与空文档规则入条文 + 判定值单位；
3. H3：时点统一 + “禁止清理真实库 Guard/reset_guard”入条文 + 是否加事务内断言；
4. H4：断言方式选择 + 原始 `changed_count` 逐 op 留存 + 重排前编号快照 + 非零变更覆盖要求；
5. H5：保障层级措辞（查询级 + 无唯一约束 + 有禁改禁删触发器）；
6. H6/H7：时点统一 + 每项写明目标库绝对路径 + `integrity_check` 全量输出；
7. 全项：九要素在报告模板中逐项留痕（当前 0/7 完整）。

---

## 10. 本轮限制

- 未执行任何 SQL；未打开任何数据库（历史测试库亦未打开，避免产生侧车）。
- 历史结果数值仅做抽样复核（7 个文件），未对 50 个文件逐项重算分位值。
- “历史正式断言仅 1 次非零变更”属脚本逻辑推断，未通过打开 `rn_1000` 测试库核对审计表实际行数分布（按保护约束不打开历史测试库）。
- 时间：2026-12-19 19:44–19:58（UTC+08:00，约）。
