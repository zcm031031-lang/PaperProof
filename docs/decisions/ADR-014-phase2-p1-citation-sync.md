# ADR-014：阶段二 P1 正文引用提取与 citation_sync

- **状态：** 已实施；部分规则**待确认**
- **日期：** 2026-12-13
- **关联：** PDR 5.3、7.4、8.4、9.2、10.1、10.2、10.6；ADR-013；TEST_PLAN 3.2
- **上级文档：** `PaperProof_2.3_PDR.md`（**未修改**）、`docs/revisions/PaperProof_2.3_PDR_Addendum_01.md`（追加第 8 节）、`PaperProof_2.3_TEST_PLAN.md`（同步更新）

## 1. citation_sync 的定义与边界

- 正式定义：PDR 10.1（L1231–L1236）——“正文引用编号 ↔ 当前系统参考文献编号映射”，三态，存 `documents.citation_sync`。
- 只做机械一致性：不判断引用是否支持观点、不论证是否成立、不判断是否读过文献；页面与报告不得暗示已做此类审查。
- 与 `reference_list_sync` 严格独立：不互相推导、不互相覆盖诊断；`sync_service` 是唯一写入者。

## 2. 提取规则

- 支持：`[1]`、`[1,2]`、`[1, 2, 3]`、`[1-3]`、`[1,3-5]`、中文逗号 `[1，2]`。
- 每次出现单独记录；组合引用拆成多条关系，共享原始组合文本、组合位置、`item_index/item_count`。
- 统计：`occurrence_count`（出现次数）与 `distinct_reference_count`（涉及不同文献数）分别计算。
- 解析异常一律带 `paragraph_index / char_start / char_end / raw_token`：
  - `ambiguous_year_like`：单个四位年份（工程保护范围 1900–2100）；
  - `invalid_range`、`range_too_large`（`CITATION_MAX_RANGE_SPAN=20`）、`incomplete_token`、`illegal_number`、`invalid_token`；
  - 未闭合方括号且含数字 → `incomplete_token`。
- 不支持：作者—年份制、上标数字、脚注/尾注引用；页面与详情显式披露，不宣称全文引用覆盖。
- 去重键：`(paragraph_index, char_start, char_end, ref_number)`，同位置重复扫描不重复计数。
- 排除扫描：参考文献章节、目录点线行、页码行。

## 3. 匹配与状态规则

- 只用确定性规则：引用编号 → 有效参考文献 `seq_no`。
- 有效集合：未删除、`seq_no` 非空且 ≥1、文本非空。
- 单条出现的结果：`matched / out_of_range / internal_gap / soft_deleted / empty_text / ambiguous_mapping / illegal_number`。
- 状态优先级：
  1. 解析失败 / 元数据缺失 → `unknown`；
  2. 引用扫描覆盖不足 → `unknown`；
  3. 系统编号**明确不连续且信息可可靠读取** → `not_synced`（见 ADR-015 D 项）；
     编号为空或重复导致映射不可靠 → `unknown`（不重排）；
  4. 存在硬解析错误 → `not_synced`；
  5. 存在 dangling → `not_synced`；
  6. 其余 → `synced`。
- `ambiguous_year_like` 只作诊断，不单独把状态降为 `not_synced`。
- 未被正文引用的系统文献：独立诊断，**不影响** `citation_sync`（PDR 5.6 仅定义为 finding，无状态条款）。
- 零引用但覆盖充分：机械判定 `synced`，同时给出 `no_citations_found` 诊断，提示人工确认格式。

## 4. 覆盖判定（与 ADR-013 一致）

- 扫描：参考文献章节之外的普通段落 + 已完整解析的表格行。
- 导致 `unknown`：正文文本框、脚注/尾注引用、未完整解析表格、正文截断、段落未纳入映射。
- 不导致降级：页眉页脚、OMML 公式（PDR 5.3 未列为引用载体）、参考文献章节内的未支持结构。
- 全篇声明保留：仍声明“未完整解析整篇 DOCX”。

## 5. 版本、失效与事务

- 新 DOCX → 新 `documents` 行，检查在同一写事务内完成，不继承旧版本。
- 中间插入/删除/恢复/手动排序 → `citation_sync='not_synced'`，旧诊断写入 `stale=true` 失效标记，需重新检查。
- 末尾追加 → 按 PDR 10.2 **保持状态**，只刷新诊断（`status_preserved_after_append`）。
- 解析/哈希/落盘在事务外；`BEGIN IMMEDIATE` 内重读版本，过期拒绝；沿用 `write_transaction` 重试、触发器与审计。

## 6. Schema 与迁移

- 迁移 `2301 → 2302`：`documents` 新增
  `citation_sync_detail_json`、`citation_sync_checked_at`。
- 逐次出现记录保存在 detail JSON；不新建表，避免破坏既有外键/触发器/审计/唯一约束。
- 迁移由 `scripts/init_db.py` 包裹单事务：迁移前备份、失败整体回滚、版本校验、迁移后 `integrity_check` / `foreign_key_check` / 表与触发器检查。

## 7. 冲突与待确认项

| # | 冲突/空白 | 处理 | 状态 |
|---|---|---|---|
| C1 | 任务第 9 条“参考文献新增后旧状态失效” vs PDR 10.2“末尾追加保持原值” | 遵循 PDR：追加保持状态，仅刷新诊断（ADR-015 F 冻结） | **已决定** |
| C2 | `[2024]` 是否导致 `not_synced` | 只记 `ambiguous_year_like` 诊断，不单独降级（ADR-015 B 冻结） | **已决定** |
| C3 | 未被引用文献是否影响状态 | 独立诊断，不影响状态；方案 C 只进候选（ADR-015 C） | **已决定**（转正口径待定） |
| C4 | TEST_PLAN 原无引用提取组 | 新增 3.2 组并如实标注本轮状态 | 已更新 |
| C5 | Schema 无引用诊断字段 | 迁移 2302 增两列 | 已实施 |
| C6 | 上传后新行 unknown vs 解析完成可 synced | 同一事务内先插入再检查，写最终结果 | 已实施 |
| C7 | P0 测试断言上传后 citation unknown | 更新为实际检查结果 | 已更新 |
| C8 | 系统编号不连续应 not_synced 还是 unknown | **已按 2026-12-15 语义冻结修改**：明确不连续 → `not_synced`；编号为空/重复 → `unknown`（见 ADR-015 D 项） | **已决定** |
| C9 | 报告模块不存在 | 本轮不实现报告；报告要求标“依赖其他模块/未执行” | 未执行 |
| C10 | findings 表是否写 dangling/uncited | 本轮只写引用诊断，不写 findings | 依赖后续阶段 |

## 8. 测试与证据

- `tests/test_citation_parser.py`：格式、区间、中文逗号、年份、异常、位置、去重、表格、匹配状态、编号检查。
- `tests/test_citation_sync.py`：服务/数据库/视图模型全链路，覆盖全匹配、越界、重复引用、组合引用、未引用诊断、年份、硬错误、文本框覆盖、编号异常、软删除、追加保持状态、重排失效、两状态诊断互不覆盖。
- `tests/test_app_sync_page.py`：AppTest 渲染页面，断言两种状态并列、诊断表格与数据库一致、边界文案存在。
- `tests/test_migrations.py` / `test_migration_2200.py`：2302 迁移链、失败回滚、备份与完整性检查。

## 9. 未执行 / 未关闭风险

- 报告快照与 findings 流水线未实现，报告侧同步状态无法验证。
- 未做真实学校模板大样本验证；引用格式覆盖率未知。
- 上标、作者—年份、脚注引用不支持，只能依赖页面披露。
- 身份/年份/未引用/编号异常等规则仍待用户批准。
- 真实库历史写入影响未评估（见 ADR-013 §5）。
