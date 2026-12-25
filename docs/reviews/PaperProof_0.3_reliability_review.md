# PaperProof 0.3 可靠性验收报告

- 验收对象：0.3 已交付的“参考文献人工编辑与确认”“Crossref / OpenAlex 元数据核验”
- 验收日期：2026-12-20
- 验收性质：只做可靠性验收与最小缺陷修复，不新增功能、不改 Schema、不改冻结 PDR、不触碰真实库
- 运行环境：`d:\PaperProof\.venv`，Python 3.11.9，Windows / PowerShell 5
- 数据环境：全部使用 `tempfile.mkdtemp()` 下的独立临时库与临时 DOCX，`config.DB_PATH` 在脚本内显式指向临时库
- 冻结/草案阅读：`PaperProof_2.3_PDR.md`、`docs/revisions/PaperProof_2.3_PDR_Addendum_02.DRAFT.md`、`docs/decisions/ADR-016-uncited-finding-representation.DRAFT.md`、`docs/decisions/ADR-017-pytest-real-db-guard.DRAFT.md`、`docs/review/design-review-2026-12-18.md`（五份文件实际存在，路径与给定名称一致；草案一律按“待批准”处理，未作为生效规范，也未实施其中待决策事项）

---

## A 总体结论

**有条件通过。**

0.3 的“文献管理与核验基础”在数据层面已经可用：原始文本不可覆盖、编辑/确认可持久化、外部核验可区分成功/候选/未找到/失败/信息不足、失败不覆盖既有结论、缓存与来源可追溯。但验收中发现并修复了 4 项直接违反冻结 PDR 的核心缺陷（缓存顺序、判定规则、作者名序、来源层结果未落库）；仍存在 1 项需要决策才能修的审计缺口（人工确认无追加式历史，与 D7 的审计精神不一致）和 3 项 P2 能力缺口（编辑后不自动重跑、跨来源候选未按 DOI 去重合并、无批量核验）。

因此：**可以进入下一阶段的学术审查证据链建设，但必须以本报告 F 节的文档审批与数据模型决策先行完成为前提**；在这些前提完成前，0.3 只能定位为“可演示的文献管理 + 单条核验基础”，不能对外宣称具备可审计的人工确认链。

---

## B 验收结果表

| 检查项 | 结果 | 证据 | 问题 |
| --- | --- | --- | --- |
| 缓存正确性 | 通过（修复后） | 修复前探针：同内容二次核验 `source_type=local_cache`、假客户端调用次数 0；修复后：`source_type=live_api`、调用次数 1、候选为本次新结果；失败回退时 `source_type=local_cache`、`query_time` 为原始查询时间、`fallback_reason=超时`；`verification_records` 保留 `live_api`+`error`+`local_cache` 三条 | 修复前违反 PDR 5.5“优先实时 API”（已修） |
| 来源隔离 | 通过 | 每一行记录都带 `source_name`/`source_type`；Crossref 记录 `query_value=10.1038/nature14539`、OpenAlex 记录独立成行；聚合按来源取最新成功记录（`verification_states` 递归计算 `is_current`）；跨源结论冲突时 `references.match_status=needs_review` 且 `diff_json.source_conflict=[{Crossref:matched},{OpenAlex:not_found}]` | 无 |
| 失败与过期记录 | 通过 | 失败只追加 `query_status=error`、`match_status=NULL`，`references` 结论不变（探针 3：TTL=0 失败后仍为 `inconsistent`）；TTL 过期不复用；旧成功记录不覆盖新结果、新结果覆盖旧结论且旧记录保留；编辑后 5 条旧记录 `is_current` 全为 `False`、`latest_success=None` | 无 |
| 人工确认指纹 | 有条件通过 | 独立临时库 36/36 检查项 PASS：`raw_text` 不变、`confirmed_text` 正确、`edited_fields` 记录 fields/at/role/change_count、`sha256` 指纹生成、逐字段（标题/作者/年份/DOI/期刊/确认文本）修改后 `confirmed=False, stale=True`、无修改重复确认不误判、非法年份与过期 `expected_updated_at` 无部分写入、第二个文档版本不继承确认 | 确认历史只有“最后一次”：重复确认会覆盖上一枚指纹，无追加式审计（P1-5） |
| OpenAlex 真实接口 | 通过 | 真实网络：OpenAlex DOI 返回 HTTP 200、1938 ms，原始字段 `title=Deep learning / publication_year=2015 / doi=https://doi.org/10.1038/nature14539 / type=review / authorships=3 / venue=Nature`；归一化后作者 `['Yann LeCun','Yoshua Bengio','Geoffrey E. Hinton']`；Crossref 同 DOI 返回 200、3125 ms；两个不存在的 DOI 均返回空列表（404 视为“未找到”，不抛错）；合成响应测试：空 results、缺 authorships、404、500、结构异常均有确定行为 | 修复前作者名序导致 OpenAlex 误判“作者冲突”（已修） |
| 真实论文样本 | 通过（存在已知抽取瑕疵） | 样例 DOCX 上传：`success / 3 条 / citation_sync=not_synced / reference_list_sync=synced`；`raw_text` 完整保留 `[1] …`；人工修正 `venue=Nature`、`year=2015`、`doi` 后真实 Crossref 核验 `matched`，库内 `venue=Nature`；两条中文/无 DOI 文献均 `insufficient_information`、0 条记录（未伪造成功） | `venue` 抽成 `Nature, .`（P3-1）；中文短标题无法检索（已知限制） |
| 现有产品回归 | 通过 | `.\.venv\Scripts\python.exe -m pytest -q` → **381 passed, 2 skipped, 0 failed**（106.94s）；覆盖上传、解析、版本、方括号/上标引用、两种同步、未引用诊断、编辑、确认、核验、反馈；未删除或弱化既有断言（仅 2 处按冻结规范修正，见 E-4） | 无 |

---

## C 缺陷清单

### P0（数据丢失 / 错误覆盖 / 真实库风险）

未发现。原始提取文本在编辑、确认、核验、失败、并发冲突各路径下均未被覆盖；真实库 `data/paperproof.db` 的 SHA256（`2B1BFD59…37A4EFF`）、大小（188416）、mtime（2026-12-13T13:39:36Z）在验收前后完全一致；所有写入都在临时库。

### P1（核心核验结果错误）

**P1-1 缓存优先于实时接口，违反 PDR 5.5（已修复）**
- 复现（修复前）：同一文献先用真实客户端核验成功，再换一个会返回不同候选的假客户端，同来源同内容二次核验 → 返回 `local_cache`，假客户端调用次数 0，候选仍是旧候选。
- 影响：7 天 TTL 内的所有“执行核验”都不会访问实时接口；演示与验收会长期停留在旧结果，且与冻结的“优先实时 API、失败才读缓存”相反。
- 修复：`verify_reference` 改为先建客户端并在事务外调用；`IntegrationError` 时先落 `error` 记录，再按 TTL 读取同来源同 `query_hash` 的成功缓存回退，`source_type=local_cache`、`query_time` 沿用原始时间，并在返回结果中带 `fallback_reason`。

**P1-2 判定规则违反 PDR 12.1 的多条硬约束（已修复）**
- 复现（修复前）：作者缺失 → `matched 0.9`；年份缺失 → `matched 0.9`；DOI 相同但年份冲突 → `matched 0.95` 且 `conflicts=[]`；DOI 不同但标题高度相似 → `inconsistent 0.7`；Crossref `matched` + OpenAlex `not_found` → 聚合 `matched`。
- 影响：会产生“假匹配成功”与“把疑似同一文献判成冲突”，直接污染核验结论与后续证据链。
- 修复：`decide()` 重写为规则表——DOI 相同仍需检查年份/作者/标题冲突；`matched` 必须同时满足年份一致与作者交集；DOI 不同但标题高度相似判 `needs_review`；多候选结论不一致判 `needs_review`；`_aggregate_status` 在来源结论不一致时判 `needs_review` 并写入 `source_conflict`。

**P1-3 作者名序导致 OpenAlex 被误判为“作者冲突”（已修复）**
- 复现（修复前真实网络）：引用 `LeCun Y, Bengio Y, Hinton G` 对 OpenAlex 返回的 `Yann LeCun, Yoshua Bengio, Geoffrey E. Hinton` → 旧实现只取姓名首词（`yann/yoshua/geoffrey` vs `lecun/bengio/hinton`）→ 判 `inconsistent`，同一篇 Nature 论文被判冲突。
- 修复：姓名比较改为“整名相同或共享 ≥3 字符拉丁片段”，同时保留中文整名比较；修复后同一样本对 Crossref / OpenAlex 均为 `matched`，库内两条记录 `match_status=matched`。

**P1-4 来源层结果未落库，违反 PDR 5.4 三层语义（已修复）**
- 复现（修复前）：单条成功查询写入 `verification_records` 后 `match_status` 为 `NULL`，只有 `references` 有聚合结论。
- 影响：历史记录无法自证“该来源该次查询当时的结论”，规则演进后旧记录含义漂移。
- 修复：`insert_record` 增加 `match_status` 参数并写入既有列（非新增列），失败记录写 `NULL`；列表历史新增“单源结果”列。

**P1-5 人工确认缺少追加式审计（未修复，需决策）**
- 现状：确认只写 `edited_fields` 里的单个 `confirmed{at,role,fingerprint}`；再次确认会覆盖上一枚指纹与角色、时间，无法回答“谁在何时确认了什么内容”，也不进入 `reference_confirmations`。
- 复现：连续两次 `confirm_reference`（中间修改字段）后，`edited_fields` 只保留最后一次确认。
- 影响：对“学术审查证据链”而言，人工确认不可审计、不可回放；这是本阶段唯一阻断“宣称具备审计链”的问题。
- 最小修复路径（需决策，本轮未实施）：二选一——(a) 在既有 TEXT 字段内改为追加数组 `confirmations: [{at, role, fingerprint, fields}]`，不改 Schema；(b) 明确内容确认与 D7 机器结果确认的映射后启用 `reference_confirmations`（涉及 D7 冻结语义，必须先有批准结论）。

### P2（部分场景不完善）

- **P2-1 编辑后不自动重跑核验**：PDR 5.2 写“须重跑相应元数据核验”，当前实现是“旧结论立即失效 + 用户手动点执行核验”。可解释为“不得沿用旧结果”，但与“自动重跑”的字面要求有分歧，需要规范解释。
- **P2-2 跨来源候选未按 DOI 强键去重/合并**（PDR 12.3）：当前只做“逐源取最新成功记录 + 结论聚合”，没有把两个来源的候选合并为一份“取字段更完整者”的综合候选；用户需分别对两个来源各点一次。
- **P2-3 无批量核验**（PDR 12.4-1）：`verification_batches` 表存在但未使用；接口与展示均为单条。
- **P2-4 历史表未展示查询参数与 HTTP 细节**：`query_value`、`http_status`、`latency_ms` 已落库，但页面历史列只有时间/来源/方式/结果/单源结果/候选数/错误；追溯原始查询需查库。

### P3（界面体验）

- **P3-1 期刊字段抽取瑕疵**：`… Deep learning. Nature, 2015. …` 被抽成 `venue="Nature, ."`（多出标点），需人工改一次；不影响原始文本与核验结论。
- **P3-2 缓存回退提示不够显式**：失败回退时页面同时显示“匹配成功（本地缓存）”与“最近一次查询失败”，但没有一句“本次因实时失败而回退缓存”的合并提示。
- **P3-3 状态色块只按聚合状态着色**，来源冲突时仅追加一行 caption，视觉层级偏弱。

---

## D 已知限制（不是本轮新发现）

1. 未启用预置演示数据回退（PDR 5.5 中为“可使用”，非必须）；`demo_data` 仅保留标签，代码不会产生该记录。
2. 仅识别方括号数字引用与上标数字引用；作者—年份、脚注/尾注未支持，本轮未扩大。
3. 中文标题归一化后不足 8 字符时判“信息不足”，不发请求（保守策略）。
4. 标题相似度为字符集合 Jaccard（≥0.9 才视为“高度相似”），对短标题不敏感：`Deep learning` vs `Deep learnin` 相似度 0.888，不会进入“高度相似”分支；该限制只影响候选召回，不会产生 `matched`。
5. 缓存以“查询内容 + 来源”为键，同内容的跨文献/跨项目查询会共享同一条真实成功缓存；仅在实时失败时使用，且候选与原始查询完全一致。
6. `Crossref` 返回 `journal-article`、`OpenAlex` 返回 `review` 等类型差异不参与判定。
7. 仅对单条文献执行核验，无批量与自动双源编排。
8. 作者—年份引用、脚注尾注、Finding、学生说明、教师复核、正式报告、登录隔离均未实现，属于下一阶段/待批准范围。

---

## E 测试证据

### E-1 环境与数据隔离
- Python：3.11.9（`.venv`）
- 临时库：`%TEMP%\pp_review_035`、`%TEMP%\pp_probe_*`、`%TEMP%\pp_fp_*`、`%TEMP%\pp_live_*`、`%TEMP%\pp_sample_*`、`%TEMP%\pp_cache_*`
- 真实库：`data/paperproof.db` 前后 SHA256 一致（`2B1BFD59DBE4583FE6A61CAF8EC8500E3C1A87F57D32F083D758F7FEE37A4EFF`）、188416 字节、mtime 未变；未执行迁移/checkpoint/写入
- 真实外部接口：本报告第 3、4 阶段使用过真实 Crossref 与 OpenAlex（仅读取），未在测试进程内触网——pytest 全部使用假客户端/合成响应

### E-2 回归结果
命令：`.\.venv\Scripts\python.exe -m pytest -q`
结果：**381 passed, 2 skipped, 0 failed**（106.94s）
基线（上一轮）：375 passed, 2 skipped；本轮新增 6 条测试，全部通过。

### E-3 专项探针（临时库，可复现）
| 探针 | 覆盖 | 结果 |
| --- | --- | --- |
| `probe_before.py`（修复前/后各跑一次） | 缓存顺序、判定规则 7 条、来源层记录、跨源冲突 | 修复前 7 项中 6 项不符合冻结规范；修复后全部符合 |
| `fingerprint_checks.py` | 编辑持久化、指纹、逐字段失效、失败无部分写入、版本隔离 | 36/36 PASS |
| `live_api_checks.py` | Crossref/OpenAlex 真实接口、合成响应健壮性、服务层真实聚合 | 见 B 表；修复后两来源均 `matched`，记录 `match_status` 已落库 |
| `sample_checks.py` | 真实 DOCX 样本、抽取、人工修正、中文/无 DOI、边界字符串 | 见 B 表；`insufficient_information` 未伪造成功 |
| `cache_edges.py` | 新结果覆盖旧结论、失败回退、TTL 过期、跨项目缓存、编辑后 `is_current` | 5/5 场景符合预期 |

### E-4 对既有测试的修改（说明原因，未弱化校验）
1. `tests/test_verification_service.py::test_cache_hit_is_marked_as_local_cache`
   - 原断言：第二次核验（客户端抛错）直接命中缓存，记录为 `["live_api","local_cache"]`。
   - 原因失效：PDR 5.5 要求实时优先；修复后失败路径会先写 `error` 再写 `local_cache`。
   - 新断言：记录序列 `["live_api","live_api","local_cache"]`、状态序列 `["success","error","success"]`、`fallback_reason="断网"`、`records[2].match_status="matched"`；另新增“实时优先”用例 `test_live_api_is_preferred_over_cache`。
2. `test_cross_source_keeps_best_evidence` → `test_cross_source_conflict_is_needs_review`
   - 原断言：Crossref `matched` + OpenAlex `not_found` → 聚合 `matched`（按优先级取优）。
   - 原因失效：PDR 12.1-9 要求来源结论冲突判 `needs_review`。
   - 新断言：聚合 `needs_review`、`source_conflict=[{Crossref:matched},{OpenAlex:not_found}]`、`references.match_status=needs_review`、两来源各自记录 `match_status` 为 `matched`/`not_found`。
3. 其余原有断言未删除、未放宽；`_records` 辅助函数因新增 `match_status` 列同步调整列序。

### E-5 本轮修复清单（代码）
- `services/verification_service.py`：实时优先 + 缓存回退；判定规则重写；作者姓名比较；`source_conflict` 聚合；`fallback_reason` 返回；`verification_states` 暴露 `source_conflict`。
- `repositories/verification_repo.py`：`insert_record` 写入 `match_status`。
- `ui/view_models.py`：历史表新增“单源结果”。
- `ui/views.py`：展示“跨来源结论冲突”说明。
- 未改 Schema、未改 `SCHEMA_VERSION`（仍 2302）、未改迁移、未改 PDR/ADR、未执行 O10、未改真实库。

### E-6 未执行项及原因
- 未做浏览器手工复测：本轮聚焦数据与接口正确性；页面链路已由 AppTest（上传→解析→编辑→保存→确认→执行核验）覆盖，上一轮已完成真实浏览器实测。若需 UI 视觉复测，可作为后续单列任务。
- 未做批量核验、双源自动编排、作者—年份/脚注引用：均超出本轮范围或属待批准决策。
- 审查过程说明（如实记录）：`fingerprint_checks.py` 初版未显式设置 `config.DB_PATH`，第一次运行在构造阶段就因目标文献不存在而中止，但确实打开过真实库连接（只读）。随后脚本立即改为显式指向临时库并加断言；真实库哈希、大小、mtime 复核未变。这也再次说明默认路径隔离需要脚本侧显式设置，不能依赖“不会误用”。

---

## F 下一阶段建议

**结论：有条件通过，可以在完成下列前置事项后进入“学术审查证据链建设”。**

必须先完成的文档审批 / 决策事项：
1. **批准或明确 ADR-016、ADR-017 草案状态**（未批准前，Finding 表示与真实库防误写规则不得被证据链开发默认采用）。
2. **决策人工确认的审计模型（P1-5）**：内容确认是否进入 `reference_confirmations`（涉及 D7 冻结语义），或采用 `edited_fields.confirmations` 追加数组；两种方案都需写明“确认 ≠ 核验成功、确认 ≠ 内容支持论点”。
3. **给出 PDR 5.2“编辑后须重跑”的解释口径**：是“旧结论必须失效、等待人工触发”，还是“保存后自动重跑一次”；若选后者，需要定义失败与限流的交互。
4. **确认 12.3 跨来源合并与 12.4 批量核验是否属于下一阶段验收标准**；若属于，需先补 DOI 强键去重/字段合并与批量入口的设计。
5. **登记本轮已修复的 4 项缺陷与 2 处测试断言修订**，避免后续以“原测试通过”为由回退到缓存优先或按优先级取优的旧行为。

若上述 1–3 未完成，则本轮结论降为“不通过进入证据链建设”；阻断项即 P1-5 与文档状态未定，最小修复路径见 C 节 P1-5 与 F-3。

本轮到此停止，未自动进入下一阶段。
