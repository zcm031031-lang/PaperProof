# PaperProof 2.3 PDR 受控增量修订 · Addendum 02（草案 v2，待批准）

- **状态：** **草案 v2，整体待批准**；不存在“部分可批准”表述。未批准前不得在代码、页面、报告中作为正式规范引用
- **适用范围：** 未引用文献的机器评估、学生说明、教师处理、诊断码、Finding 证据模型、测试进程保护
- **不变更范围：** 冻结 `PaperProof_2.3_PDR.md` 与 Addendum-01 不改；D8/D9/D10/G1/G6/O10 不动；方案 C 维持；第一版引用格式范围不扩大
- **依赖决策：** §8 全部条目；ADR-016 的 B1/B2 与哈希/索引；ADR-017 的 A/B 判定与启动器
- **实施前置条件：** 本文件获批 + ADR-016/017 获批 + 迁移方案另行立项
- **验收标准：** 每一条款有产生、更新、清除规则；14 场景与 11 身份情形有对应测试设计；状态名与代码映射唯一
- **未验证事项：** 见 §9；页面与报告均未实现

## 0. 版本与修订记录

| 版本 | 日期 | 变更 |
|---|---|---|
| v1 | 2026-12-16 | 建立 R39–R48 共 **10 个编号**；给出说明机制初稿 |
| v2 | 2026-12-18 | **撤回 v1 §5.4 的 S1「`confirmed_uncited → explained_exempt`」状态转换**（该写法让人工说明覆盖机器事实）；改为 §2 三维正交模型；扩写 R39–R43；补 11 种身份情形与 14 场景；补六种计数与 Finding 资格表；修正“7 项”误计为 10 条 |

> 计数说明：R39–R48 为 **10 条**。若按主题分组统计，可分为 4 组：汇总语义（R39–R42）、诊断码（R43）、说明机制（R44）、证据与保护（R45–R48），但不得据此把条数写成 7。

## 1. 修订条目（全部“待决策”）

| 编号 | 影响 PDR 位置 | 原始要点 | 增量要求 | 状态 |
|---|---|---|---|---|
| R39 | 5.6 | `uncited_reference` 判定 | `confirmed`＝至少一条逐条 `confirmed_uncited`；明确有效参考文献、无效条目、空列表、说明是否影响机器计数 | 待决策 |
| R40 | 5.6、6.x | 无并存展示规则 | 并列展示四类列表＋限制；给出汇总对象结构与页面字段；候选不覆盖已确认 | 待决策 |
| R41 | 5.6 | “学生已说明不生成” | 说明改为**人工处理维度**，不是机器评估的互斥状态；机器事实与人工记录同时保留 | 待决策 |
| R42 | 5.6 | 无聚合名定义 | 八种情形逐一定义；`no_uncited_references` 未获批前仅内部实现名 | 待决策 |
| R43 | 5.6、5.3 | 仅 reason code | 两个诊断码各定义九项行为 | 待决策 |
| R44 | 5.6、5.7 | 无说明存储 | 11 种身份情形、记录字段、寿命周期事件、撤销重评 | 待决策 |
| R45 | 5.6、8.6 | 证据锚点空白 | 长期 B、当前 C；五个完成状态；七问 | 待决策 |
| R46 | 8.6 | 唯一索引 | 五层哈希、候选索引、冲突案例、迁移影响 | 待决策 |
| R47 | 7.4、8.2 | R29/R38 | 测试进程识别与真实库身份识别分离；单调标记；fail-closed | 待决策 |
| R48 | 5.3 | 格式边界 | 不扩大；未支持格式只作诊断 | **维持现状** |

## 2. 状态模型（三正交维度）

### 2.1 A：机器评估事实（`machine_fact`）

| 值 | 含义 | 与现有一致性 |
|---|---|---|
| `cited` | 该有效条目出现在支持范围的正文引用集合中 | 现有 `cited` |
| `confirmed_uncited` | 四条件（覆盖充分、编号可靠、映射完整、无未支持格式）均满足且未匹配 | 现有 `confirmed_uncited` |
| `candidate` | 任一条件不满足，不能断言未引用；必须带 `candidate_reason` | 现有 `candidate_*` 收敛为 `candidate` + reason |
| `insufficient_information` | 无法形成逐条判断（空列表、解析失败、诊断不可用） | 新增聚合层值，**不替代**逐条 conclusion |
| `invalid_reference` | 条目存在但无效（`seq_no` 为空、文本为空） | 现有代码**直接跳过**，本模型要求单独计数 |

规则：A 只由规则与数据决定，**不受学生说明影响**；说明不得把 `confirmed_uncited` 改为 `cited`，不得删除机器事实。

### 2.2 B：学生说明状态（`explanation_state`）

| 值 | 产生 | 更新/清除 |
|---|---|---|
| `no_explanation` | 无任何有效说明 | 提交说明 → active |
| `active_explanation` | 提交且内容指纹与当前条目一致、身份已确认 | 撤销 → revoked；内容变化 → stale；身份不可确认 → identity_unconfirmed |
| `revoked_explanation` | 学生撤销，写独立事件 | 再次提交 → active（新事件） |
| `stale_explanation` | 文献内容或文本指纹变化 | 重新提交 → active；不得自动恢复 |
| `identity_unconfirmed` | `reference_id` 无法可靠绑定 | 身份恢复并确认后 → 重新评估（不得自动 active） |

规则：说明是独立人类证据，不是删除机器证据的命令；说明有效只影响该条是否进入**当前待处理 Finding 集合**。

### 2.3 C：教师处理状态（`teacher_state`）

| 值 | 含义 | PDR 13.2 映射 |
|---|---|---|
| `not_reviewed` | 无学生正式提交 | `open` |
| `awaiting_review` | 学生已提交，待教师结论 | `student_submitted` |
| `accepted` | 教师接受学生说明 | `closed_cleared` |
| `rejected` | 教师认为问题成立 | `closed_confirmed` |
| `closed` | 终局展示包装，不新增业务结论 | 由 accepted/rejected 派生 |

补充：PDR 的 `awaiting_supplement` 暂归入 `awaiting_review` 并单列“需补充”标记；是否升为独立 C 值**待决策**。`closed` 与 accepted/rejected 的并存关系需在实施前定稿，避免同一事实两种写法。

### 2.4 核心规则

1. 提交说明**不得**把 `confirmed_uncited` 改成 `cited`。
2. 说明不得删除、覆盖机器证据与历史诊断。
3. 说明有效只影响“当前待处理 Finding 集合”，不抹除机器事实。
4. 撤销后必须重新评估，不复用缓存结论。
5. 内容变化后旧说明不自动生效。
6. 身份无法确认不得自动豁免（fail-closed）。
7. 教师已关闭记录不得被学生新说明静默改写。

### 2.5 六种计数（不得混用）

| 计数 | 单位 | 定义 |
|---|---|---|
| `machine_confirmed_count` | 有效参考文献条数 | A=`confirmed_uncited`，**不看说明** |
| `active_explanation_count` | 说明条数 | B=`active_explanation` |
| `actionable_confirmed_count` | 有效参考文献条数 | A=`confirmed_uncited` 且 B≠active 且身份已确认 且 C∉{accepted, closed(accepted)} |
| `candidate_count` | 有效参考文献条数 | A=`candidate` |
| `cited_count` | 有效参考文献条数 | A=`cited` |
| `teacher_reviewed_count` | **Finding 条数** | C∈{accepted, rejected} 的 Finding 数，单位与其他五项不同，页面必须注明 |

`machineConfirmedCount` 与 `actionableConfirmedCount` **必须作为两个独立指标**：前者回答“机器确认了多少”，后者回答“现在还有多少需要处理”。两者相等与否由说明与教师处理决定，不得互相替代。

### 2.6 Finding 资格 ≠ 已创建 ≠ 已持久化 ≠ 可回查

| 环节 | 判定 | 当前状态 |
|---|---|---|
| 资格（eligible） | A=confirmed_uncited 且 B≠active 且身份确认 且 C 未接受 | 可计算（逐条） |
| 创建（created） | 需证据锚点与生命周期，方案 C 下**不创建** | 未实现 |
| 持久化（persisted） | 写入 findings 行 | 未实现 |
| 证据回查（retrievable） | quote/锚点/覆盖条件可复核 | 未实现 |
| 生命周期（lifecycle） | 五态与事件投影 | 未实现 |

### 2.7 14 场景验证表（设计）

计数顺序：machine / actionable / candidate / cited / activeExplanation / teacherReviewed。

| # | 场景 | A 机器事实 | B 说明 | C 教师 | 计数 | Finding 资格 | 页面要点 |
|---|---|---|---|---|---|---|---|
| 1 | 仅 confirmed | 1 confirmed | 无 | not_reviewed | 1/1/0/0/0/0 | eligible，未创建 | 已确认未引用 1 条 |
| 2 | 仅 candidate | 1 candidate | 无 | — | 0/0/1/0/0/0 | 不合格 | 待确认候选 1 条 + 原因 |
| 3 | 仅 cited | 1 cited | 无 | — | 0/0/0/1/0/0 | 不合格 | 已引用 1 条 |
| 4 | 仅有效说明（针对 confirmed） | 1 confirmed | active | not_reviewed | 1/0/0/0/1/0 | 不合格（当前） | 机器确认 1、已有说明 1、待处理 0；不得写“无未引用” |
| 5 | cited + 说明 | 1 cited | active | — | 0/0/0/1/1/0 | 不合格 | 已引用且附说明，说明不改变事实 |
| 6 | confirmed + candidate | 各 1 | 无 | — | 1/1/1/0/0/0 | 前者 eligible | 两列表并列，候选不覆盖已确认 |
| 7 | confirmed + 说明 | 1 confirmed | active | not_reviewed | 1/0/0/0/1/0 | 不合格 | 同 #4 |
| 8 | confirmed + candidate + 说明 | 1/1 | active（针对 confirmed） | not_reviewed | 1/0/1/0/1/0 | 不合格 | 已确认（有说明）、候选、限制并列 |
| 9 | 撤销说明 | 1 confirmed | revoked | not_reviewed | 1/1/0/0/0/0 | **eligible（重评后）** | 说明已撤销，恢复待处理 |
| 10 | 修改文献内容 | 按新内容重算（示例 confirmed） | stale | not_reviewed | 1/1/0/0/0/0 | eligible（需新说明） | 旧说明失效，旧结论不自动沿用 |
| 11 | 重传文档 | 新 document_id 重算 | 新版本无说明 | not_reviewed | 按新评估 | 仅新版本可 eligible | 旧版本记录只读保留，不跨版本继承 |
| 12 | 教师关闭后再提交说明 | 不变 | active（新事件） | closed(accepted) | 1/0/0/0/1/1 | 不合格 | 不得静默重开；需明确“新 Finding / 拒绝”规则 |
| 13 | 身份无法确认 | 可仍为 confirmed | identity_unconfirmed | — | 1/0/0/0/0/0 | 不合格（fail-closed） | 显示“身份不可确认”，不自动豁免 |
| 14 | 覆盖不足 | candidate(coverage) | 任意 | — | 0/0/1/0/0/0 | 不合格 | “覆盖不足，无法断言” |

## 3. R39–R43 收口细则

### 3.1 R39 `confirmed` 定义

- 有效参考文献：`document_id` 存在、`deleted_at IS NULL`、`seq_no` 非空、`raw_text/confirmed_text` 非空。
- `confirmed`＝至少一条 `machine_fact=confirmed_uncited`；**不是**“所有未匹配条目都已确认”。
- 无效条目：单独计入 `invalid_reference`，不进入分母，不参与 confirmed/candidate 计数；页面单列“数据质量”提示。
- 空列表：`insufficient_information`，不得输出 `no_uncited_references`，不得写“没有未引用问题”。
- 说明：只影响 `actionable`，不影响 `machine_confirmed`。

### 3.2 R40 汇总对象与页面字段

设计结构（不落地为 Schema）：

```text
uncited_summary = {
  machine: {confirmed: [...], candidate: [{..., reason}], cited_count, invalid: [...], insufficient_reason},
  explanation: {active: [...], revoked: [...], stale: [...], identity_unconfirmed: [...]},
  teacher: {awaiting_review: [...], accepted_count, rejected_count},
  counts: {machine_confirmed, actionable_confirmed, candidate, cited, active_explanation, teacher_reviewed},
  limitations: {coverage, syntax, numbering, mapping, unsupported_formats}
}
```

页面字段：已确认未引用 / 待确认候选（含原因）/ 已识别引用（计数）/ 学生说明 / 扫描与映射限制 / 六项计数。报告同理，但报告未实现。

### 3.3 R41 `explained_exempt` 重定义

- 从“机器评估结论”降为“人工处理信息”的展示标签；机器事实保持 `confirmed_uncited`。
- 仅 explained 或 `cited+explained`：文档级不得 `confirmed`；`uncited_conclusive` 不得为 true。
- 机器结果与人工记录同时保留，页面同时展示两条信息。
- 现有代码 `conclusion="explained_exempt"` 需在实施时改为“机器事实 + 说明标记”，本轮不改代码。

### 3.4 R42 八种情形

| # | 情形 | 机器汇总 | 是否可输出“无未引用问题” | 页面表达 |
|---|---|---|---|---|
| 1 | 空列表 | insufficient | 否 | “无有效参考文献，无法评估” |
| 2 | 全部已引用 | 0 confirmed | 仅在四条件均可靠时为“已确认不存在未引用” | 附覆盖/格式说明 |
| 3 | 全部已说明 | N confirmed | 否 | “机器确认 N 条，均有有效说明，待处理 0” |
| 4 | 存在候选 | 有 candidate | 否 | 候选列表 + 原因 |
| 5 | 覆盖不足 | candidate(coverage) | 否 | “覆盖不足，无法断言” |
| 6 | 有未支持格式 | candidate(unsupported) | 否 | 格式限制说明 |
| 7 | 映射不确定 | candidate(mapping) | 否 | 映射限制说明 |
| 8 | 含无效条目 | 另计 invalid | 否 | 数据质量提示 + 其余条目结论 |

`no_uncited_references` 未获批前仅作内部实现名，不作为页面对外结论。

### 3.5 R43 诊断码九项

| 项 | `unsupported_citation_formats` | `mapping_uncertain` |
|---|---|---|
| 触发条件 | 支持范围外检测到上标数字/作者—年份等信号 | 存在引用编号或信号但无法映射到具体有效条目 |
| 证据来源 | `para_map` 段落标记 | 解析结果中的未匹配出现 |
| 证据位置 | `paragraph_index` + 信号类型 | `paragraph_index` + 字符区间 + 原片段 |
| 能否并存 | 可 | 可 |
| 清除条件 | 重扫后无该类信号 | 重扫后无未映射出现 |
| 重解析更新 | 重算并替换诊断，旧诊断标过期 | 同左 |
| 是否持久化 | 当前存于 `citation_sync_detail_json`，未独立持久化 | 同左 |
| 影响 Finding 资格 | 是：该条只能 candidate | 是：该条只能 candidate |
| 影响报告表达 | 必须写明“格式未覆盖”，不得输出确定未引用 | 必须写明“映射不确定” |

两个码均**不得**改变 `citation_sync` 与 `reference_list_sync`。

## 4. R44 学生说明机制（设计，不改 Schema）

### 4.1 绑定字段

`project_id`、`document_id`、`reference_id`、文本快照或指纹、说明内容、提交时间、操作者角色与标识、追加式历史事件。`actor_mode` 区分 `demo`/`authenticated`；演示模式不得伪造真实学生/教师/学校/学号。

### 4.2 11 种身份情形

| # | 情形 | 身份是否稳定 | 说明处理 |
|---|---|---|---|
| 1 | 同文档重复解析 | 未验证 | 身份不可确认则 `identity_unconfirmed` |
| 2 | 同文件重复上传 | 新文档版本 | 说明绑定 document_id，不跨版本继承 |
| 3 | 新文档版本 | 不稳定 | 仅展示旧说明，不自动生效 |
| 4 | 内容修改 | 身份稳定、内容变化 | `stale_explanation` |
| 5 | 条目删除 | 软删除保留 id | 说明保留但不可 action |
| 6 | 删除后恢复 | 稳定 | 重新评估，不自动 active |
| 7 | 两条相同内容条目 | 需 occurrence 区分 | 不得按文本合并 |
| 8 | 两条相同内容条目交换顺序 | 内容相同、顺序变化 | 按 reference_id/occurrence 区分，不得按 `seq_no` |
| 9 | 拆分 | 无定义 | 需定义身份迁移规则；未定义前 fail-closed |
| 10 | 合并 | 无定义 | 同上 |
| 11 | `reference_id` 无法可靠恢复 | 不可靠 | `identity_unconfirmed`，不自动豁免 |

### 4.3 说明生命周期事件

提交 → 生效 → 撤销 → 内容变化 → 重新解析 → 身份失效 → 教师复核 → 历史查询。全部追加式，不物理删除；教师关闭后学生再提交只能新增“复审请求”事件，不得静默改写已关闭记录（是否允许新 Finding 待决策）。

### 4.4 状态转换（三维组合，替代 v1 S1–S8）

| # | 操作 | A 机器事实 | B 说明 | C 教师 | 说明 |
|---|---|---|---|---|---|
| T1 | confirmed 提交说明 | 不变 | active | not_reviewed | 不生成 Finding；不改变机器事实 |
| T2 | candidate 提交说明 | 不变 | active | not_reviewed | 仍为候选，不升级 |
| T3 | cited 提交说明 | 不变 | active | — | 仅记录，不影响引用事实 |
| T4 | 撤销说明 | 重评 | revoked | 不变 | 恢复待处理（若仍 confirmed） |
| T5 | 内容变化 | 重算 | stale | 不变 | 旧说明失效 |
| T6 | 身份不可确认 | 不变 | identity_unconfirmed | 不变 | fail-closed，不豁免 |
| T7 | 文档重新解析/重传 | 新版本重算 | 按 document_id 隔离 | 按版本隔离 | 旧记录只读 |
| T8 | 教师已关闭后再提交 | 不变 | active（新事件） | closed | 拒绝静默改写，规则待决策 |

## 5. R47 测试进程保护

见 ADR-017 v4：A 测试进程识别、B 真实库身份识别、七行组合矩阵、副作用顺序、启动矩阵与失败行为。本节不重复，只声明：Addendum-01 的 R29/R38 由 R47 增补，不删除。

## 6. 报告五类表达

| 类别 | 允许 | 禁止 |
|---|---|---|
| 机器识别事实 | “识别到/未识别到” | “论文没有引用” |
| 诊断 | “无法可靠确认” | “确定未引用” |
| 候选项 | “待确认候选” | “问题成立” |
| 正式 Finding | “待核验问题”（仅已创建） | “学术不端” |
| 人工记录 | “学生已说明/教师已复核” | “系统已认定” |

五类必须分开；报告层未实现，不得称链路完成。

## 7. 文档内部一致性修正

| # | 问题 | 处理 |
|---|---|---|
| 1 | R39–R48 条数误写为 7 | 更正为 10 条，见 §0 |
| 2 | ADR-017 批准状态自相矛盾 | 统一为“整体待批准”，见 ADR-017 v4 |
| 3 | ADR-016 v1 与 v2 冲突 | 声明 v3 取代冲突部分，v1 公式撤回 |
| 4 | B1/B2 与方案 C 关系 | C 为当前唯一安全状态；B1/B2 仅为长期候选 |
| 5 | 说明被同时定义为机器状态 | 改为 B 维度，A 不含 explained |
| 6 | 机器确认数与待处理数混用 | §2.5 拆为两个指标 |
| 7 | 资格＝已创建 | §2.6 五环节分列 |
| 8 | 创建＝可回查 | 同上 |
| 9 | 报告未实现却称完成 | §6 明确未实现 |
| 10 | 诊断/候选/正式/说明/复核混排 | §2 与 §6 分开 |
| 11 | 状态名缺产生/清除规则 | §2.1–2.3、§4.3 补齐 |

## 8. 待决策清单（10 条）

1. R39：有效/无效条目与空列表的最终表达。
2. R40：汇总对象是否按 §3.2 结构落地。
3. R41：是否确认“说明不进机器维度”。
4. R42：八情形与 `no_uncited_references` 是否保留。
5. R43：两个诊断码是否正式化、是否持久化。
6. R44：说明数据模型与 11 情形规则。
7. R45：B1/B2 取舍与实施时点。
8. R46：哈希五层与唯一索引方案、跨版本关系。
9. R47：ADR-017 v4 六项。
10. C 维度 `closed` 与 accepted/rejected 的关系、`awaiting_supplement` 是否独立。

## 9. 验证状态声明

- 本文件全部为设计；除标注“已证实”的缺陷外，未实现、未运行。
- 未改冻结 PDR、未改 Schema、未迁移、未触碰真实库、未重新暂存、未 commit、未跑 O10。
- 未验证：B1/B2 实际锚点稳定性、说明机制、诊断码持久化、报告表达、页面展示。
