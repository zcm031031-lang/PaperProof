# PaperProof 0.3 最终验收报告（DOI 判定修复 + 编辑后自动核验）

- 日期：2026-12-20
- 范围：只验收、不重新设计；本轮**未修改生产代码、未新增测试**（仅新增本报告）；补跑与临时库探针均在独立临时目录
- 环境：`d:\PaperProof\.venv\Scripts\python.exe`，Python **3.11.9**
- 临时库：pytest 使用 `%TEMP%\pytest-of-Lenovo\pytest-*/…`（`tests/conftest.py` autouse 夹具 + `database/db.py` 测试进程守卫）；专项探针使用 `%TEMP%\pp_accept_eplvy50b\accept.db`；未连接 `data/paperproof.db`

---

## 1. 验收结论（五项分别判定）

| # | 项目 | 判定 | 依据摘要 |
| --- | --- | --- | --- |
| 1 | DOI 判定修复 | **已验证通过** | 6 组场景的“判定函数 → Service 返回值 → `verification_records` → `references` → `diff_json/source_conflict`”逐层一致（§3）；DOI 冲突不再产生 `inconsistent`，作者缺失不再产生 `matched` |
| 2 | 编辑后自动核验 | **已验证通过**（整改轮补齐事务失败/缓存回退/写库失败） | 两阶段边界、保存失败/乐观锁不请求、网络失败不回滚、迟到响应丢弃、缓存回退来源可追溯均有测试或探针证据（§4、§11） |
| 3 | 测试统计 | **已核实并纠正** | 391 的来源：基线 383 收集（381 通过 + 2 跳过）+ 本轮 10 项新增 = 393，其中 391 通过；中断测试在 391 那次运行**之后**才写入，故当时未执行。整改轮后当前收集 401、通过 399、跳过 2（§2、§16） |
| 4 | 全量测试 | **已验证通过** | `392 passed, 2 skipped`，0 failed、0 error，退出码 0（§2） |
| 5 | 数据安全 | **已验证通过（主库）**；侧车状态**原因未知** | 主库 SHA256/大小/mtime 与基线一致；`data` 目录未见 `-wal`/`-shm`，消失原因无证据，不判定为正常或异常（§6） |
| — | 作者规则 / A′ / fp1 / Demo | **等待规范审批** | ADR-019、Addendum-03 未批准，未改生产规则、未实施 A′；Demo 归档未进代码（§5） |
| — | `save_reference_fields` 漏传清空 | **已修复并回归**（整改轮） | 见 §10：引入哨兵区分“未传入/显式清空/新值”，7 条新增测试通过 |

---

## 2. 测试证据（统计核实与补跑）

### 2.1 统计来源（可追溯部分）

| 项 | 数值 | 依据 |
| --- | --- | --- |
| 基线通过数 | 381 passed | 上一轮 `docs/reviews/PaperProof_0.3_reliability_review.md` E-2：`381 passed, 2 skipped`（同一 `.venv`） |
| 基线收集数 | 383 | 381 + 2 skipped |
| 本轮新增测试 | 10 | ①`test_doi_conflict_is_not_offset_by_strong_authors` ②`test_doi_equal_with_disjoint_authors_is_inconsistent` ③`test_doi_equal_with_missing_authors_is_needs_review` ④`test_weak_author_overlap_is_registered_risk_pending_adr019` ⑤`test_save_and_reverify_runs_single_source_after_commit` ⑥`test_save_and_reverify_keeps_edit_when_network_fails` ⑦`test_save_and_reverify_skips_verification_when_save_fails` ⑧`test_save_and_reverify_skips_verification_on_stale_lock` ⑨`test_save_and_reverify_insufficient_information_stays_unverified` ⑩`test_late_verification_result_is_discarded` |
| 中断测试 | 1（后补） | `test_interrupted_verification_keeps_edit_and_stays_unverified`，在“391 那次全量”之后写入，因此**未计入 391** |
| 391 的构成 | 393 收集 = 383 + 10 → **391 passed + 2 skipped** | 381 + 10 = 391，与 2 skipped 合计 393 |
| 当前收集 | 394 | 383 + 10 + 1（中断用例） |

**差异说明**：不是“少跑一项却报 391”的统计错误。391 对应的测试文件快照不含中断用例；中断用例是之后追加的，所以当前收集数比当时多 1。上一轮报告“391 passed”与当时实际执行一致，但**不能**用它代表当前快照，故本轮补跑后以 392 为准。

### 2.2 补跑中断测试（原始结果）

- 命令：`.\.venv\Scripts\python.exe -m pytest "tests/test_verification_service.py::test_interrupted_verification_keeps_edit_and_stays_unverified" -q`
- 结果：`1 passed in 1.55s`，退出码 0；无堆栈、无跳过
- 完整日志：`%TEMP%\pp_final\interrupt.txt`

### 2.3 全量补跑

- 命令：`.\.venv\Scripts\python.exe -m pytest -q`
- 结果：**392 passed, 2 skipped in 107.33s**，退出码 0；0 failed、0 error
- 收集：394（`--collect-only -q` → “394 tests collected”）
- 完整日志：`%TEMP%\pp_final\full.txt`
- 与上轮对照：391 → 392 passed（+1 中断用例），skipped 2 不变，failed 0 不变
- 未删除测试、未修改断言、未跳过任何用例；pytest 全部走临时库夹具

### 2.4 关键测试与结果（本验收复核）

| 测试 | 结果 |
| --- | --- |
| `test_doi_match_persists_live_result` | passed |
| `test_doi_conflict_is_not_offset_by_strong_authors` | passed |
| `test_different_doi_is_needs_review` | passed |
| `test_different_doi_with_similar_title_is_needs_review` | passed |
| `test_same_doi_but_year_conflict_is_needs_review` | passed |
| `test_doi_equal_with_missing_authors_is_needs_review` | passed |
| `test_doi_equal_with_disjoint_authors_is_inconsistent` | passed |
| `test_missing_year_cannot_be_matched` / `test_missing_authors_cannot_be_matched` | passed |
| `test_cross_source_conflict_is_needs_review` | passed |
| `test_weak_author_overlap_is_registered_risk_pending_adr019`（characterization test，固定“姓氏重合仍算交集”的现状） | passed |
| `test_save_and_reverify_*`（5 条） | passed |
| `test_late_verification_result_is_discarded` | passed |
| `test_interrupted_verification_keeps_edit_and_stays_unverified` | passed（补跑） |

---

## 3. DOI 修复证据（判定函数 / Service / DB / UI 一致性）

探针输出（`%TEMP%\pp_final\probe.txt`，临时库 `pp_accept_eplvy50b`）：

| 场景 | Service 结果 | `references` | `verification_records`（source/type/status/单源结果/候选数） | 冲突/来源 |
| --- | --- | --- | --- | --- |
| DOI 不同 + 标题精确 + 作者强 | `needs_review`（仅候选记录） | `needs_review` | Crossref/live_api/success/needs_review/1 | `conflicts=[DOI: 10.1000/xyz123 ↔ 10.1000/other999]` |
| DOI 同 + 年份冲突 | `needs_review` | `needs_review` | …/success/needs_review/1 | `conflicts=[年份: 2020 ↔ 2018]` |
| DOI 同 + 作者缺失 | `needs_review` | `needs_review` | …/success/needs_review/1 | `conflicts=[]`（按 12.1-4 仅降级，不伪造冲突） |
| DOI 同 + 作者明确不同 | `inconsistent`（与外部记录冲突） | `inconsistent` | …/success/inconsistent/1 | `conflicts=[作者: Zhang San ↔ Li Si]` |
| DOI 不同 + 标题高度相似 | `needs_review` | `needs_review` | …/success/needs_review/1 | `conflicts=[DOI …]` |
| Crossref 匹配 + OpenAlex 未找到 | `needs_review` | `needs_review`（`source_name=Crossref`） | Crossref/success/matched + OpenAlex/success/not_found | `diff_json.source_conflict=[{Crossref:matched},{OpenAlex:not_found}]` |
| 信息不足（短标题、无 DOI） | `insufficient_information` | `unverified`、`query_time=NULL` | 无记录 | 未发起查询，未伪造 `not_found` |

结论：
- 判定函数（`decide`）与 Service 返回值、`references`、`verification_records`、`diff_json` **一致**；跨源冲突信息**已持久化**。
- DOI 冲突**没有**被标题精确或作者强匹配抵消；作者缺失未被当作 disjoint；`unknown/信息不足` 未产生 `matched` 或 `inconsistent`。
- UI：AppTest 产品流覆盖 `matched` 路径（页面“已自动执行 Crossref 核验：匹配成功”与库内 `matched` 一致），**未覆盖** `needs_review/inconsistent` 的页面文案渲染，属覆盖缺口（见 §5.3）。
- 返回值与 DB 无不一致；唯一小差异：`insufficient_information` 的返回字典没有 `applied` 键（其余路径都有），属返回结构不齐，不影响数据库状态（§5.4 观察项）。

### 3.1 DOI 覆盖缺口（只列，不扩生产规则）

1. DOI 冲突 **且** 作者 disjoint 同时出现时的优先级（期望 `needs_review`）无显式测试。
2. DOI 相同 + 标题副标题差异（12.1-11）无独立测试（代码路径存在）。
3. `unknown`（单字姓名 `Li` vs `Li Wei`）在当前实现下不是独立状态，无法测试到期望的 `needs_review` —— 依赖 ADR-019。
4. 页面层对 `needs_review`/`inconsistent` 的文案与颜色无 AppTest 断言。

---

## 4. 自动重跑证据

### 4.1 事务边界（代码位置）

| 环节 | 位置 | 是否在事务内 |
| --- | --- | --- |
| 字段校验、保存、`raw_text` 不动、旧核验失效、`unverified`、章节一致性重算 | `services/reference_edit_service.py:100-214`（`db.write_transaction`） | **是**（同一事务） |
| 事务提交后调用核验 | `services/reference_edit_service.py:217-274`（`save_and_reverify`） | **否**（提交后） |
| 外部 HTTP | `services/verification_service.py:verify_reference`（`db.assert_no_external_io` 之后） | **否** |
| 核验结果写库与迟到保护 | `_persist_result`（`expected_updated_at` 比对）+ `repositories/reference_repo.py:155-192`（条件 UPDATE） | **是**（独立写事务） |

### 4.2 失败与并发处理（测试证据）

| 场景 | 证据 | 结果 |
| --- | --- | --- |
| 字段校验失败（年份 9999） | `test_save_and_reverify_skips_verification_when_save_fails` | 抛错、`client.calls == []`、库内 `year` 仍 2020 |
| 乐观锁失效 | `test_save_and_reverify_skips_verification_on_stale_lock` | 抛 `ReferenceStateStaleError`、不请求、标题未变 |
| 网络失败/超时 | `test_save_and_reverify_keeps_edit_when_network_fails` | 编辑保留、`unverified`、`query_time IS NULL`、仅 `error` 记录 |
| 信息不足 | `test_save_and_reverify_insufficient_information_stays_unverified` | 不请求、无记录、`unverified` |
| 同一次保存只触发一次 | `test_save_and_reverify_runs_single_source_after_commit` | `len(client.calls) == 1` |
| 中断 | `test_interrupted_verification_keeps_edit_and_stays_unverified`（补跑） | 编辑已保存、`unverified`、无记录、异常不被吞 |
| 迟到响应（R1 在编辑后返回） | `test_late_verification_result_is_discarded` + 探针 | `applied=False`、`status=None`、库内 `unverified`、`query_time=NULL` |
| R1/R2 完整时序 | 探针（临时库） | R1 记录写入但 `is_current=False`、`latest_success=None`；R2 返回后写入 `matched`；两条记录均保留 |

### 4.3 迟到保护的技术判断

- `verify_reference` 在**读取文献时**捕获 `updated_at`，写回时以 `WHERE updated_at = ?` 条件更新；不一致则跳过结论写入并返回 `applied=False`。
- 竞争窗口：读取与写回之间若发生编辑，条件更新必然失配（`updated_at` 由编辑刷新）→ 丢弃；若发生另一条核验先写回，其更新会刷新 `updated_at` → 本条同样失配 → 丢弃。因此不存在“检查与写入之间”的静默覆盖。
- 需注意的行为（非缺陷）：核验写回本身也会刷新 `updated_at`，任何在此之前的界面快照再保存会得到 `ReferenceStateStaleError`，需要刷新后重试；这与乐观锁设计一致，但未在页面文案中专门说明。
- R1 的查询记录**保留**（`query_hash` 绑定旧内容），`verification_states` 将其标为 `is_current=False`，不作为当前结果展示，未污染当前版本状态。

### 4.4 自动重跑覆盖缺口（只列）

1. 事务提交阶段失败（例如 `sync_service` 抛错回滚）→ 不请求核验：无专门测试（逻辑上由调用顺序保证）。
2. `save_and_reverify` 路径下的**缓存回退**（实时失败 → 本地缓存）未测；缓存回退仅在 `verify_reference` 层测过。
3. 外部核验成功但**结果写库失败**的展示与状态未测。
4. UI 对“已保存但核验失败/迟到丢弃”的提示文案无 AppTest 断言。

---

## 5. 遗留问题

### 5.1 已知缺陷：`save_reference_fields` 漏传即清空（**已于整改轮修复，见 §10**）

- **描述**：该函数只把传入参数写入 SQL，未传入的字段按 `None` 写入（`services/reference_edit_service.py:140-190`），不是“保留原值”。
- **触发条件**：任何不传全部六个字段的调用方（程序化调用、未来批量工具、脚本）；Streamlit 页面总是全量提交，故当前 UI 不受影响。
- **当前影响**：可清空 `title/authors/venue/year/doi/confirmed_text`；`raw_text` 不受影响（Repository 未将该列放入 SET）。
- **数据风险**：元数据丢失后需人工重填；核验结论会被重置为 `unverified`（不会留下错误 `matched`），风险可控但属数据丢失类。
- **建议修复**：引入哨兵默认值区分三种语义——“未传入 → 保留原值”“显式 `None`/空串 → 按业务规则允许清空”“传入新值 → 更新”；在写入前用当前行合并；补三条回归测试（漏传、显式清空、更新）。**不通过改 Schema 或扩 A′ 解决。**
- 本轮未修，仅登记。

### 5.2 等待规范审批

- 作者匹配新规则（ADR-019 四值模型）未实施；现行“共享 ≥3 字符片段”仍可能把同姓不同人判为交集（`test_weak_author_overlap_is_registered_risk_pending_adr019` 已把该风险固定为 characterization test）。
- A′ 确认历史、fp1 指纹未实施（Addendum-03 / ADR-019 未批准）；`edited_fields.confirmed` 仍为单值，再次确认会覆盖上一枚。
- Demo 归档链路未进代码；`reset_demo` 无实现，14.1 的归档要求未落地。

### 5.3 覆盖不足

- DOI：页面层 `needs_review/inconsistent` 文案、DOI 冲突 + 作者 disjoint 优先级、副标题差异规则。
- 自动重跑：事务失败、缓存回退、核验写库失败、UI 失败提示。
- 浏览器端未做手工复测（本轮以 AppTest 与临时库探针为准）。

### 5.4 其他观察

- `insufficient_information` 返回字典缺 `applied` 键（其余路径有），建议统一返回结构（不影响库内状态）。
- `title_*` 三个字段不参与核验与指纹；`title_raw` 仅在冲突记录里出现。

### 5.5 侧车文件

- 现状：`data` 目录仅 `paperproof.db`（188416 B，mtime 2026-12-13T13:39:36Z）与 `cache/demo/runtime` 目录；**未见** `paperproof.db-wal`、`paperproof.db-shm`。
- 说明：此前曾观察到 WAL 0 B、SHM 32768 B；本轮未主动处理、未连接主库、未 checkpoint、未尝试恢复重建，仅记录无副作用的可观察状态。侧车消失原因缺少证据，**不能**据此判定正常，也未归因于任何清理动作。

---

## 6. 数据与 Git 安全

| 项 | 结果 |
| --- | --- |
| 真实库 SHA256 | `2B1BFD59DBE4583FE6A61CAF8EC8500E3C1A87F57D32F083D758F7FEE37A4EFF`（与基线一致） |
| 大小 / mtime | 188,416 B / `2026-12-13T13:39:36.6419877Z`（未变） |
| 侧车 | 未见 `-wal`/`-shm`；未处理、未重建（原因未知） |
| `reset_guard` / 孤儿 DOCX / 审计数据 | 未读取、未写入、未触碰；测试均在临时库 |
| Git HEAD | `de58486`（未变） |
| `git status --porcelain` | 73 行（与验收前一致）；未 stage/unstage、未 reset/clean/checkout、未 commit |
| 工作区内容 | 本轮验收**未修改**任何代码或测试；被验收的代码改动仍为上一轮未提交状态（`repositories/reference_repo.py`、`ui/views.py` 原已修改；`services/reference_edit_service.py`、`services/verification_service.py`、`tests/test_verification_service.py` 为未跟踪） |

---

## 7. 变更清单

- 本轮（验收）：**无代码/测试/Schema/迁移变更**；仅新增本报告 `docs/reviews/PaperProof_0.3_final_acceptance.md`；临时探针脚本位于 `%TEMP%\pp_final\`，未入仓。
- 被验收的变更（上一轮实施，未提交）：
  1. `services/verification_service.py`：DOI/年份/作者缺失的判定调整、`author_present`、迟到保护（`applied`）、`_persist_result` 条件写入；
  2. `repositories/reference_repo.py`：`update_verification` 增加 `expected_updated_at` 条件 UPDATE；
  3. `services/reference_edit_service.py`：新增 `save_and_reverify`；
  4. `ui/views.py`：保存分支改为保存后自动核验并分开展示结果；
  5. `tests/test_verification_service.py`：修改 3 条旧断言（原因：原断言与 12.1-7/12.1-4 冲突）、新增 11 条测试（10 条已验证 + 1 条中断用例本轮补跑通过）。

---

## 8. 最终结论

- **DOI 判定修复**：已验证通过（核心判定链与服务/DB/记录一致），页面文案覆盖不足。
- **编辑后自动核验**：已验证通过（核心路径与迟到保护），事务失败、缓存回退、写库失败三条异常路径尚未测试。
- **测试统计**：已核实。391 = 383 基线收集 + 10 项新增（391 passed + 2 skipped）；中断用例为之后追加，当前为 394 收集 / **392 passed / 2 skipped / 0 failed / 0 error**。
- **系统级可靠性**：不能仅凭全量通过宣布“完全可靠”。当前仍存在 1 个已知数据丢失类缺陷（漏传清空）、4 项覆盖缺口、3 项等待规范审批的能力（作者规则、A′/fp1、Demo 归档），以及侧车状态原因未知。

**建议的下一步（按优先级）**：① 修复 `save_reference_fields` 漏传清空（最小改动 + 3 条回归）；② 补 DOI 冲突+作者 disjoint、页面 needs_review 文案、缓存回退、核验写库失败四类测试；③ 批准 Addendum-03/ADR-019 后再进入作者规则与 A′/fp1；④ Demo 归档实现前继续禁止破坏性重置。

---

# 整改轮（2026-12-20）

## 9. 审计发现（先审计后修改）

### 9.1 仓库与环境事实

| 项 | 实测值 |
| --- | --- |
| HEAD | `de58486`（未变） |
| `git status --porcelain` | 73 行；暂存区 44 个文件（未变） |
| Python | `.venv\Scripts\python.exe` → Python 3.11.9（`D:\PaperProof\.venv\Scripts\python.exe`） |
| Schema | `database/schema.sql:111-140`：`confirmed_text/title/authors/venue/year/doi` 均可为空，**无 NOT NULL**；`match_status` 有 CHECK |
| 唯一 UI 入口 | `ui/views.py:1169` 调 `save_and_reverify`，**六个字段全部传值**（年份为空时传 `None`） |
| 其他调用方 | 仅测试；`tests/test_verification_service.py` 的迟到/中断用例只传部分字段 |

### 9.2 报告与代码一致性

| 报告结论 | 当前代码 | 判定 |
| --- | --- | --- |
| `save_reference_fields` 漏传即写 NULL | 确认：默认参数 `None` → `_clean(None)=None` → UPDATE 六列全覆盖 | **一致，缺陷成立** |
| 自动重跑两阶段、迟到保护 | 确认：`reference_edit_service.py:173-257`（事务内）/`:260-317`（提交后）；`_persist_result` 条件写入 | 一致（行号因本轮改动略移） |
| DOI 判定表 | 确认：`verification_service.py:252-291` | 一致 |
| 未验证项（事务失败、缓存回退、写库失败、页面文案） | 测试文件确无对应用例 | 一致 |

### 9.3 审计新发现（非报告内容）

1. `query_hash`（`verification_service.py:154-164`）**不含 venue**，只改期刊不会使缓存/历史结果失配；因查询本身不依赖 venue，属可接受设计，但必须在文档中写明，避免被误解为“编辑后旧结果一定失效”。
2. `insufficient_information` 返回字典缺 `applied` 键（其余路径都有），返回结构不齐。
3. `update_verification` 写回也刷新 `updated_at`，导致“核验写回后，界面旧快照再保存”会报 stale；这不是数据错误，但属于**不必要 stale**（详见 §12.1）。
4. 生产代码中**没有**其它调用 `save_reference_fields` 的路径；缺陷未在 UI 触发，但服务层契约错误成立。

---

## 10. 已修复：`save_reference_fields` 数据丢失（P0）

### 10.1 修改内容

| 文件 | 修改 |
| --- | --- |
| `services/reference_edit_service.py` | 新增 `_Unset` 哨兵与 `_UNSET`；`save_reference_fields` / `save_and_reverify` 六个字段默认值改为 `_UNSET`；在事务外只校验“已传入”的值，在事务内按 `provided` 组装 `target`（未传入回落原值）；`confirmed_text` 显式空串 → 写 NULL |
| `repositories/reference_repo.py` | `update_editable_fields` 的 `confirmed_text` 类型放宽为 `str | None`（列本就可空） |

### 10.2 语义（三条互斥）

| 调用方式 | 行为 | 示例 |
| --- | --- | --- |
| 不传该字段 | 保留原值，且不进入 `changes` | `save_reference_fields(..., title="新标题")` → 作者/期刊/年份/DOI 不变 |
| 显式 `None` / 空串 | 清空为 NULL（业务允许清空，Schema 可空） | `authors=None`、`venue=""`、`confirmed_text=""` |
| 传入新值 | 更新并记录 `previous` | `year=2021` |

- 不使用 `value or old_value`；不以“默认 None”表达未传。
- `raw_text` 仍不参与 UPDATE。
- 校验（年份范围、DOI 格式）在写事务前完成，失败即不进入任何写入。

### 10.3 新增测试（`tests/test_reference_edit.py`）

| 测试 | 断言要点 |
| --- | --- |
| `test_unprovided_fields_keep_previous_values` | 只传 `title`：`changed_fields == ["title"]`，其余五字段 + `raw_text` 保持原值 |
| `test_only_one_field_update_does_not_touch_others` | 已确认后只改 `venue`：其余字段与 `raw_text` 不变，确认状态转为 `stale` |
| `test_explicit_empty_values_clear_fields` | `confirmed_text=""`、`authors=None`、`venue=""`、`year=None`、`doi=""` → 全部 NULL；`title` 保留；`display_text` 回退 `raw_text` |
| `test_invalid_doi_rejects_without_partial_update` | 非法 DOI + 同时传 `title` → 抛错且整行（含 `updated_at`）与操作前完全相等 |

### 10.4 回归证据

命令：`.\.venv\Scripts\python.exe -m pytest tests/test_reference_edit.py tests/test_verification_service.py tests/test_product_flow.py -q`
结果：**63 passed in 41.11s**，退出码 0（含 AppTest 全量提交路径，UI 行为未回退）。

---

## 11. 已补测：自动重跑失败场景（P0）

新增 3 条（`tests/test_verification_service.py`）：

| 测试 | 场景 | 断言 |
| --- | --- | --- |
| `test_transaction_failure_skips_verification_and_preserves_previous_state` | 事务内 `sync_service` 抛错 | 不调用核验（`client.calls == []`）；回滚后整行（含 `match_status=matched`、`query_time`、`updated_at`）与操作前完全相等 |
| `test_verification_persist_failure_keeps_unverified_and_reports` | HTTP 成功但 `insert_record` 抛 `sqlite3.OperationalError` | 不出现假成功；`verification=None`、`verification_error` 含原因；编辑已提交；`unverified`、`query_time IS NULL`、无记录 |
| `test_save_and_reverify_uses_cache_only_after_live_failure` | 实时失败 → 缓存回退 | `cached=True`、`source_type=local_cache`、`query_time` 等于首次实时时间、`fallback_reason` 保留；库内记录顺序 `live_api(success) → live_api(error) → local_cache(success)` |

- 任务书中的“B 缓存命中 → 不重复请求”在当前设计下**不成立**：PDR 5.5 要求实时优先，缓存只在实时失败时使用（`test_live_api_is_preferred_over_cache` 已固定相反行为）。此为规范选择，不是缺陷；如实记录。
- 迟到（F）沿用已有 `test_late_verification_result_is_discarded` 与整链路探针。

---

## 12. P1 分析与提案（未改代码）

### 12.1 `updated_at` 与乐观锁版本模型

场景矩阵（当前实现）：

| 场景 | `updated_at` 变化 | 对编辑快照的影响 |
| --- | --- | --- |
| 用户改字段 | 变为 now | 其他旧快照全部 stale（正确） |
| 人工确认 | 变为 now | 其他旧快照 stale（正确） |
| 核验开始 | 不变 | 无 |
| 核验成功/失败 | 变为 now | **内容未变也 stale**（不必要 stale） |
| R1/R2 并发 | 后者条件更新失配 | 丢弃（正确） |
| 缓存回退 | 变为 now，`query_time` 为原始时间 | 内容未变也 stale |
| 数据库重试 | 事务重试不改语义 | 无 |

- 方案 A（现状，单一 `updated_at`）：无需迁移，语义统一；缺点是系统状态写回会制造 stale。
- 方案 B（内容版本 + 核验版本分离）：需新列/新表与迁移、重定义并发条件、旧结果覆盖防护更复杂；收益仅是减少 stale 提示。
- **建议**：保留 A；把 stale 明确定义为产品行为，并把提示改为“数据已发生变化，请刷新页面并核对编辑内容后再保存”，不引导无条件重提旧快照。B 需 ADR + Schema 变更，不实施。
- 若改提示：仅 `ui/views.py` 的异常文案与页面 stale 提示（本轮未改，待批准）。

### 12.2 DOI 判定边界（决策表）

| 组合 | 当前行为 | 依据 |
| --- | --- | --- |
| DOI 同 + 年一致 + 作者充分 | `matched` | 12.1-6/12.1 正向证据 |
| DOI 同 + 年冲突 | `needs_review`（保留年份冲突） | 12.1 保守 |
| DOI 同 + 作者缺失 | `needs_review`，不伪造冲突 | 12.1-4 |
| DOI 同 + 作者明确 disjoint | `inconsistent` | 12.1-3 |
| DOI 不同（任意标题/作者） | `needs_review` | 12.1-7 |
| DOI 缺失 + 标题精确 + 作者 disjoint | `inconsistent` | 12.1-3 |
| DOI 缺失 + 标题不同 + 作者 disjoint | 无候选命中 → `needs_review` 0.3 | 12.1-10（无正向证据） |
| 跨源冲突（matched vs not_found） | `needs_review` + `source_conflict` | 12.1-9 / 12.3 |
| 信息不足 | 不发请求、`query_time=NULL`、无记录 | 5.5 前置条件 |

**待确认组合**（不按代码顺序推断，先出建议）：
1. DOI 同 + 年冲突 + 作者 disjoint：当前 `needs_review`（年份分支优先）。建议保持 `needs_review`（两个不同冲突叠加，人工判断更合适）。
2. DOI 不同 + 作者 disjoint：当前 `needs_review`。建议保持（DOI 冲突已足以阻止成功，作者冲突不代表同一作品被否定）。
3. DOI 缺失 + 标题不同 + 作者 disjoint：当前 `needs_review 0.3`。建议保持（标题不同意味着无法确认是同一作品）。
4. 多候选其一 matched、其一 inconsistent：当前 `needs_review`。建议保持。
5. DOI 同 + 标题仅副标题不同：见 §12.3。

### 12.3 副标题与匹配边界

- 现状：`normalize_title` 去掉全部非文字字符并小写，**副标题与主标题一起参与精确匹配**；`title_related`（前缀关系）仅用于 DOI 相同的分支，用于把“主标题相同、副标题有差异”降为 `needs_review`。
- 风险：规范化去掉了冒号/破折号，`A Study: Part 1` 与 `A Study Part 1` 被视为同一标题（可接受）；`A Study: Part 1` 与 `A Study: Part 2` 不精确、非前缀 → DOI 相同时 `needs_review`，DOI 缺失时按相似度 ≥0.9 + 年同 → `needs_review`，无年份则落空 → `needs_review 0.3`（均非 matched）。
- 缺口：无“副标题差异”独立测试；`title_sub` 字段存在但未参与。
- 建议（待批准）：显式测试 4 组（副标题相同/不同/主标题相同副标题缺失/副标题顺序变化）；规则层面保持“不得仅凭主标题判同”，不引入模糊相似度；是否把 `title_main/title_sub` 纳入判定需单独 ADR（涉及数据使用变化）。

### 12.4 页面 AppTest 方案（未实施，待授权）

| 场景 | 断言 |
| --- | --- |
| `needs_review` | 显示“仅候选记录”；文案不含“不存在/已证明错误”；展示 DOI 或来源冲突依据；行内含“需人工确认” |
| `stale` | 提示“数据已变化，请刷新后核对”；不出现“直接重试保存”引导；刷新后表单显示最新值 |
| 网络失败 | 显示“查询失败/网络异常”，不显示“未找到记录”；编辑内容仍在 |
| 写库失败 | 显示“结果未保存/可重试”，不显示成功 |
| 来源无结果 | 只显示“未找到记录”，与失败分开 |

---

## 13. 三项待审批决策材料

### 13.1 作者四值模型（ADR-019）

| 项 | 提案 |
| --- | --- |
| 四值 | `same_strong`（姓+名/首字母一致）、`same_weak`（仅姓相同或片段命中）、`unknown`（信息不足/单 token/不可比）、`different`（姓与名均不同且可解析） |
| 判定 | 逐对比较后聚合；`matched` 需 ≥1 `same_strong` 且无 `different`；`inconsistent` 仅当全部可解析且全部 `different` 且候选作者数 ≥ 本地；其余 `needs_review` |
| 缺失信息 | 任一侧为空 → `unknown`，不产生 matched/冲突 |
| 与 DOI 优先级 | DOI 冲突 → `needs_review`，作者强证据不得抵消 |
| 迁移影响 | 无 Schema 变更；仅判定函数与测试 |
| 测试 | 20 条对抗样本（含 Q7 八类） |

### 13.2 A′ / fp1

| 项 | 提案 |
| --- | --- |
| 含义 | 在 `edited_fields.confirmations` 追加确认事件（快照+指纹），`format_version` 独立于 DB 版本 |
| 影响 | 仅 `save_reference_fields` 保留字段、`confirm_reference` 追加、页面历史展示；不改业务判定 |
| 已有数据 | v0 单值 `confirmed` 原样保留，可读不可重算；旧确认不失效 |
| 测试 | 追加顺序/并发/损坏拒绝/指纹 v0 兼容/上限 |

### 13.3 Demo 归档

| 项 | 提案 |
| --- | --- |
| 对象 | `is_demo=1` 项目的 `references`（含 `edited_fields`）、`verification_records`、文档与反馈 |
| 生命周期 | 归档 → 重置 → 可恢复为新的 Demo 项目（`is_demo=1`） |
| 参与列表/统计 | 归档后不计入普通列表与统计 |
| 正式数据 | 恢复目标只允许 `is_demo=1`，禁止写入真实项目 |
| 阻断 | 归档失败不得继续重置；当前代码**无归档实现**，14.1 未落地 |

---

## 14. O10 边界

- 冻结基线 `de58486`：Addendum-01 §6.H 记录 O10 已执行（并发写压测），**并发追加未执行**（依赖阶段二接口）。
- 当前工作树：**未重新执行 O10**；本轮的 399 passed 不构成 O10 结果。
- 依赖 Phase 2 接口的 O10 场景（并发追加）：「依赖 Phase 2 接口，未执行」。
- 结论：Phase 2 功能通过 ≠ O10 通过；本轮**不得**宣布完整发布验收。

---

## 15. 本轮变更清单与数据/Git 状态

| 项 | 结果 |
| --- | --- |
| 代码 | `services/reference_edit_service.py`、`repositories/reference_repo.py`（均原为未跟踪/未暂存修改，未 stage） |
| 测试 | `tests/test_reference_edit.py`（+4）、`tests/test_verification_service.py`（+3） |
| 文档 | 本文件（更新） |
| Schema/迁移 | **无** |
| 真实库 | SHA256 `2B1BFD59…37A4EFF`、188416 B、mtime `2026-12-13T13:39:36Z` 均未变；`data` 仅主库，无 `-wal`/`-shm`（未发现，原因未确定）；未连接主库 |
| Git | HEAD `de58486`；status 73 行；暂存区 44 未变；未 add/commit/reset/clean/checkout |
| `reset_guard` / 孤儿 DOCX | 未触碰 |

## 16. 最终状态

**CONDITIONAL PASS**

依据：两项授权整改（`save_reference_fields` 存在性语义、自动重跑失败补测）已完成并回归；全量 **399 passed / 2 skipped / 0 failed**（401 collected，退出码 0，206.44s），较上轮 394 collected 增加 7 条（4 条字段语义 + 3 条自动重跑失败），无删除/跳过/放宽。仍不满足 PASS 的原因：页面级 `needs_review/stale/写库失败` 文案未测（§12.4 待授权）；`updated_at` 版本模型、DOI 未明确组合、副标题规则仅有提案；作者四值、A′/fp1、Demo 归档等待批准；O10 未在当前工作树执行。
