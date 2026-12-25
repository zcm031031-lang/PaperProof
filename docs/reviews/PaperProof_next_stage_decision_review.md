# PaperProof 下一阶段决策评审：人工确认的追加式审计（P1-5）

- 评审日期：2026-12-20
- 评审范围：仅审查与提案，**未改任何业务代码、Schema、迁移、测试断言；未写任何数据库（含临时库）；未改 Git 工作区**
- 方法：静态阅读 + 只读探针（纯内存函数调用，无数据库、无网络）
- 评审依据：冻结 `PaperProof_2.3_PDR.md`（下称 PDR）、已批准 ADR-008~015、草案 Addendum-02 / ADR-016 / ADR-017 / ADR-018、历史评审文档、`docs/reviews/PaperProof_0.3_reliability_review.md`（下称 0.3 报告）

> 标注约定（全文每条结论都带以下标签之一）：
> **[已有规范明确要求]** 冻结 PDR 或已批准 ADR 中有原文要求；
> **[实现与规范不一致]** 代码行为与已有明确要求不符；
> **[规范存在歧义]** 有条款但无法唯一解释，需解释而非改规范；
> **[需用户批准的新决策]** 现有规范未覆盖，必须由用户裁决。
>
> 草案文件（`.DRAFT.md`）一律视为**未生效**，本文只把它们当作“可参考的既有思路”，不当作规范依据。

---

## 0. 文件核实结果（按实际目录，不按文件名猜内容）

| 任务要求文件 | 实际路径 | 实际内容摘要 | 状态 |
| --- | --- | --- | --- |
| `PaperProof_2.3_PDR.md` | `D:\PaperProof\PaperProof_2.3_PDR.md`（93054 字节） | 冻结 PDR 2.3；第 11 章 D7、12.1–12.6、8.5/8.7/8.9/8.13/8.15 为本次主要依据 | 生效（冻结） |
| `docs/revisions/PaperProof_2.3_PDR_Addendum_02.DRAFT.md` | 存在（18833 字节） | 未引用问题识别与“学生说明”增量（R39–R43、R44/R47），含“内容指纹 + 追加式历史事件”的思路；**不含**参考文献内容确认审计 | 草案，待批准 |
| `docs/decisions/ADR-016-uncited-finding-representation.DRAFT.md` | 存在（17859 字节） | 未引用 Finding 表示法，不涉确认审计 | 草案，待批准 |
| `docs/decisions/ADR-017-pytest-real-db-guard.DRAFT.md` | 存在（16713 字节） | 测试进程识别与真实库保护七行矩阵 | 草案，待批准 |
| `docs/review/design-review-2026-12-18.md` | 存在（10972 字节） | 实际是 **ADR-017 测试进程保护**的设计评审，不涉及人工确认或核验审计 | 评审记录（非规范） |
| `docs/reviews/PaperProof_0.3_reliability_review.md` | 存在（17898 字节） | 0.3 可靠性验收；P1-5 即本次对象 | 评审记录（非规范） |

**实际检索到的额外相关文件（任务未列，但在同一决策域）**：
`docs/revisions/PaperProof_2.3_PDR_Addendum_02-R3.DRAFT.md`、`docs/decisions/ADR-016-R3-SUPPLEMENT.DRAFT.md`、`docs/decisions/ADR-017-persistent-identity-baseline.DRAFT.md`、`docs/decisions/ADR-017-R3-SUPPLEMENT.DRAFT.md`、`docs/decisions/ADR-018-o10-release-gate-hard-criteria.DRAFT.md`、`docs/revisions/PaperProof_2.3_PDR_Addendum_01.md`（已生效）、`docs/decisions/ADR-008-010-runtime-database.md`（已批准，D8/D9/D10）。

**D8/D9/D10 的实际出处**：不在冻结 PDR 正文，而在 `docs/revisions/PaperProof_2.3_PDR_Addendum_01.md`（第 4 行明确“关联决策：D8 Python 运行时基线、D9 数据库路径与目录、D10 事务与锁策略”）与已批准 `ADR-008-010-runtime-database.md`。Addendum-01 中与本次相关的是 D10（事务与锁）：写事务 `BEGIN IMMEDIATE`、单写者串行。G1/G6 在 PDR 12.6 报告门禁表内（G1 解析完成、G6 当前批次无未解决失败）。

**Git 工作区实际状态（评审开始前，评审后不变）**：HEAD=`de58486`；`git status --porcelain` 71 行 = 仅未暂存 1、已暂存且工作区再改 7、新增已暂存 12、已暂存修改 8、已暂存+工作区改动 17、未跟踪 26。本轮**未** stage/unstage/reset/clean/checkout，未删除或移动任何文件；本报告作为新增未跟踪文件写入。

---

## 1. 当前有效规范与待批准草案的区别

| 类别 | 文件 | 对本次决策的效力 |
| --- | --- | --- |
| 冻结规范 | PDR 2.3（D1–D7 冻结） | D7 定义了“机器结果 / 当前人工投影 / 追加式历史”三层，`reference_confirmations` 字段、CHECK、触发器、确认事务伪代码、理由 ≥10 字符、demo 身份规则——全部为**已有规范明确要求** |
| 冻结规范 | PDR 8.5 / 8.9 / 8.13 / 8.15 | 三张表的字段、CHECK、索引、追加式保护、时间戳不可变——**已有规范明确要求** |
| 冻结规范 | PDR 5.2 / 5.4 / 5.5 / 12.1–12.6 | 内容确认的数据要求、核验三层语义、缓存策略、判定原则、双源与批次、报告门禁 |
| 已批准 ADR | ADR-008~015（含 D8/D9/D10、迁移 2.2→2.3、阶段二语义冻结） | 数据访问与事务约束；本次未触碰 |
| **草案（未生效）** | Addendum-02（+R3）、ADR-016（+R3）、ADR-017（pytest guard、persistent identity、+R3）、ADR-018 | 只能作为“已有思路参考”，**不得**当作已生效规范，也不得由开发自行批准 |
| 评审记录（非规范） | `design-review-2026-12-18.md`、`design-review-2026-12-18-R3.md`、0.3 报告 | 事实与结论可引用，但不构成要求 |

**关键结论**：PDR 5.2 只规定“保留 raw_text / confirmed_text / 能区分自动与人工 / 可确认条目后启动核验”，**没有定义“内容确认事件”的审计载体**；D7 的 `reference_confirmations` 明确定义为“人工对机器核验结论（`matched/inconsistent/needs_review`）的确认”。因此 P1-5 的性质是 **规范空白**（[需用户批准的新决策]），不是“违反了 D7”。

---

## 2. 当前代码的实际实现（UI → ViewModel → Service → Repository → SQLite）

### 2.1 调用链与文件/函数/行号

| 层 | 位置 | 实际行为 |
| --- | --- | --- |
| UI | `ui/views.py:1084 render_reference_edit_page` | 列表 + 选择框 + 表单；两个提交按钮在 `1159-1160`（“保存修改”“确认当前书目信息”） |
| UI（保存） | `ui/views.py:1162-1192` | 前端仅做 `int(year)` 解析；调用 `save_reference_fields(..., actor_role=role, expected_updated_at=selected["updated_at"])`；失败 `st.error`，成功 `_flash` + `st.rerun()` |
| UI（确认） | `ui/views.py:1194-1212` | 调用 `confirm_reference(..., actor_role=role, expected_updated_at=...)`；**不传理由、不传身份模式/用户标识** |
| Service（指纹） | `services/reference_edit_service.py:51-63 fingerprint` | `sha256` over `json.dumps({confirmed_text,title,authors,venue,year,doi}, ensure_ascii=False, sort_keys=True)`，前缀 `"sha256:"` |
| Service（状态推导） | 同文件 `66-81 confirmation_state` | 读 `edited_fields.confirmed.fingerprint` 与“当前行指纹”比较 → `confirmed` / `stale` |
| Service（保存） | 同文件 `100-214 save_reference_fields` | 校验文档存在、条目属于该文档、未软删、`expected_updated_at` 一致；年份 1000–2100；DOI 需可识别；无变化报错；写 `confirmed_text + title/authors/venue/year/doi + edited_fields`，并把 `match_status` 置 `unverified`、清空 `confidence/diff_json/source_*/query_time`；重算 `reference_list_sync` |
| Service（确认） | 同文件 `217-273 confirm_reference` | 校验同上；`text = confirmed_text or raw_text`；**覆盖** `payload["confirmed"] = {at, role, fingerprint}`；再写一次 `edited_fields` 与 `updated_at`；重算 `reference_list_sync`；**不触碰** `match_status`、`human_review_status` |
| Repository | `repositories/reference_repo.py:117-152 update_editable_fields` | 单条 `UPDATE "references" SET confirmed_text,title,authors,venue,year,doi,edited_fields,updated_at WHERE id=? AND deleted_at IS NULL [AND updated_at=?]`；`raw_text` 不在 SET 中 |
| 持久化 | `database/schema.sql:111-140 "references"` | `edited_fields TEXT`（无结构约束）；`human_review_status TEXT NOT NULL DEFAULT 'none'`；`match_status` 五值 CHECK |
| 事务 | `database/db.py:418+ write_transaction` | `BEGIN IMMEDIATE`，失败回滚；单写者串行 |
| 确认历史表 | `database/schema.sql:401-434 reference_confirmations` | 追加式：`trg_rc_no_update`、`trg_rc_no_delete`；`confirmed_status NOT NULL CHECK IN ('matched','inconsistent','needs_review')`；`reason NOT NULL`；`confirmed_by_role ∈ {student,teacher}`；`actor_mode ∈ {demo,authenticated}`；两个 FK `ON DELETE RESTRICT` |
| 生产代码对该表的使用 | 全仓 grep `reference_confirmations` | 仅 `scripts/init_db.py`（建表/重置清单）、`tests/*`、`services/reference_edit_service.py:8` 的**注释**；**无任何 INSERT/UPDATE** |

### 2.2 行为事实（逐项，均可在上述行号复核）

1. **确认入口唯一**：只有 `ui/views.py:1196` 一处调用 `confirm_reference`；没有其他确认写入口（无 CLI、无脚本）。
2. **确认前校验**：文档存在、`reference.document_id == document_id`、未软删、`updated_at` 乐观锁、确认文本非空。**没有**理由校验、身份模式校验、角色白名单校验（`actor_role` 直接落库到 `edited_fields.role`，但该字段无 CHECK）。
3. **指纹生成**：见 2.1；参与字段为 `confirmed_text/title/authors/venue/year/doi` 六个；`title_raw/title_main/title_sub` **不参与**。
4. **确认记录保存位置**：`"references".edited_fields` JSON 的 `confirmed` 子对象（**单值，不是数组**），形式为 `{"at","role","fingerprint"}`。
5. **再次确认**：`payload = dict(previous)` 后直接 `payload["confirmed"] = {...}`（`244-250`）→ **上一枚确认被覆盖**，`fields/at/role/change_count` 保留但确认事件丢失。
6. **改字段如何判失效**：`save_reference_fields` 在 `175-177` **保留** `previous["confirmed"]`；内容变化 → `fingerprint(row)` 与旧指纹不等 → `confirmation_state` 返回 `stale=True`。该判定不写库，属派生状态。
7. **文档版本变化**：`list_references(document_id)` 只查该 `document_id`（`reference_repo.fetch_active`），新版本产生新 `references` 行、新 `edited_fields` → 旧确认不继承。**这是数据模型层面的天然隔离，不是显式规则检查**。
8. **失败与并发**：任何校验失败都在 `_write` 内抛错 → `write_transaction` 回滚，**无部分写入**；`expected_updated_at` 不匹配抛 `ReferenceStateStaleError`，`rowcount != 1` 同样抛该错。
9. **与 D7 三层的实际关系**：`match_status` 由 `verification_service` 写（机器层，未被确认逻辑触碰）；`human_review_status` **始终为 `none`**（确认逻辑不写它）；`reference_confirmations` **始终为空**。即 D7 三层在代码里只实现了机器层，人工层与历史层尚未接入。

### 2.3 文档与代码不一致清单（分列，不认定代码即规范）

| # | 规范原文 | 代码实际 | 性质 |
| --- | --- | --- | --- |
| 1 | PDR 11.2：`confirm_reference(reference_id, confirmed_status, reason, actor)`，reason ≥10 字符，写 `reference_confirmations` 并更新 `human_review_status` | 代码的 `confirm_reference(document_id, reference_id, *, actor_role, expected_updated_at)` 无 `confirmed_status`、无 `reason`、不写历史表、不改投影 | [规范存在歧义]（同名函数、不同语义；PDR 未定义“内容确认”） |
| 2 | PDR 5.4：“核验状态（统一使用，中文显示固定）”：已匹配 / 信息不一致 / 未找到匹配 / 待人工确认 | `services/verification_service.py:34-45` 与 `ui/view_models.py` 使用：匹配成功 / 与外部记录冲突 / 未找到记录 / 仅候选记录 / 待核验 / 查询失败 / 信息不足 | [实现与规范不一致]（文案层；语义映射见下表） |
| 3 | PDR 5.2（2.3 新增）：“元数据编辑…**须重跑**相应元数据核验” | 编辑只把结论重置为 `unverified`，需用户手动点“执行核验” | [实现与规范不一致]（口径见 §9.1） |
| 4 | PDR 5.2 数据要求：`raw_text/confirmed_text/origin/edited_fields` | 已满足；`raw_text` 在 Repository 层被排除在 UPDATE 之外 | [已有规范明确要求] 且代码符合 |
| 5 | PDR 12.3：DOI 强键去重、同 DOI 取字段更完整者、差异记 `diff_json`、不重复计候选 | 只做逐源结论聚合，**未合并候选**；`diff_json` 只记当前来源候选与本地字段差异 | [实现与规范不一致]（§9.2） |
| 6 | PDR 12.4：批次完成判定（7 种情况） | 无批量核验入口，`verification_batches` 未使用 | [规范存在歧义]（条款存在但未给优先级/阶段；本轮不做） |
| 7 | PDR 8.13：`confirmed_status` 三值 | 代码从未写该表，未出现语义冲突；若复用则必然要造一个 `confirmed_status` | [需用户批准的新决策]（§4.3、§8） |

状态文案到 PDR 固定文案的映射（供后续统一时使用，本轮不改）：
`matched`→已匹配；`inconsistent`→信息不一致；`not_found`→未找到匹配；`needs_review`→待人工确认；`unverified`→待核验（PDR 未列，属 8.5 聚合层取值）；`query_failed`/`insufficient_information` 属界面附加态，不对应 PDR 四态。

---

## 3. 人工确认事件的最小语义

前提：**内容确认**指“用户确认当前书目字段（标题/作者/年份/期刊/DOI/确认文本）可作为后续核验与展示的依据”，与 D7 的“确认机器结论”是两件事。以下字段按“是否必需”给出。

| 字段 | 用途 | 是否必需 | 说明 |
| --- | --- | --- | --- |
| `event_id` | 事件唯一标识，供后续报告/说明引用 | 必需 | 追加式表的自增主键即可；若用 JSON 数组，需显式 UUID |
| `project_id` | 项目隔离、跨项目查询、Demo 重置边界 | 必需 | 可由 `document_id` 推导，但显式存储便于查询与约束（D7 的 `reference_confirmations` 未存 `project_id`，经 `documents` 关联） |
| `document_id` | 版本边界；新版本不得继承 | 必需 | 现有表已有 |
| `reference_id` | 文献身份 | 必需 | 现有表已有 |
| `actor_role` | 学生/教师区分 | 必需 | 现有 `confirmed_by_role` 有 CHECK |
| `actor_mode` | `demo` / `authenticated` | 必需 | D7 11.5 已有要求；**当前代码完全没有** |
| `confirmed_by_label` | 展示标识 | 必需 | D7 要求 demo 模式必须含“演示”；当前缺失 |
| `confirmed_at` | 事件时间（UTC，毫秒） | 必需 | 不可用 `updated_at` 代替（后者会被后续写入刷新） |
| `confirmed_fields` | 本次确认覆盖的字段集合（如 `["title","authors","year","venue","doi","confirmed_text"]`） | 必需 | 区分“只确认标题”与“确认全部” |
| `content_snapshot` | 确认时六个字段的取值快照 | **推荐必需** | 没有快照就只能靠“当前行 + 指纹”推断；行被后续编辑后无法还原确认时的内容 |
| `fingerprint` | 内容一致性校验 | 必需 | 见 §6 |
| `fingerprint_version` | 指纹规则版本 | 必需 | 否则规则升级后无法解释旧事件 |
| `previous_confirmation_id` | 同一文献上一次内容确认事件 | 推荐必需 | 形成可追溯链；缺省 `NULL` 表示首次确认 |
| `reason` | 确认依据 | **需决策** | D7 对“机器结论确认”要求 ≥10 字符；内容确认是否也要理由，见 §11-Q2 |

语义边界（必须写进界面与后续报告）：

1. 人工确认元数据 **≠** 元数据真实；确认只表示“当前提交内容以此为准”。
2. 外部核验成功 **≠** 引用内容支持论点；`match_status=matched` 只说明外部记录存在且字段相符。
3. 教师复核 **≠** 学生确认；二者角色不同、事件类型不同，不得互相覆盖或替代。
4. 确认历史 **不得** 被后续编辑覆盖；编辑产生新状态（`stale`），但旧事件必须仍可查。
5. 新文档版本 **不得** 继承旧确认；跨版本只能“查看旧确认”，不能“视为已确认”。

**当前模型能否表达**：只能表达“最后一次确认”，无法表达 1–5 中的历史可追溯与角色区分（教师确认会覆盖学生确认）。要可靠表达，必须先落地 §5 的模型与 §6 的指纹规范，并解决 `actor_mode/label` 缺失（[需用户批准的新决策] + [实现与规范不一致]（针对 D7 身份规则））。

---

## 4. 三种审计模型的比较

### 4.1 方案 A：`edited_fields.confirmations` JSON 数组

| 维度 | 结论 |
| --- | --- |
| 追加式历史 | **仅应用层追加**。任何写 `edited_fields` 的代码只要不合并旧值，就会整列覆盖（现有 `save_reference_fields` 只显式保留 `confirmed`；改成数组后必须每处都保留，否则丢历史） |
| 并发安全 | `BEGIN IMMEDIATE` 保证单写者串行；`expected_updated_at` 能挡住“界面陈旧提交”。但**读-改-写只要有一次在读事务外完成**，就仍可能丢事件；数据库层不会阻止 |
| 数据库层不可变性 | **没有**。`UPDATE "references"` 不受任何禁改触发器约束；`edited_fields` 无 CHECK。**应用层只追加 ≠ 数据库层不可变** |
| 历史可追溯 | 依赖 JSON 解析；可用 SQLite `json_each` 查询，但索引差、时间范围查询需全表扫描 |
| 数据一致性 | 指纹与快照都在同一 JSON 内，逻辑上自洽；但缺少 FK 约束，文献被级联删除时历史随行消失（`references` 对 `documents` 是 `ON DELETE CASCADE`） |
| 冻结规范兼容 | 不触碰 D7 表与语义，**无冲突**；也不需要改 Schema |
| 查询能力 | 一般：无法建索引；跨文献“最近确认时间”需应用层或 JSON 函数 |
| 后续扩展 | Finding/教师复核需要结构化事件时，仍需迁移到表；JSON 数组会变成包袱 |
| 实现复杂度 | 最低（只改 service 与 ViewModel） |
| Schema 影响 | 无 |

### 4.2 方案 B：复用 `reviews` 事件流

| 维度 | 实际核查 |
| --- | --- |
| 结构 | `database/schema.sql:220` 起：`project_id`、**`finding_id NOT NULL` FK findings ON DELETE CASCADE**、`role`、`action_type CHECK('student_submission','teacher_decision')`、`round_no`、`statement`、`conclusion CHECK('cleared','confirmed','need_more')`、`idempotency_key`；唯一索引 `(finding_id, role, action_type, round_no)` |
| 能否记录文献确认 | **不能**：需要 `finding_id`，而文献内容确认不依附 Finding；`action_type` 无对应取值；`round_no` 语义按 Finding 轮次计数 |
| 是否混淆语义 | **会**：`reviews` 是学生说明/教师复核事件流；PDR 8.14 已明确“修复事件不是审查事件，不得写入 `reviews`（会污染 `round_no` 计算）”——同理可推内容确认也不应写入 |
| 事务可靠追加 | 追加式（触发器）本身可靠 |
| 冻结规范兼容 | 写入即改变 PDR 8.7 事件类型定义 → **需改冻结语义** |
| 结论 | **不采用**（结构性不适配，非“追加式即可用”） |

### 4.3 方案 C：`reference_confirmations`

| 维度 | 实际核查 |
| --- | --- |
| 结构 | `schema.sql:401-434`：`previous_status/confirmed_status` 均限定在 `matched/inconsistent/needs_review`；`reason NOT NULL`；`confirmed_by_*`、`actor_mode`；两个 FK `ON DELETE RESTRICT`；UPDATE/DELETE 触发器拒绝 |
| D7 原始定义 | PDR 11.1 三层表：历史确认事实层；11.2 伪代码以 `confirmed_status` 为“人工结论”，`previous_status` 取自 `human_review_status` |
| `confirmed_status` 语义 | **人工对机器匹配结论的确认/异议**，不是“书目内容已确认” |
| 记录内容确认 | 必须构造一个 `confirmed_status`（例如恒为 `needs_review`）→ **篡改语义**；或改 CHECK 增加 `content_confirmed` → **改 Schema + 改 D7** |
| 扩展影响 | 一旦混入内容确认，`human_review_status` 投影、报告门禁、D7 验收条款（“D7 全章一致”）都会被污染 |
| 事务可靠追加 | 最优（DB 级不可变 + FK RESTRICT + 索引） |
| 结论 | **不采用**（除非用户明确批准“扩展 D7 语义”，见 §11-Q1） |

### 4.4 维度汇总

| 维度 | A（JSON 数组） | B（reviews） | C（reference_confirmations） |
| --- | --- | --- | --- |
| 追加式历史 | 仅应用层 | 是（DB 级） | 是（DB 级） |
| 并发安全 | 依赖应用层读改写 | 强（唯一索引可防重） | 强 |
| 历史可追溯 | 弱（无索引/无 FK） | 强但语义错位 | 强 |
| 数据一致性 | 中（同列内自洽，缺 FK） | 高 | 高 |
| 冻结规范兼容 | **兼容** | **不兼容**（改 8.7） | **不兼容**（改 D7/8.13） |
| 查询能力 | 弱 | 强 | 强 |
| 后续扩展 | 差（需二次迁移） | 不适合 | 好（但语义已占用） |
| 实现复杂度 | 低 | 低（但错） | 中 |
| Schema 影响 | 无 | 需改表结构 | 需改 CHECK 或语义解释 |

---

## 5. 唯一推荐方案与理由

**推荐：过渡期用 A′（`edited_fields.confirmation_events` 追加数组），目标态用 D2（新增独立追加式表 `reference_content_confirmations`，下一 Schema 版本 + 迁移审批）。**

- A′ 的严格约束（避免“应用层追加”被误当审计）：
  1. 只允许 `reference_edit_service` 一个写入口修改该键；
  2. 每次追加事件（含 `event_id`、`previous_confirmation_id`），**禁止**改写既有元素；
  3. `save_reference_fields` 必须整段保留 `confirmation_events`，不得重建；
  4. 页面与报告必须标注“确认历史为应用层保留，尚未具备数据库级不可变性”；
  5. 需要 `expected_updated_at` 无条件启用（不可为 `None`）。
- 目标态 D2 的理由：只有独立表 + 触发器 + `ON DELETE RESTRICT` + 索引，才能满足“历史确认事实不可变、可追溯、可查询”，并与 D7 的历史层并列而不混用；`content_snapshot` 与 `fingerprint_version` 也才有干净落点。
- **不选 B**：`reviews` 需要 `finding_id NOT NULL`、`action_type` 只有学生说明/教师复核两类，写入即改冻结 8.7，且会污染 `round_no`（PDR 8.14 已给出同类禁令）。
- **不选 C**：`reference_confirmations` 的 `confirmed_status` 被 D7 冻结为“机器结论确认”，内容确认没有对应取值；复用必须改 CHECK 或伪造状态，属改冻结语义。

**为什么不给单一确定答案**：内容确认在 PDR 中不存在，任何“最终承载表”的选择都超出现有规范授权。因此本报告给出的是“**A′ 过渡 + D2 目标**”这一条推荐路径，并把“是否批准 D2、是否扩展 D7”作为用户在 §11-Q1 的裁决点。若用户只批准 A′ 而不批准 D2，则下一阶段只能在“应用层审计”定位下推进，不得对外宣称审计级不可变。

---

## 6. 确认指纹规范建议（本轮不改代码）

### 6.1 现状（代码事实）
`services/reference_edit_service.py:51-63`：
`sha256(json.dumps({confirmed_text,title,authors,venue,year,doi}, ensure_ascii=False, sort_keys=True))`，前缀 `"sha256:"`；无版本号、无规范化。

### 6.2 建议规范（v1）

| 项 | 规则 | 现状差异 |
| --- | --- | --- |
| 参与字段 | `confirmed_text`、`title`、`authors`、`venue`、`year`、`doi`（六项）；`raw_text` 不参与（它不可变）；`title_raw/title_main/title_sub` 暂不参与，若后续允许编辑则必须纳入并升版本 | 一致 |
| 规范化 | 字符串：Unicode **NFKC** → 去首尾空白 → 内部连续空白折叠为单空格；`year`：整数；`doi`：小写并去 `https://doi.org/` 前缀（与 `extract_doi` 输出一致） | **未做**（当前原样参与） |
| 缺失语义 | `None`、空串、纯空白 **统一规范为 `null`**，且三者不得产生不同指纹 | 部分（保存侧 `_clean` 转 None；读取旧数据可能存在 `""`） |
| 作者顺序 | **顺序敏感**（用数组保存规范化后的作者序列）；顺序变化即视为内容变化 | 一致（整串参与，顺序敏感） |
| 重复作者 | 保留重复（不去重），避免“去重后指纹相同”掩盖数据问题 | 一致 |
| JSON 序列化 | `sort_keys=True`、`ensure_ascii=False`、`separators=(",",":")`、UTF-8、无浮点（`year` 为 int） | `separators` 未固定（默认含空格），属实现细节但需固定以保跨环境一致 |
| 哈希 | SHA-256，小写十六进制 | 一致 |
| 版本 | 指纹字符串改为 `fp1:<hex>`，并在事件中单独存 `fingerprint_version='1'`；`v0` 为现格式 `sha256:<hex>`，仅用于验证历史 | **缺失** |
| 旧指纹验证 | 保留 `v0` 验证器；`confirmation_state` 先读版本，按版本验；`stale` 判定必须用**同一版本**重算，不得用 v1 规则重算 v0 指纹 | **缺失**（规则变化会让所有旧确认瞬间失效） |
| 字段变化后失效 | 任一参与字段变化 → 旧事件状态 `superseded`（派生），新编辑不删除事件；确认状态按“最新事件指纹 == 当前内容指纹”判定 | 大体一致（但无事件链） |
| 快照 | 事件内保存 `content_snapshot`（六字段规范化后的值），审计不再依赖当前行 | **缺失** |

### 6.3 必答问题

1. **同一数据在不同运行环境是否生成相同指纹？** 现状：只要 Python 版本/平台一致，`json.dumps(sort_keys)` 与 UTF-8 编码确定，答案是“是”；但**未做 Unicode 规范化**，同一字符的不同码位（NFC/NFD，如 `é`）会产生不同指纹，属实现细节缺陷。
2. **程序升级后能否验证旧指纹？** 现状：**不能保证**。因为没有版本号，一旦调整参与字段或规范化规则，旧指纹会被判 `stale`，用户看到“确认意外过期”。必须有版本分发。
3. **规范化规则变更如何兼容？** 升 `fingerprint_version`，旧事件按旧规则验证并标注“按 v0 规则确认”；不得批量重算改写历史。
4. **是否应保留确认时的字段快照？** 应该。理由：行内容会继续被编辑；只有快照能让第三方复核“当时确认了什么”。

### 6.4 需修改的位置（下一阶段，本轮不动）
- `reference_edit_service.py:51-63`（指纹改为带版本与规范化）；
- 同文件 `66-81`（按版本验证、区分“过期”与“版本无法解释”）；
- 同文件 `175-177`、`242-250`（改为追加事件而不是覆盖 `confirmed`）；
- `ui/view_models.py` 确认状态列（区分“已确认 / 已过期 / 无法解释的历史指纹”）。

---

## 7. 数据模型影响

| 方案 | 表/列 | 迁移 | 约束与索引 | 影响面 |
| --- | --- | --- | --- | --- |
| A′（过渡） | `"references".edited_fields` 内新增 `confirmation_events` 数组 | 无 | 无数据库约束；应用层唯一写入口 | 编辑/确认服务、ViewModel、页面历史折叠；报告与导出需解析 JSON |
| D2（目标） | 新表 `reference_content_confirmations` | 需新 Schema 版本 + 迁移（须批准） | `reference_id/document_id` FK `ON DELETE RESTRICT`；`actor_mode` CHECK；`event` 只 INSERT；`ux_rcc_ref_time` 索引；`content_snapshot`/`fingerprint_version` | 新 Repository、Service 改造、历史查询、报告门禁说明 |
| 现有表 | `references.human_review_status` | 不变 | 仍只表达 D7 人工投影 | 内容确认**不应**写它；若未来要写，属 D7 扩语义（需批准） |
| 现有表 | `reference_confirmations` | 不变 | 追加式不变 | 保持“机器结论确认”专用 |

结论：**本轮不产生任何 Schema 变更**；A′ 不改变数据模型结构，只改变 `edited_fields` 的内部约定，需同步更新其“约定文档”（当前无字段级 schema 说明，属 [规范存在歧义]）。

---

## 8. D7 兼容性结论

1. **当前实现没有违反 D7**：不写 `reference_confirmations`、不改 `human_review_status`、不动 `match_status` 的人工语义；D7 的三层结构在代码里保持原样（只是人工层未启用）。
2. **但当前实现也没有满足“人工确认可审计”**：因为 D7 只为“机器结论确认”定义了审计表，**内容确认不在 D7 覆盖范围**。
3. **任何直接复用 `reference_confirmations` 的方案都构成对 D7 的语义扩展**（`confirmed_status` 取值域、`previous_status` 来源、11.2 事务伪代码、11.3 历史保护的前提都会变），必须先有批准结论；在此之前不得实施。
4. **与 G1/G6 无关**：本次不涉及解析门禁与批次失败统计。
5. **与 D8/D9/D10**：A′ 不新增文件、不改事务策略；D2 新表仍走既有 `write_transaction`（`BEGIN IMMEDIATE`），符合 D10；备份目录（D9）无需新增。

---

## 9. PDR 5.2 / 12.3 / 12.4 决策建议

### 9.1 PDR 5.2 编辑后重跑

| 方案 | 体验 | 接口成本 | 失败处理 | 限流 | 状态管理 |
| --- | --- | --- | --- | --- | --- |
| 现实现：旧结论失效、手动重跑 | 多一步点击；结果可控 | 仅用户触发 | 失败不影响保存 | 自然节流 | 简单（`unverified`） |
| 保存后自动重跑（推荐口径） | 保存即得到新结论，减少“忘了核验” | 每次保存 1 次单源请求（DOI 命中时 1 次） | 保存必须先成功提交，再发起请求；失败仅写 `error` 记录并提示“可重试”，不回滚保存 | 复用现有 `VERIFY_MIN_INTERVAL_S` 与缓存；连续编辑同一文献时只保留最后一次 | 需要“核验中”瞬时态（前端 spinner），库内仍只有 `unverified/matched/...` |

建议：**保存事务提交成功后自动发起一次单源（Crossref）实时核验**；若失败，页面并列展示“已保存 + 核验失败原因 + 重试按钮”，不阻断保存。理由：PDR 5.2 原文“须重跑”是明确要求，且 5.5 已规定“实时优先、失败读缓存”，自动重跑与二者一致。
标注：[已有规范明确要求]（5.2 “须重跑”）+ [实现与规范不一致]（现为手动）。
不改 PDR 文本，只改实现；但“自动”与“手动”的解释权建议由用户在 §11-Q4 确认。

### 9.2 PDR 12.3 跨来源候选合并

要点与建议：
- **DOI 强键**：规范化 DOI 相同即同一文献；无 DOI 用（归一化标题 + 年份）软键。
- **字段优先级**：`doi` > `title` > `authors` > `year` > `venue`；「更完整」定义为：非空字段数更多，数量相同则按优先级高者胜；冲突字段写入 `diff_json` 并保留两侧值。
- **来源独立证据**：`verification_records` 每源一行（现状已如此）；合并只作用于“聚合层候选视图”，**不得**覆盖或删除任一来源的原始 `candidates_json`。
- **合并可追溯**：`diff_json` 内记录 `merged_from: ["Crossref","OpenAlex"]` 与每字段来源。
- **触发条件**：Crossref 零候选/候选不足/失败 → 才调用 OpenAlex（PDR 12.3 表格），而不是每次都双源。
标注：[已有规范明确要求]（12.3）+ [实现与规范不一致]（未合并）。其中“字段优先级/更完整定义”属 [规范存在歧义]，建议写入 Addendum 而非改 PDR。

### 9.3 PDR 12.4 批量核验

- **本阶段是否必要**：不是。0.3 已能用单条核验形成完整证据链的最小闭环；批量属“效率能力”，且会引入 `verification_batches` 状态机（PDR 12.4 七种情况、`interrupted` 恢复）与限流排队。
- 若要做：事务边界应为“每条文献一个事务（记录 + 聚合）”，批次状态单独更新；失败重试按文献粒度；两源调用需全局限流；中断恢复只处理 `unverified`。
- 建议：**下一阶段列为 P2（后续增强）**，先完成确认审计与 12.3 合并。
标注：[规范存在歧义]（12.4 只定义完成判定，未定义优先级/是否 P0）。

### 9.4 核验历史展示

| 项 | 分类 | 说明 |
| --- | --- | --- |
| 确认事件审计（P1-5） | **下一阶段阻断项** | 证据链的前提 |
| 跨来源结论冲突可见（已实现 caption + `source_conflict`） | 下一阶段阻断项（保持并强化） | 现在只有一行 caption，建议在状态块内明确“哪个来源说了什么” |
| 查询参数 `query_value`、HTTP 状态、耗时、缓存回退原因 | 后续增强 | 已落库，未展示 |
| 单来源结果（已加“单源结果”列） | 已完成 | 保持 |
| 查询时间 / 来源 / 方式（实时/缓存/演示） | 已完成 | 保持 |
| 批量核验界面 | 当前不必要 | 见 9.3 |

标注：展示类多为 [规范存在歧义]（PDR 5.4 只说“尽可能展示”）。

---

## 10. 作者姓名匹配风险（只读探针实测）

### 10.1 实际代码
`services/verification_service.py:80-110`：`_author_names` 按 `[,;，；、]| and ` 切分；`_name_matches` 规则为“整名相同 **或** 共享任一个 ≥3 字符的拉丁片段”；`_author_relation` 在任一侧缺失时返回 `(False, False)`，两侧都有且无交集才判“冲突”。

### 10.2 对抗样本结果（只读探针 `author_cases.py`，纯内存，无库无网）

| # | 场景 | 引用作者 | 候选作者 | 实际 | 期望 | 判定 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 全名 vs 姓+首字母 | `LeCun Y` | `Yann LeCun` | 匹配 | 匹配 | ✅ |
| 2 | 姓名顺序变化 | `Yann LeCun` | `LeCun Yann` | 匹配 | 匹配 | ✅ |
| 3 | 中间名 | `Geoffrey E. Hinton` | `Hinton G` | 匹配 | 匹配 | ✅ |
| 4 | 中文整名 | `张三` | `张三` | 匹配 | 匹配 | ✅ |
| 5 | 中文同姓不同人 | `张三` | `张四` | 冲突 | 冲突 | ✅ |
| 6 | 同姓不同名（短名） | `Li Si` | `Li Ming` | 冲突 | 冲突 | ✅ |
| 7 | **同姓不同名（长名）** | `John Smith` | `Jane Smith` | **匹配** | 冲突 | ❌ **误匹配** |
| 8 | **共享 3 字符虚词** | `Johannes van der Waals` | `Jan van der Berg` | **匹配** | 冲突 | ❌ **误匹配** |
| 9 | 共享 2 字符虚词 | `Maria de la Cruz` | `Jose de la Vega` | 冲突 | 冲突 | ✅（但属巧合） |
| 10 | **变音符号** | `Müller H` | `Muller H` | **冲突** | 匹配 | ❌ **误冲突** |
| 11 | 连字符名 | `Jean-Pierre Dupont` | `Dupont Jean Pierre` | 匹配 | 匹配 | ✅ |
| 12 | 缩写连写 | `LeCun Y.` | `Y. LeCun` | 匹配 | 匹配 | ✅ |
| 13 | 后缀 Jr. | `Smith J Jr` | `Smith J` | 匹配 | 匹配 | ✅ |
| 14 | 引用仅 1 位作者 | `LeCun Y` | 3 人全列 | 匹配 | 匹配 | ✅ |
| 15 | 作者顺序不同 | 3 人 | 逆序 3 人 | 匹配 | 匹配 | ✅ |
| 16 | 完全不同的三人 | LeCun/Bengio/Hinton | Ng/Goodfellow/Hassabis | 冲突 | 冲突 | ✅ |
| 17 | **共享姓氏但不同人** | `Alexander Smith` | `Alexandra Smith` | **匹配** | 冲突 | ❌ **误匹配** |
| 18 | **单字符姓** | `Li` | `Li Wei` | **冲突** | 匹配或存疑 | ❌ **误冲突** |
| 19 | 全大写 | `LECUN Y` | `Yann LeCun` | 匹配 | 匹配 | ✅ |
| 20 | 名与姓颠倒+缩写 | `Hinton G` | `G. Hinton` | 匹配 | 匹配 | ✅ |

### 10.3 对最终 `matched` 的影响（实测）

| 场景 | 输入 | 实际结论 |
| --- | --- | --- |
| 同姓不同人 + 标题精确 + 年份一致 + 无 DOI | `John Smith` vs `Jane Smith`，title=Deep learning，2015 | **`matched` 0.9**（`conflicts=[]`） |
| 作者完全不同 + 标题精确 + 年份一致 | `John Smith` vs `Andrew Ng` | `inconsistent` 0.8，`conflicts=[作者]` |

### 10.4 结论与建议

- **“共享 ≥3 字符片段”确实过宽**：任何同姓（Smith、Wang、张）都会被判为“同一作者”，并把“作者明确冲突”变成“作者有交集”，从而绕过 PDR 12.1-3 的保护。虚词 `van der / von der` 同理。
- **不建议放宽，而应收紧并分层**：`matched` 要求“姓相同 **且** 名首字母或全名可对应”；仅有姓氏重合只能算“弱重叠”，不得计入 `author_overlap`；虚词表（`de/la/van/der/von/da/di`）不参与片段比较；Unicode NFKD 去变音后再比较。
- **误冲突也要处理**：`Müller` vs `Muller`、`Li` vs `Li Wei` 目前直接判 `inconsistent`（PDR 12.1-3 的“明确冲突”），会把正确文献判成冲突；建议把“无交集但仅差变音/单字姓名”降为 `needs_review`，只保留“姓氏不同”为明确冲突。
- 标注：[规范存在歧义]（12.1-3 未定义“明确冲突”的判定粒度）+ [需用户批准的新决策]（是否允许把“无交集”降为 `needs_review`，这会改变 `inconsistent` 的触发面）。
- 本轮只设计样本，**未改规则**；上述 20 例建议直接转成 `tests/test_verification_service.py` 的参数化用例。

---

## 11. 必须由用户批准的事项（可直接作为决策问题）

| # | 决策问题 | 选项 | 若不做决定的后果 |
| --- | --- | --- | --- |
| Q1 | 内容确认事件的承载：A′ 过渡 + D2 新表 / 立即扩展 D7 / 暂不实现 | 三选一 | 维持现状：只有最后一次确认，证据链不可审计 |
| Q2 | 内容确认是否需要理由（D7 风格 ≥10 字符）？ | 需要 / 不需要（仅记录角色与时间） | 页面与数据模型无法定稿 |
| Q3 | 指纹规范 v1 是否采纳（NFKC、空值归一、版本号 `fp1`、快照保留、v0 兼容）？ | 采纳 / 调整后采纳 | 程序升级后旧确认会成批失效 |
| Q4 | PDR 5.2“须重跑”的解释：保存后自动重跑 / 仅失效等手动重跑 | 二选一 | 0.3 与 PDR 的偏差持续存在 |
| Q5 | 12.3 合并细则：字段优先级与“更完整”定义是否按 §9.2 | 批准 / 修改 | 双源候选永远不合并，用户需手动两次 |
| Q6 | 12.4 批量核验是否列为下一阶段 P0 | 是 / 否（P2） | 排期无法确定 |
| Q7 | 作者“明确冲突”的判定细化（收紧 matched、把变音/单字降为 needs_review） | 批准 / 仅收紧 / 维持 | 存在误 `matched`（同姓不同人）风险 |
| Q8 | demo 身份规则（`actor_mode`、`confirmed_by_label` 必含“演示”）是否适用于内容确认 | 适用 / 不适用 | 演示态确认无法区分真伪身份 |

---

## 12. 下一阶段推荐实施顺序

1. **文档先行（不写代码）**：按 §13 起草 ADR-019 与 Addendum-03 草案，落实 Q1–Q3；用户批准前不动实现。
2. **确认事件（A′ 过渡）**：唯一写入口 + 追加数组 + `previous_confirmation_id` + `content_snapshot` + `fingerprint_version`；页面提供“确认历史”折叠区，并标注“应用层保留”。
3. **指纹 v1**：NFKC/空值归一/DOI 小写/版本分发/v0 兼容；补 `tests/test_reference_edit.py` 的版本与兼容用例。
4. **5.2 自动重跑**（Q4 批准后）：保存成功后单源实时核验，失败不阻断，页面并列失败原因。
5. **12.3 候选合并**：DOI 去重、字段优先级、`diff_json` 合并来源、保留双源原始记录。
6. **作者匹配细化 + 20 例对抗测试**（Q7 批准后）。
7. **Schema 2400 新表 D2**（若 Q1 批准）：单独迁移审批与回滚方案；在此之前不改任何 Schema。
8. **12.4 批量核验**（Q6 若为 P0 则提前，否则最后）。

本轮到此停止，不进入上述任何实施步骤。

---

## 13. 需新增或修改的 ADR / Addendum 草案清单（只列清单，未创建、未修改）

| 文档 | 动作 | 应覆盖内容 | 前置 |
| --- | --- | --- | --- |
| `docs/decisions/ADR-019-content-confirmation-audit.DRAFT.md` | **新增草案** | 内容确认事件的语义（§3）、A′/D2 决策（§5）、D7 兼容结论（§8）、与 D7 并存的边界 | 用户批准 Q1/Q2 |
| `docs/revisions/PaperProof_2.3_PDR_Addendum_03.DRAFT.md` | **新增草案** | 5.2 补充“内容确认”定义与审计要求；5.2 重跑口径；12.3 字段优先级/“更完整”；12.4 阶段优先级；5.4 中文状态文案统一 | 用户批准 Q4/Q5/Q6 + 文案清单 |
| `docs/decisions/ADR-020-schema-2400-content-confirmation.DRAFT.md` | **新增草案（仅在 D2 获批后）** | 新表 DDL 设计、触发器、FK RESTRICT、迁移与回滚、备份要求 | Q1 选择 D2 + 迁移审批 |
| `docs/decisions/ADR-016-uncited-finding-representation.DRAFT.md` | 状态不变 | 不因本报告变更 | — |
| `docs/decisions/ADR-017-pytest-real-db-guard.DRAFT.md` | 状态不变 | 本报告未涉及 | — |
| `docs/revisions/PaperProof_2.3_PDR_Addendum_02.DRAFT.md` | 状态不变（仅作为“内容指纹 + 追加事件”思路的参考） | 不因本报告修改 | — |
| `docs/reviews/PaperProof_next_stage_decision_review.md` | 本报告（新增，已完成） | §1–§13 | — |

**声明**：本报告未创建上述任何草案文件，未修改 PDR/Addendum-01/ADR-016/ADR-017/Addendum-02，未批准任何草案，未改代码、Schema、迁移、测试与 Git 工作区。
