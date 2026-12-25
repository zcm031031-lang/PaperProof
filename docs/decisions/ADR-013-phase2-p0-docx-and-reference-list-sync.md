# ADR-013：阶段二 P0 DOCX 章节匹配、覆盖判定与两种同步状态独立

- **状态：** 已实施；身份依据规则**待批准、默认关闭**
- **日期：** 2026-12-13
- **关联：** PDR 5.1、7.4、10.3、10.4、10.5、10.6；TEST_PLAN M1–M5、MB1–MB10、SY1–SY5
- **上级文档：** `PaperProof_2.3_PDR.md`（**未修改**）、`PaperProof_2.3_TEST_PLAN.md`（本轮同步更新）、`docs/revisions/PaperProof_2.3_PDR_Addendum_01.md`（追加第 7 节）

## 1. PDR 10.5 与 TEST_PLAN 的冲突及处理

| 来源 | 原文要点 | 冲突 |
|---|---|---|
| PDR 10.5 第五步 | “文本不一致：同位置两侧均存在，归一化文本不同，且**不存在**任何可靠同一身份依据” | 无身份依据反而判 `text_mismatch` |
| TEST_PLAN M4 / MB5 | “同位置文本不同且无身份依据 → `unresolved`，不得判 `text_mismatch`” | 与 PDR 字面相反 |

**决策：** 采用 TEST_PLAN 的保守口径作为**默认行为**：同位置文本不同，默认一律 `unresolved`。PDR 10.5 的“文本不一致”仅在存在**独立可靠身份依据**时成立。该身份依据规则本身**待用户批准**，实现中以开关 `parsers.reference_list_matcher.IDENTITY_BASIS_DEFAULT_ENABLED = False` 控制，**默认关闭**。

- 开关关闭（默认）：同位置文本不同 → `unresolved`，依据 `identity_basis_disabled`。
- 开关显式打开：仅当 DOI 在两侧**均有效、完全相同、两侧各出现一次、且无相反文本证据**时 → `text_mismatch`，依据 `doi_identity`；其余仍为 `unresolved`（`no_independent_identity` / `doi_ambiguous` / `ambiguous_position`）。
- 两条路径均有测试；默认路径的测试名称明确写出“defaults to unresolved”。
- 两类差异在状态判定上都属于 `not_synced`，但页面解释必须不同（“文本不一致” vs “无法唯一确定”），且任何文案**不得**写成“文献内容错误”。

## 2. 解析覆盖只与参考文献章节范围绑定

`scan_coverage_json` 同时保留“全篇声明”和“章节判定”两层，但只有后者影响 `reference_list_sync`：

| 区域 | 全篇声明 | 是否导致 `unknown` |
|---|---|---|
| 页眉 / 页脚 | 声明未扫描 | **否** |
| 封面表格、章节外普通表格 | 完整解析则不声明；未完整解析则声明 | **否** |
| 章节外文本框 / OMML 公式 / 脚注引用 | 声明 | **否** |
| 章节内文本框 / OMML 公式 / 脚注引用 | 声明 | **是** |
| 章节内表格，且**完整解析**（无嵌套表格/文本框/公式/脚注） | 不声明为未覆盖 | **否** |
| 章节内表格，未完整解析 | 声明 | **是** |
| 未识别到章节标题 | 声明 | **是** |
| 章节内位置无法确定且可能影响抽取（截断、零条目） | 声明 | **是** |

实现要点：

1. 正文按 body 块顺序遍历，表格行作为 `source="table"` 的段落映射参与章节定位与条目抽取，不再“看到表格就判覆盖不足”。
2. `_table_rows` 逐单元格读取文本，并检测嵌套表格、文本框、OMML、脚注引用；任一存在即 `fully_parsed=False`。
3. 章节判定只检查 `paragraph_range` 内的段落/表格行；`global_uncovered` 仅用于如实声明全篇未覆盖区域，不参与状态判定。
4. 仍如实声明 python-docx 技术边界（PDR 5.1 冻结文本），不宣称“全文扫描完成”。

## 3. 两种同步状态独立性审计

审计结论（代码层）：

- `citation_sync` 只由 `services.sync_service.mark_citation_not_synced` 写入；`reference_list_sync` 只由 `sync_service.recompute_reference_list_sync` 写入。
- 页面层 `ui/views.py` 不写 SQL、不做状态推导；排序/追加/删除/恢复按钮只调用 `services.reference_service`。
- `mark_citation_not_synced` 不触碰 `reference_list_sync*`；`recompute_reference_list_sync` 不触碰 `citation_sync*`。
- 任何操作（含页面点击路径）都**不会**把 `unknown` 改成 `synced`；`unknown` 只能由重算在章节可识别且覆盖充分时变为 `synced`/`not_synced`。

对应测试：`tests/test_sync_status.py`（状态映射 5 例 + 独立性/文案 5 例）。

## 4. 上传解析的版本竞态边界

顺序固定为：

1. 事务外读取当前文档版本（`base_current`）；
2. 事务外完成哈希、DOCX 解析、文件落盘；
3. `BEGIN IMMEDIATE`；
4. 事务内重新读取当前文档版本；
5. 与原值不一致 → 抛 `StaleDocumentVersionError`，整体回滚并删除本次上传文件；
6. 一致 → 新文档行、首次编号审计、两种同步状态、`is_current` 切换在同一事务内提交。

测试 `tests/test_paper_service.py::test_version_change_during_parse_aborts_without_partial_write` 在解析函数内插入另一次成功上传，验证：旧结果未写入、无半提交 `references`/审计行、上传文件已清理。

## 5. 真实库写入事件与双重拦截（如实记录）

**事件：** 本轮之前的测试过程中，曾出现测试写入真实库 `data/paperproof.db` 的情况（该文件在 2026-12-13 有非测试预期写入时间）。本轮**没有**修改、修复或清理真实库内容，也**没有**验证其当前数据是否完整；该风险不因新增拦截而消除。

已实施的双重/三层拦截：

1. **测试工具层**：`tests/conftest.py` 的 `_isolate_runtime_paths` 自动把 `config.DB_PATH` 与 `config.UPLOADS_DIR` 指向 `tmp_path`；所有服务测试仍显式传 `db_path`。
2. **数据库工厂层**：`database/db.py::connect` / `guard_real_db` 在测试进程（存在 `PYTEST_CURRENT_TEST`）中**无条件**拒绝连接 `config.REAL_DB_PATH`；环境变量不可绕过。
3. **初始化/迁移层**：`scripts/init_db.py::initialize` 与 `main` 同样无条件拒绝真实库；人工真实库验证只能在非 pytest 进程中执行，并自行承担写入风险。
4. **CLI 层**：`scripts/init_db.py::main` 在测试进程中拒绝对真实库执行初始化/迁移。

对应测试：`tests/test_real_db_guard.py`（用临时路径扮演“真实库”，不打开真实库文件；包含“设置旧绕过变量仍拒绝”与“非 pytest 进程保留合法连接”两类用例）。

## 6. TEST_PLAN 同步更新

- M4 / MB5 的“`unresolved`、不得判 `text_mismatch`”保持不变，并补充“身份依据规则待批准、默认关闭”。
- 新增本轮实现状态：6.1 八类分类、6.2 状态映射与独立性、6.3 覆盖 10 项、6.4 版本竞态、6.5 页面 AppTest、6.6 真实库守卫。
- 其余未实现测试仍标记“待实现、待运行”，不得据本 ADR 声称整体测试通过。

## 7. 未执行 / 未关闭风险

- 身份依据规则（DOI）**未获批准**，默认关闭；打开后的产品口径未定。
- 未做真实学校模板 DOCX 的大样本验证；文本框、跨栏、复杂合并表格的实际覆盖率未知。
- 真实库 `data/paperproof.db` 的历史写入影响**未评估**。
- 并发上传竞态只在单进程内注入验证，未做多进程真实并发压测。
