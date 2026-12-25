# ADR-016（草案，待批准）：`uncited_reference` 的 Finding 表示方式

- **状态：** 草案 v2；未实施，未修改 schema；v1 结论保留在 §1–§4，v2 增量见 §5
- **日期：** 2026-12-16（v2 同日增量修订）
- **适用范围：** PDR 5.6 的 `uncited_reference` 正式 finding；不改变已冻结的方案 C
- **结论：** 规范未定义表示方式；本轮只提方案，不写 findings 表、不改代码

## 1. 事实核查

| 问题 | 现状 |
|---|---|
| `paragraph_index` 现有约定 | PDR 8.6 仅写“段落序号”；schema `INTEGER NOT NULL`。当前**没有生产代码创建 findings**（只有测试夹具、迁移 SQL 和 schema 校验）；不存在 `uncited_reference` 的既定位置约定 |
| `quote` 证据 | 8.6 要求 `TEXT NOT NULL`、“原文片段（必须可回查）”。参考文献条目原文可回查；“该文献未在正文出现”是一个**缺失事实**，本身没有可引用的正文片段 |
| `quote_hash` | PDR/schema 只定义唯一索引，**没有计算公式**；现有代码无实现 |
| `reference_id` / `seq_no` | 8.6 无独立列；按 8.6 快照数组放入 `ref_snapshots_json`（reference_id、seq_no、title、document_id、location） |
| `document_id` | findings 列，FK documents；可绑定证据所在文档版本 |
| 去重索引 | `ux_findings_dedup(project_id, paragraph_index, signal_type, quote_hash)`；若不同文献落在同一 paragraph_index 且 quote_hash 相同会撞 |
| 版本证据 | `document_id` + 快照中的 reference/document 信息；当前无历史报告读取实现 |

## 2. 方案比较

### 方案 A：新增可空定位语义 + 引用锚点

- 将 `paragraph_index`、`quote` 改为可空，新增 `anchor_type`（body/reference_entry）与 `reference_id`/`seq_no`（或等价锚点）。
- 影响：违反冻结 8.6 的非空约束，必须迁移；SQLite 唯一索引对 NULL 不按“相等”处理，去重会失效，需重建索引。
- 成本最高，风险最大。**不推荐。**

### 方案 B：以参考文献条目自身位置为锚点（推荐）

- `paragraph_index` = 该参考文献条目在**当前文档版本参考文献章节中的段落索引**（真实位置，不是虚构）。
- `quote` = 该条目原文（去首尾空白，保留可回查原文）；`trigger_reason` 明确写“该条目未出现在正文支持范围内”。
- `quote_hash` = `sha256(canonical(document_id | seq_no | reference_id | quote))`；`canonical` 采用 UTF-8、换行归一。把 `seq_no/reference_id` 纳入哈希，保证同一段落内两个不同文献不撞去重索引。
- `ref_snapshots_json` = `[{reference_id, seq_no, title, document_id, location:{paragraph_index, char_start, char_end}}]`；`snapshot_incomplete=0` 仅在条目元数据完整时。
- `document_id` = 生成检查时的文档版本；参考文献内容变化或重传产生新文档版本，旧 finding 仍绑定旧版本。
- 影响：**无需迁移**；满足 8.6 非空；唯一索引可工作（不同条目位置/哈希不同）。
- 语义边界：quote 证明“被判定未引用的条目是什么”，不证明“正文没有引用”；后者由扫描范围、覆盖声明和 `trigger_reason` 承担。需 Addendum 明确这一解释，否则仍属规范空白。

### 方案 C：暂不入 findings 表

- 保持当前逐条诊断与候选列表；正式 finding 延后。
- 影响：零迁移、零数据风险；但不满足 PDR 5.6 的正式 finding 要求。
- 适合在 B 的语义未获批准前作为唯一安全状态。

## 3. 推荐

**推荐方案 B，前提是先批准 Addendum 解释：`paragraph_index`/`quote` 锚定参考文献条目，而非缺失的正文引用位置；正式 finding 的依据是“支持范围内未检出 + 覆盖/语法/编号/映射均可靠”，quote 只用于定位被判定条目。**

在该解释获批前，维持方案 C（当前只诊断、不写 findings），不得用 `paragraph_index=0`、空 quote、`"N/A"` 等占位值凑约束。

## 4. 待批准事项

1. 是否接受“参考文献条目位置”作为 `uncited_reference` 的 paragraph_index 语义。
2. 是否接受上述 `quote_hash` 计算式（含 document_id/seq_no/reference_id）。
3. `locations_json` 是否也记录条目位置；报告如何展示“缺失证据”。
4. 同一参考文献在多个文档版本中的 finding 关系（保留旧版本，不迁移、不覆盖）。

---

## 5. v2 增量（2026-12-16）：证据模型复核与实施边界

> 本节只补充与复核，不删除 §1–§4 的任何结论。若与 §1–§4 冲突，以本节标注的“待决策”为准，不擅自定案。

### 5.1 长期与当前的关系

| 项 | 结论 |
|---|---|
| 长期方案 | **方案 B**：以参考文献条目自身位置为锚点，配合 Addendum 解释“quote 证明被判定条目，不证明正文缺失” |
| 当前方案 | **方案 C**：只输出逐条诊断与候选，不创建缺证据锚点的正式 finding |
| 边界 | **C 不代表链路完成**。C 只完成“资格判定 + 页面/诊断展示”，以下五件事全部未完成 |

### 5.2 五个完成状态（逐项如实标注）

| # | 环节 | 当前状态 | 证据 |
|---|---|---|---|
| 1 | 逐条资格（`finding_eligible`） | **已实现** | `assess_uncited_references` 仅对 `confirmed_uncited` 置 True |
| 2 | 正式创建（写入 findings） | **未实现** | 生产代码无 `INSERT INTO findings` |
| 3 | 持久化（跨进程/跨会话） | **未实现** | 诊断仅存 `citation_sync_detail_json`，非 findings 行 |
| 4 | 证据回查（quote/锚点可复核） | **未实现** | 无 writer、无回查接口 |
| 5 | 生命周期（五态、复核、关闭、版本） | **未实现** | 无 review 写入链路、无重解析处置 |

因此：不得使用“未引用文献 finding 已实现”的表述；只能写“资格判定已实现，创建/持久化/回查/生命周期未实现”。

### 5.3 证据锚点必须回答的五问

| # | 问题 | 设计上由什么承载 | 现状 |
|---|---|---|---|
| 1 | 哪条文献被判未引用 | `reference_id` + 快照（reference_id/seq_no/title/document_id） | 快照结构规范已定，未写入 |
| 2 | 该文献原文是什么、如何回查 | `quote`（条目原文）+ 段落序号/字符区间 | 条目原文可取自 `references.raw_text`；段落索引未持久化（见 5.5） |
| 3 | 扫描了哪些正文范围 | `locations_json`/诊断中的扫描范围与覆盖声明 | 诊断 JSON 有覆盖与扫描段数，未进入 finding |
| 4 | 支持范围内识别了哪些格式 | 语法覆盖（仅方括号数字）与未支持格式信号 | 诊断有 `unsupported_signals`，未进入 finding |
| 5 | 为何能得出“支持范围内未发现引用”、当时覆盖如何 | `trigger_reason` + 覆盖条件 + 文档级限制 | 规范允许可读说明，但无字段承载“覆盖快照”，需决策 |

结论：仅靠 `paragraph_index + quote` **不足以**回答第 3–5 问；方案 B 还必须把“覆盖/语法/映射/编号”当时的判定条件作为证据的一部分（建议放入 `trigger_reason` 或结构化 `locations_json` 的元信息，需决策）。【待决策】

### 5.4 对 PDR 8.6 字段的逐项核查

| 字段 | 规范要求 | 方案 B 如何满足 | 风险/缺口 |
|---|---|---|---|
| `finding_type` | `citation_structure`/`evidence_gap` | 建议 `citation_structure`（引用结构问题），需确认 | 规范未指定 `uncited_reference` 的 finding_type |
| `signal_type` | 三值含 `uncited_reference` | 直接使用 | 无 |
| `paragraph_index` | NOT NULL，段落序号 | 条目所在段落索引 | 依赖条目段落索引持久化（5.5） |
| `quote` | NOT NULL，可回查 | 条目原文 | 只能证明条目内容，不能证明正文缺失 |
| `ref_snapshots_json` | NOT NULL，默认 `[]` | 一条数组元素 | 8.6/15.3 允许空数组（无引用类） |
| `snapshot_incomplete` | 0/1 | 元数据完整置 0 | 判定边界需定义 |
| `trigger_reason` | NOT NULL，可读说明 | 写“支持范围内未检出 + 四条条件均可靠” | 需固定模板，避免自由文本无法复核 |
| `detection_source` | 三值 | `rule_baseline` | 无 |
| `status` | 五态，默认 `open` | 创建即 `open` | 生命周期未实现 |
| `quote_hash` | NOT NULL + 唯一索引 | 待定公式 | 见 5.6 |

### 5.5 条目段落索引的可得性（关键缺口）

- `references` 表**没有段落索引列**；`parsers/reference_parser.extract_entries` 只在导入时产出 `paragraph_indices` 与 `position`，未持久化。【代码】
- 人工修改、删除、重排、手动新增后，`seq_no` 与条目顺序变化，无法从 `reference_id` 反推原始段落索引。【代码+推断】
- 因此方案 B 有两条路：
  - B1：新增持久化字段（需迁移，本轮禁止）——可靠但成本高；
  - B2：创建 finding 时按当前文档重新解析并匹配条目——重排/编辑后可能错位，必须在 `trigger_reason`/快照中标注“位置由重解析推导”。【待决策】
- 不得用 `paragraph_index=0`、`-1`、空 `quote`、`"N/A"` 等占位值凑约束。【规范禁止】

### 5.6 `quote_hash`：七问与结论

| # | 问题 | 结论 |
|---|---|---|
| 1 | 跨文档同文献是否允许同哈希 | 允许与否取决于是否把 `document_id` 纳入哈希；若纳入则不同文档必不同 |
| 2 | 同文档不同版本是否同一 Finding | 未知；去重索引不含 `document_id`，规范未定义 |
| 3 | 内容修改是更新还是新建 | 规范未定义；findings 无版本列，倾向新建并保留旧行，但需决策 |
| 4 | 同版本重复解析如何幂等 | 需哈希对同一输入稳定；`seq_no` 可变，**不得纳入** |
| 5 | 内容相同但实际不同的条目如何区分 | 可用 `reference_id` 区分；但 `reference_id` 跨文档版本不稳定（重传新建行） |
| 6 | 重排是否改变身份 | `seq_no` 变化不改变 `reference_id`；若哈希含 `seq_no` 则会产生重复 finding，故排除 |
| 7 | 旧报告快照如何回查 | 依赖快照内嵌引用与文件 SHA-256；当前无报告实现，无法验证 |

**结论：** 不批准任何未经论证的最终公式；v1 提出的 `sha256(document_id | seq_no | reference_id | quote)` 中 **`seq_no` 必须移除**（D1/D6 明确 `seq_no` 可变）；是否纳入 `document_id`、`reference_id` 需与“版本关系”一并决策。【待决策】

### 5.7 唯一索引与版本身份

- 现状：`ux_findings_dedup(project_id, paragraph_index, signal_type, quote_hash)`，不含 `document_id`。【代码】
- **不得只加 `document_id` 就宣布解决。** 必须同时设计：`project_id` + `document_id` + 版本身份 + `finding_type` + `signal_type` + 稳定锚点 + 幂等规则 + 历史保留 + 跨版本关联。
- 需要先回答：新版本是“新 Finding”还是“同一 Finding 的版本事件”？旧版本 Finding 是否只读保留？跨版本是否允许合并展示？
- 在回答前，维持方案 C，不写 findings 表。

### 5.8 迁移边界

本阶段**不迁移**。实施前必须先完成以下设计并获得批准：references 身份生命周期、锚点模型、Finding 身份模型、哈希、唯一索引、跨版本生命周期、历史报告回查、迁移与回滚方案。任何 schema 变更另立实施任务，不得夹带在业务修改中。

### 5.9 新增待决策事项（v2）

1. `uncited_reference` 的 `finding_type` 取 `citation_structure` 还是 `evidence_gap`。
2. 方案 B1（持久化条目段落索引，需迁移）与 B2（创建时重解析，允许位置漂移）二选一。
3. 覆盖/语法/映射/编号四条件如何进入证据（`trigger_reason` 模板或 `locations_json` 结构化元信息）。
4. 是否将 `document_id`、`reference_id` 纳入 `quote_hash`；`seq_no` 一律排除。
5. 跨文档版本是“新建 Finding”还是“版本事件”；旧 Finding 保留策略。
6. `ux_findings_dedup` 是否调整，以及调整后如何保持同版本幂等。
7. 报告快照如何展示“缺失证据”；当前报告层未实现，不得假装可回查。

---

## 6. v3 增量（2026-12-18）：锚点、哈希五层与版本身份

> **优先级声明：** v3 与 v1/v2 冲突处，以 v3 为准；v1 的 `sha256(document_id | seq_no | reference_id | quote)` 公式**撤回**（`seq_no` 可变）。v1/v2 的事实核查与待决策事项保留，不删除。

### 6.1 B1 与 B2 对比（不选定，待批准）

| 维度 | B1：持久化条目段落索引（需迁移） | B2：创建时重解析、允许推导不确定 |
|---|---|---|
| 锚点可靠性 | 高：入库即定 | 中/低：依赖重解析结果 |
| 重解析稳定性 | 高：不受解析器变化影响 | 低：解析规则变化会漂移 |
| 手动重排 | 高：索引随条目行保留 | 低：无法反推 |
| 手动修改 | 高 | 中：文本变化但仍可定位 |
| 重复解析（同文档） | 高 | 中 |
| 版本迁移 | 需回填；历史行无索引 → 必须允许未知 | 无需迁移 |
| 历史回查 | 高 | 低：旧 finding 无法重新验证锚点 |
| 实施复杂度 | 高（Schema + 回填 + 回滚） | 低 |
| 测试成本 | 中（迁移/回填/回滚） | 高（漂移场景多） |
| 迁移回滚风险 | 中/高 | 无 |
| **推荐** | **长期首选**，但必须先批准 Addendum 解释与迁移方案 | 仅可作为过渡，不得默认启用 |

结论：当前**维持方案 C**；B1/B2 均未获批，不得实施、不得迁移。

### 6.2 `quote_hash` 必须区分的五层

| 层 | 作用 | 可用组成 | 禁止 |
|---|---|---|---|
| 1 内容指纹 | 判断条目文本是否变化 | `sha256(规范化原文)` | 单独用作 Finding 身份 |
| 2 条目出现实例身份 | 区分同文档两条同内容条目 | `document_id + reference_id`（或 occurrence 序号） | 用 `seq_no`（可变） |
| 3 Finding 身份 | 一条 finding 是什么 | project + document + signal_type + 实例身份 + 锚点 | 只有内容哈希 |
| 4 文档版本身份 | 区分重传/新版本 | `document_id`（不可变） | 用文件 SHA-256 代替 |
| 5 去重键 | 唯一索引使用 | 对第 3 层做规范化哈希 | 拼接可变 `seq_no` |

硬规则：
- `seq_no` **不得**进入任何哈希层（D1/D6 可重排）。
- `SHA256(条目原文)` **不得**直接作为 Finding 唯一身份：两条内容相同但实际不同的条目会撞。
- 身份不确定时不得静默合并，必须 `snapshot_incomplete=1` 或拒绝创建。

### 6.3 八个边界场景

| # | 场景 | 期望行为（设计） |
|---|---|---|
| 1 | 同文档重复解析 | 同一 Finding 身份应幂等；若解析结果变化则旧诊断标过期 |
| 2 | 同文档两条同内容 | 由实例身份（reference_id）区分，不合并 |
| 3 | 条目重排 | 身份不变（`seq_no` 不入哈希）；锚点段落索引可能变化，需决策是否更新 |
| 4 | 内容修改 | 内容指纹变化 → 新 Finding 或旧 Finding 标失效（待决策） |
| 5 | 新文档版本 | 新 document_id → 新 Finding；旧记录只读保留 |
| 6 | 重复上传同一文件 | 若生成新 document_id，则视为新版本；若复用则需幂等（**当前行为未验证**） |
| 7 | 删除后恢复 | reference_id 稳定 → 身份可恢复；说明与 finding 需重新评估 |
| 8 | 身份恢复失败 | fail-closed：不自动绑定、不合并、不豁免 |

### 6.4 唯一索引候选（不选定）

候选 1（推荐评估）：

```sql
CREATE UNIQUE INDEX ux_findings_dedup_v2
  ON findings(project_id, document_id, finding_type, signal_type, anchor_fingerprint);
```

- `anchor_fingerprint = sha256(document_id | reference_id | content_fingerprint)`；
- 冲突案例：同一条目因不同原因重复检出 → 被合并为一条（需确认是否接受）；
- 迁移影响：需新增列 + 回填；历史行 anchor 为空时用部分索引 `WHERE anchor_fingerprint IS NOT NULL`。

候选 2（保留 paragraph_index）：

```sql
CREATE UNIQUE INDEX ux_findings_dedup_v2b
  ON findings(project_id, document_id, paragraph_index, signal_type, quote_hash);
```

- 冲突案例：重排后同一文献段落索引变化 → 生成重复 finding；
- 迁移影响：仅重建索引，但跨版本/重排问题未解决。

候选 3（稳定 Finding UID）：新增 `finding_uid` 列 + 部分唯一索引。

- 冲突案例：UID 生成规则本身需要身份模型；
- 迁移影响：新增列、回填、旧行允许 NULL。

结论：**不得只加 `document_id`**；三候选均需与 §6.1 的锚点选择、§6.3 的场景、历史保留策略一起批准。

### 6.5 证据完整性七问

| # | 问题 | 承载 |
|---|---|---|
| 1 | 哪条文献 | `ref_snapshots_json`（reference_id/seq_no/title/document_id） |
| 2 | 原文 | `quote` |
| 3 | 如何回查 | `paragraph_index` + 字符区间 + 快照 |
| 4 | 扫描了哪些正文范围 | `locations_json` / 覆盖声明 |
| 5 | 支持哪些格式 | 语法覆盖与未支持信号 |
| 6 | 当时覆盖率与限制 | 覆盖条件快照（需决策承载位置） |
| 7 | 为何作出该判断 | `trigger_reason` 固定模板 |

`quote` 只证明“被判定的条目是什么”，**不能单独证明正文无引用**；第 4–7 问必须同时具备，否则不得创建正式 Finding。

### 6.6 v3 待决策

1. B1 或 B2；若 B1，迁移与回填方案另行立项。
2. 五层哈希中第 2、3 层的具体组成（reference_id 是否足够）。
3. 唯一索引选候选 1/2/3；是否接受“同条目不同原因合并”。
4. 内容修改是新建还是失效旧 Finding。
5. 重复上传同一文件是否产生新 document_id（需实现核查）。
6. 覆盖条件快照的承载位置（`trigger_reason` 还是结构化字段）。
7. 旧报告快照回查方案（报告层未实现）。
