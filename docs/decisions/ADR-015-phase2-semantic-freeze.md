# ADR-015：阶段一语义冻结（正文引用与 citation_sync）

- **状态：** 已实施；C 项方案 C 已批准；2 项 finding 转正口径待定
- **日期：** 2026-12-15
- **范围：** 仅语义核对、必要修正、文档收口、专项测试；不进入 O10、不做报告层、不做端到端验收
- **关联：** PDR 5.3、5.6、7.4、9.2、10.1、10.2、10.6；ADR-013、ADR-014；Addendum 第 9 节
- **注意：** 内部开发阶段 P1（正文引用）≠ PDR 功能优先级 P1；方括号引用提取在 PDR 中是 **P0**。

## 1. 冻结口径（A–G）

| 项 | 已确认语义 | 实现位置 | 测试 |
|---|---|---|---|
| A | 正文多次引用同一编号属正常；只有参考文献列表内部不同条目同编号才是编号冲突 | `parsers/citation_parser.py::resolve_citations` 不去重编号；`services/sync_service.py::_docx_number_conflicts` 只统计列表内部冲突 | `test_citation_sync.py::test_repeated_citation_is_normal_and_counted_separately`、`::test_docx_reference_number_conflict_is_diagnostic_only` |
| B | `[2024]` 等只记解析诊断并保留位置；不判映射失败、不识别为作者—年份、不改变 `citation_sync` | `parsers/citation_parser.py::_parse_group`（`ambiguous_year_like`）；`sync_service._compute_citation_detail` 将年份类排除在 hard issue 之外 | `test_citation_parser.py::test_ambiguous_year_like_is_diagnostic_not_citation`、`test_citation_sync.py::test_ambiguous_year_like_does_not_force_not_synced` |
| C | `uncited_reference` 是 PDR 5.6 正式 finding，不改变 `citation_sync`；仅有效非空条目；排除参考文献章节/目录/页码/页眉页脚；学生已说明用途的不生成；**覆盖不足不得断言确定未引用** | `sync_service._compute_citation_detail` 的 `uncited_references` 与新增 `uncited_conclusive`；`ui/views.py` 不确定时使用“可能未被正文引用”文案 | `test_citation_sync.py::test_uncited_reference_is_diagnostic_only`、`::test_uncited_is_not_conclusive_when_coverage_is_insufficient`、`test_app_sync_page.py::test_page_shows_citation_coverage_unknown_reason` |
| D | 系统编号**明确不连续**且信息可可靠读取 → `citation_sync=not_synced`；只有无法可靠建立映射/信息不足 → `unknown` | `sync_service._numbering_unreliable`；`_compute_citation_detail` 分流 `numbering_not_contiguous` / `numbering_unreliable` | `test_citation_sync.py::test_explicitly_discontinuous_numbering_is_not_synced`、`::test_numbering_verdict_only_uses_unknown_for_unreliable_information` |
| E | 两状态严格独立，仅 `sync_service` 写入；不互相推导/覆盖；UI 不推导 | `services/sync_service.py`（唯一写入口）；`ui/views.py` 只读展示 | `test_sync_status.py::test_direct_state_writes_do_not_touch_the_other_state`、`::test_view_models_keep_two_states_separate_and_distinct_wording`、`test_app_sync_page.py` |
| F | 末尾追加：连续时快路径；追加后复查唯一性与连续性、执行新文献引用检查、重算 `reference_list_sync`；不得改 `citation_sync`；不连续/映射异常回滚转人工 | `services/reference_service.py::append_reference`（`_validate_contiguous`、`_assert_contiguous`、`preserve_status=True`） | `test_append_reference.py`（含非连续拒绝）、`test_citation_sync.py::test_append_refreshes_diagnostics_but_preserves_status` |
| G | 区分“没有发现引用”与“无法确认是否存在引用”；不得因部分格式成功宣称全文覆盖 | `sync_service` 的 `no_citations_found` 诊断；`citation_parser.UNSUPPORTED_NOTES`；`views._render_citation_details` | `test_citation_sync.py::test_zero_citations_is_synced_with_explicit_uncertainty_note`、`test_app_sync_page.py::test_page_distinguishes_no_citation_found_from_confirmed_absence` |

## 2. D 项行为变更（唯一行为改动）

- 旧实现（ADR-014 C8，待确认）：任何编号异常 → `unknown`。
- 新口径：`numbering_not_contiguous` → `not_synced`；`numbering_null` / `numbering_duplicate` → `unknown`（信息不足/重复，无法可靠映射）；一律不重排。
- 依据：本轮用户确认口径 D；PDR 10.2 “检查发现编号映射异常 → not_synced；无法可靠建立映射 → unknown”。
- 影响：`test_citation_sync.py` 原 `test_invalid_system_numbering_is_unknown` 改名并改为断言 `not_synced`；新增判定函数测试；ADR-014 C8 已改为“已决定”。

## 3. C 项定稿：方案 C（已批准，2026-12-15）

PDR 5.6 只定义 `uncited_reference` 的生成条件与排除范围，**未规定扫描覆盖不足时如何处理**。已批准采用方案 C：

- **触发条件：** `citation_coverage_ok=false`（正文文本框、脚注/尾注、未完整解析表格、正文截断、段落未纳入映射）。
- **候选列表与 findings 边界：** 覆盖不足时，`uncited_reference` 只进入候选列表（`detail.uncited_references`），`uncited_conclusive=false`；**不写 findings 表**，不参与项目状态聚合，不改变 `citation_sync`。
- **页面措辞要求：** 标题使用“可能未被正文引用的系统文献（结果不确定）”；必须出现“覆盖不足，无法断言”；不得使用“确定未被引用”“文献内容错误”等确定性表述。
- **覆盖恢复后：** 重算可恢复 `uncited_conclusive=true` 并继续作为诊断展示；**是否转为正式 finding、何时写入 findings 表，PDR 无依据 → 待定**，本轮不自行补规则。
- **编号异常时：** 当前同样不作确定结论（与覆盖不足同属“信息不可靠”，工程保守）；该口径 PDR 未单独规定 → 待定。
- 代码已符合，本轮只补充页面措辞与断言；未改动状态语义。

## 4. 五处旧断言审查

| # | 原断言 | 原保护语义 | 修改原因 | 新规范依据 | 保护是否丧失 | 替代保护 | 掩盖回归风险 |
|---|---|---|---|---|---|---|---|
| 1 | `test_paper_service.py` 成功上传后 `result["citation_sync"] == "unknown"` | 上传成功但未做引用检查时状态为 unknown | P1 已实现检查，固定 unknown 会掩盖“检查未执行” | PDR 10.2 unknown→synced | 原“未检查”语义不再适用 | 新增断言 `reason_code != metadata_unavailable`、`coverage.sufficient=True` | 低；若检查未执行，reason/coverage 断言会失败 |
| 2 | 同上 `document[4] == "unknown"`（数据库行） | 新行默认值为合法三态且初始 unknown | 同上 | PDR 8.2 默认值 + 10.2 | “默认值=unknown”不再由此用例保护 | `test_schema.py::test_documents_citation_sync_defaults_to_unknown_and_detail_null` | 低 |
| 3 | `test_paper_service.py::test_reupload...` `second["citation_sync"] == "unknown"` | 新版本不得继承旧状态 | 新版本完成真实检查，结果可为 synced | PDR 10.2 新行不继承 | 原“必定 unknown”语义被替换 | 保留旧行 `not_synced` 不变、旧诊断 stale、新行 checked_at 与 reason 断言 | 低；若不继承被破坏，旧行断言会失败 |
| 4 | `test_sync_status.py` 追加前后 `citation_sync == "unknown"` | 追加不得修改 `citation_sync` | 上传阶段已算出 synced；追加仍须保持原值 | PDR 9.2/10.2 | 否；“追加不改状态”仍完整保护 | 前后值相等断言 + `status_preserved_after_append` | 低 |
| 5 | `test_append_reference.py` 空列表追加后 `citation_sync == "unknown"` | 追加不得凭空改状态 | 同上 | PDR 9.2/10.2 | 否 | 新增 before/after 等值断言与诊断原因断言 | 低 |

结论：5 处均为“实现语义变化”，无一处仅靠改断言且缺少替代保护；未发现掩盖回归。

## 5. 测试与文档状态
- 已实现 / 已测试通过：A、B、C（方案 C：候选列表、不写 findings、页面“覆盖不足，无法断言”）、D、E、F、G。
- 待定：覆盖恢复后候选是否转为正式 finding；编号异常时未引用候选的最终口径。均因 PDR 无依据，不自行补规则。
- 未测试：真实 2.2 历史库迁移兼容性、真实学校模板大样本、多进程并发压测、报告层。
- 本轮不进入 O10；不改变阶段一 B 的 `CONDITIONALLY PASSED — O10 PENDING`。

## 6. 2026-12-16 补充修正（候选提交审阅）

| 项 | 结论 | 实现/证据 |
|---|---|---|
| 真实库保护 | 原实现可被 `PAPERPROOF_ALLOW_REAL_DB=1` 在 pytest 中绕过，问题真实存在；已改为 pytest 无条件拒绝，连接/初始化/迁移/CLI 全覆盖；非 pytest 保留合法连接 | `database/db.py::guard_real_db`、`scripts/init_db.py::initialize/main`；`tests/test_real_db_guard.py` 5 项 |
| 零可识别引用 | 原 `uncited_conclusive = coverage_ok and not numbering_issues` 会在作者—年份/上标等零引用文档中误判“确定未被引用”；已分五档，仅 `confirmed` 具备 finding 依据 | `sync_service._uncited_status`；`tests/test_citation_sync.py`、`test_app_sync_page.py` |
| 表格覆盖 | 原 `entry_count=0` 会跳过“仅有未支持内容”的表格；已增加 `has_content`，真空表格不降级、有内容但未完整解析必须计为信息不足 | `parsers/docx_parser.py::_table_rows/_build_coverage`、`sync_service._citation_coverage_ok`；`tests/test_docx_coverage.py` |
| 表格相邻单元格 | 原按文本去重会误删两个独立但同文的单元格；已改为按底层 `w:tc` 身份判断合并 | 同上；`test_adjacent_identical_cells_are_not_deduplicated`、`test_merged_cells_are_deduplicated_by_structure` |
| `CONTENT_LIMIT_BYTES` | 原按字符数计，与“字节”不符；已按 UTF-8 实际字节计，2 MB 数值不变 | `docx_parser._utf8_len`；中/英/混排 3 项测试 |
| stale 诊断 | 原 stale 缺 coverage，页面会误走“覆盖不足”；已保留 `previous_counts`/`previous_coverage`，页面区分“诊断过期/覆盖不足/解析失败” | `sync_service.mark_citation_not_synced`、`ui/views.py`；服务与 AppTest 各 1 项 |
| 补充材料角色 | 原上传 `supplement` 也会调用 `demote_current_main`，会错误降级主文档；已限定 `role='main'`，补充材料 `is_current=0` | `services/paper_service.py`、`repositories/document_repo.py`；`test_supplement_upload_does_not_demote_current_main` |
| 逐条 uncited | 原按全篇汇总，无法说明某条文献为何是候选/确定；已按每条文献输出五维与结论，仅 `confirmed_uncited` 具备 finding 依据 | `parsers/citation_parser.py::assess_uncited_references`、`sync_service`；`test_citation_sync.py` 6 项 + 页面 1 项 |
| 真实库探测/备份 | 原 `backup_database`、`_existing_version` 未受守卫；已补 `guard_real_db`，pytest 下四动作均拒绝 | `database/db.py`、`scripts/init_db.py`；`test_real_db_guard.py` 7 项 |

## 7. 风险

- 真实 2.2 历史库迁移兼容性**仍未验证**。
- 编号为空的 `unknown` 分支在数据库触发器/唯一索引下通常不可达，目前仅由纯判定函数与防御代码覆盖。
- 未引用文献在覆盖不足时仅作候选，可能与未来正式 finding 规则不一致，需规范澄清后统一。
- 报告层不存在，无法验证报告中的同步状态。
