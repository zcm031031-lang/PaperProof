# PaperProof 决策落定与规范兼容性 / 技术设计（Q1–Q8）

- 文档性质：决策记录 + 规范提案 + 技术设计。**不是**已批准规范，**不包含**业务代码实施
- 日期：2026-12-20
- 决策来源：项目负责人给出的八项决策基线（见 §1）；本文件逐字保持其含义，不做扩张解释
- 执行约束：未改冻结 PDR、未改 Schema/迁移、未改真实库、未改业务代码与测试、未改 Git 暂存区与工作区、未启用或修改 `reference_confirmations`、未引入任务队列、未实施 Finding/批量核验、未重构核验服务
- 目标文件前置检查：`docs/reviews/PaperProof_decision_resolution.md` 在本轮写入前**不存在**（该目录下仅有 `PaperProof_0.3_reliability_review.md`、`PaperProof_next_stage_decision_review.md`），因此按“不存在才新建”执行

> 标签约定：**[已有规范明确支持]** / **[与已有规范冲突]** / **[规范空白]** / **[材料不足暂无法确认]**
> 依据均为本轮实际读取的仓库文件与章节；草案（`.DRAFT.md`）一律**不**作为规范依据。

---

## 1. 八项决策正式记录（负责人基线，含义不得改变）

| # | 决策 | 关键约束（写入设计时不得越界） |
| --- | --- | --- |
| Q1 | 人工确认审计采用 **A′ 过渡** | 暂不改 Schema；确认历史追加保存在 `edited_fields.confirmations`；**唯一 Service 写入口**；每次确认独立事件 + 字段快照 + 指纹；沿用现有事务与 SQLite 并发保护；普通编辑不得覆盖或删除历史确认；**不得**把 A′ 描述为数据库级不可变审计；目标态为独立追加式确认记录表（D2，另行审批）；**禁止**直接启用或修改 `reference_confirmations`，不得改变 D7 现有语义 |
| Q2 | 确认理由**非强制** | 可选结构化理由枚举 `manual_correction` / `metadata_verified` / `source_document_checked` / `other`；`other` 可填说明；理由是**用户操作说明**，不代表系统验证真实性 |
| Q3 | 指纹 **版本化 SHA-256**，目标 `fp1` | NFKC；逐字段规范化；区分 None/缺失/空串；作者按原顺序；DOI 统一规范化；JSON 确定性序列化；保存确认时字段快照；保留历史 v0 验证能力；算法升级不得破坏历史确认验证；细节先文档提案再进代码 |
| Q4 | 编辑后**自动**重新核验 | 保存编辑 → 提交事务 → 旧核验结果失效 → 自动单来源核验一次 → 展示状态；核验失败不得回滚已成功编辑、不得覆盖 `raw_text`、不得伪造成功；不引入任务队列 |
| Q5 | 跨来源**字段级合并** | 不设全局来源赢家；DOI 冲突必须人工复核；年份冲突保留冲突信息；标题冲突不得静默覆盖；作者列表保留来源差异；每个合并字段可追溯来源；原始来源核验记录必须保留 |
| Q6 | 批量核验**不列下一阶段 P0** | 当前不实施 |
| Q7 | 作者匹配**必须收紧** | 禁止仅凭短片段或常见姓氏判匹配；变音差异、单字姓名关系不明、信息不完整优先降级 `needs_review`；明确不同作者才判冲突；不得仅凭一个作者差异判整篇 `inconsistent`；补正反对抗样本 |
| Q8 | Demo 身份 | 演示项目可做内容确认但必须标演示身份；沿用 `is_demo` 语义；Demo 确认事件可识别；不得把角色标记描述为真实身份认证；演示数据重置不得影响真实项目数据 |

---

## 2. 规范兼容性检查（逐条，含实际文件与条款）

### 2.1 实际读取的规范文件

| 文件 | 标识 / 状态 | 与本次相关的条款 |
| --- | --- | --- |
| `PaperProof_2.3_PDR.md`（93054 B） | 2.3 **冻结**，第 11 行明确“D1–D7 共七项决策冻结” | 5.2（L226–252）、5.4（L295–329）、5.5（L331–373）、8.5（L846–889）、8.13（L1077–1104）、8.15（L1119–1127）、8.16（L1129–1135）、11.1–11.5（L1329–1387）、12.1–12.6（L1393–1462）、14.1–14.3（L1524–1548） |
| `docs/revisions/PaperProof_2.3_PDR_Addendum_01.md` | **受控增量修订（已生效）**，L7 声明只增补运行环境/持久化基础设施/G1/G6 | R1（Python 3.11.9/.venv，L14）、R3（默认库路径，L16）、R8（`busy_timeout`、写事务 3 次尝试与退避、`SQLITE_BUSY` 重试，L21）、R11（`renumber_guard`）、R12/R13（迁移） |
| `docs/decisions/ADR-008-010-runtime-database.md` | **已确认**（L3“用户于阶段一 A 决策确认 D8/D9/D10”） | D8 运行时基线、D9 数据库路径与目录、D10 事务与锁 |
| `docs/decisions/ADR-011`~`ADR-015` | 已批准 | G1/G6、迁移 2.2→2.3、阶段二语义冻结 |
| `database/schema.sql`（SCHEMA_VERSION=2302） | 实际结构 | `"references"` L111–140、`reference_confirmations` L401–434、`projects.is_demo` L17–18 |
| `docs/revisions/PaperProof_2.3_PDR_Addendum_02.DRAFT.md` | 草案，**未生效** | 仅在第 2.2/4.1 节出现“内容指纹 + 追加式历史事件”的思路；**不**覆盖内容确认审计 |
| `docs/decisions/ADR-016-*.DRAFT.md`、`ADR-017-pytest-real-db-guard.DRAFT.md`、`ADR-017-persistent-identity-baseline.DRAFT.md`、`ADR-018-*.DRAFT.md` | 草案，**未生效** | 未引用问题表示、测试进程保护、数据库身份基线、发布门禁 |

**D8/D9/D10 的实际出处**：不在冻结 PDR 正文，而在 Addendum-01（L4 关联决策声明）与 ADR-008-010（已批准）。本轮只把“D10 写事务 `BEGIN IMMEDIATE` / 单写者串行 / 外部 I/O 禁止在事务内”作为设计依据。
**G1/G6**：PDR 12.6（L1454/L1459）；**O10**：**冻结 PDR 全文检索无 “O10” 字样**，仅出现在 `ADR-018-o10-release-gate-hard-criteria.DRAFT.md` 与 `docs/review/o10-*.md` 评审材料中 → 归入 **[材料不足暂无法确认]**，本文件不据其做任何结论。

### 2.2 逐项兼容性结论

| 决策 | 结论 | 依据（文件 / 条款 / 要点） | 影响 |
| --- | --- | --- | --- |
| Q1 A′ | **混合：部分支持 + 部分冲突 + 空白** | ① 5.2（L242–247）要求保留 `raw_text`、`confirmed_text`、`origin`、`edited_fields` 并能区分人工/自动 → **[已有规范明确支持]**；② 8.5（L856）把 `edited_fields` 用途写作“JSON：被修改字段名”，当前实现已存 `fields/at/role/previous/change_count/confirmed`，再加 `confirmations` 数组属**超出用途列字面范围** → **[与已有规范冲突]**（字面）/ **[规范存在歧义]**（用途列未定义为容器）；③ 11.x/8.13 只定义“机器结论确认”的历史 → 内容确认历史 **[规范空白]**；④ 8.15（L1123–1127）审计表清单不含 `"references"`，A′ 因此**不能**宣称 DB 级不可变 → 与 Q1 的自我定位一致，**[已有规范明确支持]**（“不得称为审计级”这一限制有规范支撑）；⑤ 14.1（L1529–1534）Demo 重置归档清单只含 4 张审计表，A′ 历史在 `references` 行内、重置时随行删除且**不进入归档** → **[与已有规范冲突]**（归档完整性） |
| Q2 理由 | **[规范空白]** | 5.2 未要求理由；11.4（L1370–1375）“≥10 字符”只约束 D7 `confirm_reference(reason)`，不可外推到内容确认（外推即改变 D7 语义） | 需 Addendum 明确定义理由枚举与“不代表验证” |
| Q3 指纹 | **[规范空白]** | PDR 无任何指纹规范；Addendum-02 草案有“内容指纹”提法但未生效 | 需 Addendum 定义 `fp1`；`fp1` 与 v0 并存 |
| Q4 自动重跑 | **支持 + 歧义 + 当前实现不一致** | 5.2（L248）“元数据编辑…**须重跑**相应元数据核验”→ **[已有规范明确支持]**；5.5（L341–343）实时优先、失败读缓存 → 支持自动单源；D10/Addendum-01 R8 与 `db.assert_no_external_io` 禁止事务内外部 I/O → 自动核验**必须**在提交后执行，与 Q4 顺序一致；“自动/手动”未写明 → **[规范存在歧义]**；当前代码只置 `unverified` 等手动 → **[实现与规范不一致]** | 设计见 §7 |
| Q5 合并 | **支持 + 局部空白 + 当前实现不一致** | 12.3（L1414–1424）：DOI 强键、同 DOI 取字段更完整、冲突记 `diff_json`、单源失败不阻断 → **[已有规范明确支持]**；字段级优先级与“更完整”的判定未定义 → **[规范存在歧义]**；“不设全局赢家”与 12.3 一致；**当前实现**在“双方 DOI 都存在且不同”时判 `inconsistent`，而 12.1-7（L1401）“DOI 不同但标题、作者高度相似 → `needs_review`” → **[实现与规范不一致]** | 设计见 §8；冲突修复纳入 Q5 实施项 |
| Q6 批量 | **[规范存在歧义]** | 12.4（L1426–1438）只给完成判定，未给阶段优先级；不实施不构成冲突 | 记录为“当前不实施” |
| Q7 作者匹配 | **支持 + 歧义** | 12.1-3/4/5/10（L1397–1404）：“作者明确冲突不能被标题相似度抵消”“作者缺失不能 matched”“字段不足不得放宽” → 收紧方向 **[已有规范明确支持]**；“明确冲突”的判定粒度未定义 → **[规范存在歧义]**；“不得仅凭一个作者差异判整篇 inconsistent”需通过区分“明确不同作者/信息不足”落实，属对 12.1-3 的实现细化，不改变冻结规则 | 设计见 §6 |
| Q8 Demo | **支持 + 空白** | 8.16（L1131–1135）与 14.1–14.3（L1524–1548）：重置只作用于 `is_demo=1`，真实项目不受影响 → **[已有规范明确支持]**；`is_demo` 语义在 `schema.sql` L17–18 与 PDR 8.16 一致；11.5（L1379–1387）的 `actor_mode`/label 只约束 `reference_confirmations` → 内容确认的 Demo 标识 **[规范空白]** | A′ 事件需自带 Demo 快照；归档缺口见 Q1⑤ |

### 2.3 与四条结论的对应

- **已有规范明确支持**：Q1 的“保留 raw/confirmed/edit_fields、区分人工与自动”与“A′ 非审计表”定位；Q4 的“须重跑”与“外部 I/O 必须在事务外”；Q5 的 DOI 强键/不设全局赢家/保留原始记录；Q7 的“不得放宽、作者缺失不得 matched”；Q8 的 demo 隔离与真实项目不受影响。
- **与已有规范冲突**：Q1 的 `edited_fields` 用途列字面 + Demo 归档完整性；Q5 的现行 DOI 不同判 `inconsistent` 与 12.1-7；Q4 的当前实现未重跑。
- **规范空白**：Q1 内容确认历史载体、Q2 理由、Q3 指纹、Q8 Demo 确认标识、字段级合并细则。
- **材料不足暂无法确认**：O10（冻结 PDR 无该标识，仅草案/评审材料）；ADR-016/017/018 草案未批准，未作规范依据。

---

## 3. 冲突与规范空白提案

| # | 具体问题 | 对当前实现/后续实施的影响 | 最小必要修订（草案，待批） | 审批前禁止事项 |
| --- | --- | --- | --- | --- |
| C-1 | PDR 8.5 把 `edited_fields` 用途写作“JSON：被修改字段名”，而现状已经承载 `at/role/previous/change_count/confirmed`，A′ 还要承载 `confirmations` 数组 | 不澄清则 A′ 属“扩展未定义用途”；评审可据此判定超范围 | **Addendum-03（新增草案）**：把 `edited_fields` 定义为“可扩展 JSON 容器”，列明允许的顶层键、版本键 `schema_version`、写入者边界与禁止行为 | 在 Addendum-03 获批前，不把 `confirmations` 写成“规范要求的审计结构”；只作为过渡实现 |
| C-2 | Demo 重置（14.1）归档清单不含 `references.edited_fields` 内的确认历史 | 演示项目重置后，A′ 确认历史随行消失且无归档，与“审计记录先归档后删除”的流程不一致 | **Addendum-03**：把“内容确认历史（A′ 形态）”列入 Demo 归档采集范围，或明确声明“A′ 历史不属审计归档范围”（二选一） | 未定前不得宣称 Demo 重置满足“审计归档完整性” |
| C-3 | 内容确认事件与 D7 的 `reference_confirmations` 同名概念（“确认”）易混 | 误用会导致 `human_review_status` 投影与 D7 验收条款被污染 | **ADR-019（新增草案）**：明确“内容确认（content confirmation）”与“机器结论确认（status confirmation）”是两条互不写入的事件流；术语表 + 禁止互写 | 禁止任何代码写 `reference_confirmations` 或 `human_review_status` 来表达内容确认 |
| C-4 | 12.3 只说“取字段更完整者”，未定义字段优先级、无 DOI 软键细节、不同来源作者列表如何呈现 | 合并实现无统一口径，易出现“静默覆盖” | **Addendum-03**：字段优先级、软键归一化、冲突记录结构与“合并建议值 vs 人工确认值”的展示规则（详见 §8） | 未定前，合并逻辑不得自动替换用户已确认字段 |
| C-5 | 12.1-7（DOI 不同 + 标题/作者高度相似 → `needs_review`）与现行实现（判 `inconsistent`）不一致 | 会给出过强结论，且与 Q5“DOI 冲突必须人工复核”冲突 | **不必改 PDR**；按 12.1-7 修正实现即可（属 **[实现与规范不一致]**） | 修正前不得以“已按 12.1 实现”对外表述 |
| C-6 | 作者“明确冲突”无判定粒度，现行“共享 ≥3 字符”过宽（同姓即匹配） | 会产出错误 `matched`（Q7 明令禁止） | **Addendum-03** 增补“明确冲突/信息不足/明确同一人”的判定表（§6） | 未获批前不得把新规则写成“PDR 要求” |
| C-7 | 5.2“须重跑”未说明自动/手动、失败处理、单源还是双源 | 影响 Q4 实现与 G2 门禁 | **Addendum-03**：写明“保存提交后自动单源核验一次；失败不回滚保存；失败仅写 `error` 记录” | 未获批前不实现自动重跑（只做设计） |
| C-8 | 中文短标题/无 DOI 的“信息不足”与 G2（每条至少一次 `success`）冲突 | 报告门禁可能在合法输入上永远不满足 | **需负责人裁决**：G2 是否接受“信息不足”作为等价完成态（若接受，需 Addendum-03 定义） | 未裁决前不得放宽 G2，也不得伪造 `success` |

---

## 4. A′ 数据结构与事务设计

### 4.1 `edited_fields` 顶层结构（A′，`schema_version = 1`）

```json
{
  "schema_version": 1,
  "fields": ["title", "venue"],
  "at": "2026-12-20T07:10:00.000Z",
  "role": "student",
  "previous": {"title": "Deep learning", "venue": "Nature, ."},
  "change_count": 3,
  "confirmed": {"at": "…", "role": "student", "fingerprint": "fp1:…", "event_id": "…"},
  "confirmations": [
    {
      "event_id": "6f1c…",
      "seq": 1,
      "at": "2026-12-20T07:12:00.000Z",
      "actor_role": "student",
      "actor_mode": "demo",
      "actor_label": "演示学生",
      "is_demo_project": true,
      "reason_code": "manual_correction",
      "reason_note": null,
      "confirmed_fields": ["title", "authors", "year", "venue", "doi", "confirmed_text"],
      "snapshot": {
        "confirmed_text": "LeCun Y, Bengio Y, Hinton G. Deep learning. Nature, 2015.",
        "title": "Deep learning",
        "authors": "LeCun Y, Bengio Y, Hinton G",
        "venue": "Nature",
        "year": 2015,
        "doi": "10.1038/nature14539"
      },
      "fingerprint": "fp1:5df1dfcfbbfb439d954cc892f205be8c6605c47991e2505040146e11cef9cffe",
      "fingerprint_version": 1,
      "fingerprint_input": "{\"authors\":[\"LeCun Y\",\"Bengio Y\",\"Hinton G\"],…}",
      "previous_event_id": null
    }
  ],
  "confirmations_meta": {
    "count": 1,
    "last_event_id": "6f1c…",
    "last_fingerprint": "fp1:5df1…",
    "last_confirmed_at": "2026-12-20T07:12:00.000Z"
  }
}
```

保留 `confirmed`（单值投影）以兼容现有读取方；它必须**始终等于** `confirmations` 最后一项的投影（`at/role/fingerprint/event_id`），由 Service 在同一事务内一并写入。

事件字段与类型：

| 字段 | 类型 | 必需 | 规则 |
| --- | --- | --- | --- |
| `event_id` | string（UUID4 hex） | 是 | 全局唯一；不可复用；用于 `previous_event_id` 链接与页面定位 |
| `seq` | int | 是 | 同一文献内单调递增（`last.seq + 1`）；用于稳定排序，不依赖时间字符串 |
| `at` | string（UTC `…Z`，毫秒） | 是 | 由服务端生成，禁止取自前端 |
| `actor_role` | `student` / `teacher` | 是 | 与 `edited_fields.role` 一致；做白名单校验（越界即拒绝） |
| `actor_mode` | `demo` / `authenticated` | 是 | 当前仅 `demo`（无认证）；取自服务端配置，不由前端传入 |
| `actor_label` | string | 是 | 演示态固定含“演示”；**不得**写入虚构真实姓名/学号 |
| `is_demo_project` | bool | 是 | 事件时点 `projects.is_demo` 快照（项目标记变更不影响历史解释） |
| `reason_code` | 枚举 / null | 否 | `manual_correction` / `metadata_verified` / `source_document_checked` / `other` |
| `reason_note` | string / null | 否 | 仅 `other` 时可填；长度上限 200 字符；截断必须报错而非静默 |
| `confirmed_fields` | string[] | 是 | 本次确认覆盖的字段集合（六项子集，非空） |
| `snapshot` | object | 是 | 六字段的**原值快照**（存储值，不做规范化） |
| `fingerprint` | string | 是 | `fp1:<64 hex>`（§5） |
| `fingerprint_version` | int | 是 | 1 |
| `fingerprint_input` | string | 是 | 规范化后的确定性 JSON 字符串（即被哈希的字节来源）；上限 4 KB |
| `previous_event_id` | string / null | 是 | 上一事件 id；首条为 `null` |

### 4.2 写入边界与不变量

1. **唯一写入口**：只有 `reference_edit_service.confirm_reference` 能追加事件；`save_reference_fields` 只能**原样保留** `confirmations` 与 `confirmations_meta`，不得重建。
2. **追加不修改**：既有事件对象禁止改动任何键值；只在数组尾部追加。
3. **普通编辑不删除历史**：保存路径必须显式 `payload["confirmations"] = previous.get("confirmations", [])`，并在写回前断言长度未变。
4. **投影一致**：`confirmed` 与 `confirmations[-1]` 必须同时更新；否则视为实现缺陷。
5. **上限**：单文献 200 个事件或 `edited_fields` 总长 256 KB（先到者）→ 拒绝追加并提示“请先归档”，**不得**截断旧事件。
6. **定位声明**：A′ 是**应用层追加保护**；数据库层未阻止 `UPDATE "references"` 改写该列，因此**不得**在界面、报告或文档中称其为“不可变审计记录”。

### 4.3 并发追加（沿用现有事务）

- 写路径：`db.write_transaction`（`BEGIN IMMEDIATE`，单写者串行，Addendum-01 R8）。
- 事务内顺序：`SELECT` 当前行 → 校验归属/软删/`expected_updated_at` → 解析历史 → 追加事件 → `UPDATE … WHERE id=? AND deleted_at IS NULL AND updated_at=?` → `rowcount == 1` 才提交。
- 两个并发确认：第二个写者会等待第一个提交；其 `UPDATE … AND updated_at = 旧值` 命中 0 行 → 抛 `ReferenceStateStaleError`，**不会**覆盖第一个事件。服务层**不自动重试**（避免重复事件），由页面提示“已被其他操作修改，请刷新后重试”。
- 确认与编辑并发：同一机制；编辑同样必须在事务内读取-合并-写回。

### 4.4 异常数据处理（强约束）

| 情况 | 要求行为 |
| --- | --- |
| `edited_fields` 为空/NULL | 视为“无历史”，可正常追加 |
| JSON 解析失败 | 抛 `ReferenceHistoryCorruptedError`；**拒绝**任何写入；页面显示“确认历史损坏，已阻止写入”；禁止自动重建或清空 |
| `confirmations` 不是数组 | 同上 |
| 某事件缺 `event_id`/`fingerprint` | 同上（只读展示时标记 `invalid`，但不写回） |
| `fingerprint_input` 与 `fingerprint` 不匹配 | 只读展示标记 `tampered`；不影响当前状态计算，但页面必须显式提示 |
| 事件 `seq` 重复/乱序 | 按 `seq` 排序时若发现重复 → 视为损坏，禁止追加 |
| 历史超上限 | 拒绝追加并提示归档；不删除 |

> 现状差异：`reference_edit_service._parse_json`（L41–48）当前对坏 JSON **静默返回 `{}`**，一旦按 A′ 使用即会造成“历史被清空”。这是 A′ 实施的**前置修复项**（本轮不改）。

### 4.5 历史读取与展示

- `list_references` 增加 `confirmation_history`（按 `seq` 升序），并派生每条状态：`current`（指纹等于当前内容）/`superseded`（内容已变）/`invalid`（自校验失败）。
- 页面新增“确认历史”折叠区，列：时间（UTC）/角色/身份模式/理由/确认字段/指纹前 8 位/状态；旁注“应用层保留，非数据库级不可变”。
- 历史校验：用事件自带 `fingerprint_input` 重算 SHA-256，与 `fingerprint` 比对；**不**用当前行内容反推历史。

---

## 5. fp1 指纹规范提案（只设计，未实现）

### 5.1 参与字段与规范化

| 字段 | 规范化 | 缺失处理 |
| --- | --- | --- |
| `confirmed_text` | `NFKC` → `strip` → 连续空白折叠为单空格 | `None`/空串/纯空白 → `null` |
| `title` | 同上 | 同上 |
| `authors` | 先按 `[,;，；、]` 或 `" and "` 切分 → 每段做同上规范化 → 丢弃空段 → **保持原顺序、不去重** | 无作者 → `[]`（不是 `null`） |
| `venue` | 同 `confirmed_text` | `null` |
| `year` | 转 `int`；越界（<1000 或 >2100）不在此层拒绝（由编辑校验负责），但要保证同值同指纹 | `null` |
| `doi` | `NFKC` → 去 `https?://(dx.)?doi.org/` 与 `doi:` 前缀 → 匹配 `10.\d{4,9}/\S+` → 去尾 `.,;:` → **小写** | `null` |

**NFKC 使用位置**：仅用于上述六个值；**不**用于 `raw_text`（不参与）、**不**用于作者匹配（作者匹配用 NFKD 去变音，见 §6）。

**None / 缺失 / 空串**：三者统一为 `null`。存储层允许存在 `""` 的历史数据，读取时按规范折叠，不得因此生成不同指纹。

**作者顺序**：顺序敏感（`["LeCun Y","Bengio Y"]` ≠ `["Bengio Y","LeCun Y"]`）。顺序变化视为内容变化，不视为“同一确认”。

### 5.2 序列化与哈希

```
payload = {
  "authors": [...],          # string[]
  "confirmed_text": str|null,
  "doi": str|null,
  "title": str|null,
  "venue": str|null,
  "year": int|null
}
canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
bytes_ = canonical.encode("utf-8")
digest = hashlib.sha256(bytes_).hexdigest()
fingerprint = "fp1:" + digest
```

- 键固定为六个，缺失键等同于 `null`，但实现必须**显式写出所有键**（不允许省略）。
- 禁止浮点、禁止 `NaN`、禁止本地化数字格式。
- 事件内保存 `fingerprint_input = canonical`，使历史校验只依赖字符串哈希。

### 5.3 确定性示例（本机 Python 3.11.9 实算，可复现）

| 例 | 输入差异 | `fp1` | 说明 |
| --- | --- | --- | --- |
| E1 基准 | `title="Deep learning"`, `authors="LeCun Y, Bengio Y, Hinton G"`, `year=2015`, `doi="10.1038/nature14539"`, `venue="Nature"` | `fp1:5df1dfcfbbfb439d954cc892f205be8c6605c47991e2505040146e11cef9cffe` | 基准 |
| E2 空白/精简空白 | `title="  Deep\u00a0learning  "`，作者间双空格 | 同 E1 | NFKC + 空白折叠生效 |
| E3 DOI 大小写/URL 前缀 | `doi="https://doi.org/10.1038/NATURE14539"` | 同 E1 | DOI 规范化生效 |
| E4 空值 | `venue=""`、`year=None`、`authors="  "`、`doi=None` | `fp1:ce5b496f6beb801922c76b77842cbbdc2b8fbb75786604f884216e4692dc46b1` | 空串/纯空白→null；作者→`[]` |
| E5 作者顺序 | `authors="Hinton G, Bengio Y, LeCun Y"` | `fp1:1c9145242fe30d4db425d2116f16fc51d844b2a923bcb7bcc838b591f57c226c` | 顺序敏感 |
| E6 全角逗号 | `authors="LeCun Y，Bengio Y，Hinton G"` | 同 E1 | NFKC 折叠全角逗号后再切分 |
| E7 变音符号 | `authors="Müller H"`、`title="Über Test"` | `fp1:b67cf9c7d0fdf4079dc12b2f90e63bed295f4e7fc0c78a80b37c5182418c30c7` | NFKC **不**合并变音；指纹按字面内容区分（有意设计） |
| E8 全角字母 | `title="Ｄｅｅｐ learning"` | 同 E1 | NFKC 生效 |

E1 的规范化输入原文（供独立实现比对）：

```
{"authors":["LeCun Y","Bengio Y","Hinton G"],"confirmed_text":"LeCun Y, Bengio Y, Hinton G. Deep learning. Nature, 2015.","doi":"10.1038/nature14539","title":"Deep learning","venue":"Nature","year":2015}
```

### 5.4 版本与旧指纹（v0）

- **v0（现行，`reference_edit_service.fingerprint` L51–63）**：`sha256(json.dumps({confirmed_text,title,authors,venue,year,doi}, ensure_ascii=False, sort_keys=True))`，前缀 `"sha256:"`；无规范化、作者为整串。
- v0 验证器必须**永久保留**：读取到 `"sha256:"` 前缀 → 用 v0 规则重算比对；读取到 `fp1:` → 用 §5.2。
- 同一内容的 v0 与 fp1 不同（示例 E1：v0 = `sha256:31f40357834203c9fb2907c23706acf789b7bbc5961b6fd40ce76cde5398cb2d`）→ **禁止**用 fp1 重算判定旧确认是否过期；旧事件只能“按 v0 判定 + 提示可重新确认升级为 fp1”。
- 未来升级策略：`fp2` 需同时提供 `fp2` 与 `fp1` 验证器；`fingerprint_version` 与 `fingerprint_input` 双写；禁止批量重算改写历史。

### 5.5 快照与指纹的对应

- `snapshot` 存“原值”，`fingerprint_input` 存“规范化后参与哈希的字符串”，`fingerprint` 存结果。
- 三者关系必须满足：`sha256(fingerprint_input) == fingerprint[4:]`，且 `snapshot` 按当前版本规则可重建出 `fingerprint_input`（可校验，不强制每次读时重算）。
- 这样即使未来 `snapshot` 的某个字段语义变化，历史仍可按 `fingerprint_input` 独立验证。

### 5.6 待确认项

| 项 | 原因 | 建议默认 |
| --- | --- | --- |
| `title_raw/title_main/title_sub` 是否纳入 | 目前不可编辑；纳入会使所有旧确认立即过期 | 暂不纳入，纳入需 `fp2` |
| `authors` 快照是整串还是数组 | 当前存储为整串（`TEXT`）；数组更利于规范化 | 事件内 `snapshot.authors` 用整串（与原值一致），`fingerprint_input.authors` 用数组 |
| 历史 `""` 与 `null` 混用是否清洗 | 清洗会改变原值 | **不清洗**，只在指纹层折叠 |

---

## 6. 作者匹配修正规则（设计，未实现）

### 6.1 姓名规范化（与指纹不同）

```
normalize_person(s):
  s = unicodedata.normalize("NFKD", s)         # 拆变音
  s = "".join(ch for ch in s if not unicodedata.combining(ch))
  s = s.casefold()
  s = 标点 → 空格；连续空白折叠；strip
tokens = s.split(" ")
虚词集 = {de, la, van, der, von, da, di, del, bin, al, el}
```

- **不用** NFKC（指纹用 NFKC，姓名匹配用 NFKD；两者分工必须在文档中固定）。
- 中文/日文姓名：不做姓/名拆分（无可靠规则），整名比较；长度 ≤2 的名字标记为“信息不足风险”。

### 6.2 单个作者对的判定（四值）

| 判定 | 条件 |
| --- | --- |
| `same_strong` | 规范化后整名相同；**或**姓相同且名首 token 相同；**或**姓相同且名首字母相同 |
| `same_weak` | 仅姓相同（名不同/缺失）；**或**仅名相同而姓不同 |
| `unknown` | 任一侧为单 token 且长度 ≤2（如 `Li`）；任一侧为空；仅剩虚词；两侧脚本不同且无公共 token |
| `different` | 两侧均可解析出姓，且规范化后姓不同（且不存在 `same_strong` 条件） |

虚词不作为“姓”；`van der Waals` 的姓 = `waals`，`van der Berg` 的姓 = `berg` → `different`。

### 6.3 列表级聚合与状态判定

聚合：`strong = 存在 same_strong`；`weak = 无 strong 且存在 same_weak`；`unknown_only = 无 strong/weak 且存在 unknown`；`disjoint = 全部对均为 different`。

| 证据 | 允许的最高状态 | 理由 |
| --- | --- | --- |
| `strong` + 标题精确 + 年份一致 | `matched`（无 DOI 时亦成立）；有 DOI 时还要求 DOI 相同或候选无 DOI | 有姓名级证据，不再依赖短片段 |
| `strong` 但年份冲突 | `needs_review` | 12.1-5 只禁止“缺失判 matched”，冲突应保留信息（Q5） |
| `weak`（仅姓氏） | **最高 `needs_review`** | Q7：禁止仅凭常见姓氏/短片段判匹配 |
| `unknown_only`（单字姓名/信息不全） | `needs_review` | Q7：信息不完整优先人工复核；12.1-4 作者缺失不得 matched |
| `disjoint`（全部为 different） | `inconsistent`，冲突字段记“作者” | Q7：明确不同作者才判冲突 |
| 多作者中 1 个 `different`，其余 `strong` | `matched` 或 `needs_review`（取决于其他字段），**不得**因单个差异判 `inconsistent` | Q7 明确要求 |
| 多作者中 1 个 `different` 且无 `strong/weak` | `needs_review`（不是 `inconsistent`） | 单点差异不足以判整篇冲突 |

DOI 规则同时修正：双方 DOI 均存在且不同 → `needs_review`（12.1-7），**不再** `inconsistent`；年份冲突 + 标题精确 → `needs_review` 并记录冲突；`not_found` 仍只在 `query_status='success'` 时产生。

### 6.4 对抗样本（预期结果 = 本设计；实际结果 = 现行实现，供对照）

| # | 引用作者 | 候选作者 | 设计预期 | 现行实现实际 | 说明 |
| --- | --- | --- | --- | --- | --- |
| ① | `John Smith` | `Jane Smith` | `needs_review`（weak，不足以 matched） | **`matched` 0.9**（错误） | 姓氏相同不能作匹配证据 |
| ② | `Müller H` | `Muller H` | `same_strong` → 可 `matched` | **`inconsistent`**（错误） | NFKD 去变音必须生效 |
| ③ | `Li` | `Li Wei` | `needs_review`（unknown，单字姓名） | **`inconsistent`**（错误） | 信息不足不得判冲突 |
| ④ | `Yann LeCun` | `LeCun Y` | `same_strong` → 可 `matched` | `matched`（正确） | 顺序差异不影响身份 |
| ⑤ | 3 人全相同但顺序逆序 | 3 人 | `matched` | `matched`（正确） | 顺序不影响身份 |
| ⑥ | `LeCun Y, Bengio Y, Hinton G` | 仅 `Andrew Ng` | `disjoint` → `inconsistent` | `inconsistent`（正确） | 全部不同才是明确冲突 |
| ⑦ | 3 人 | 其中 1 人不同、2 人 `strong` | 不判 `inconsistent` | 现行为 `matched`（结果可接受但缺“部分差异”记录） | 需记录差异，不得整篇冲突 |
| ⑧ | `Johannes van der Waals` | `Jan van der Berg` | `different`（姓 waals/berg） | **`matched`** 风险（虚词 `van/der` 被当片段） | 虚词不得参与比较 |
| ⑨ | `Alexander Smith` | `Alexandra Smith` | `needs_review`（仅姓相同，名不同） | **`matched`** 风险 | 同姓不同名不得匹配 |
| ⑩ | `Smith J Jr` | `Smith J` | `same_strong` | `matched`（正确） | 后缀不影响 |
| ⑪ | `LECUN Y` | `Yann LeCun` | `same_strong` | `matched`（正确） | casefold |
| ⑫ | 空作者（本地缺失） | 任意 | 不得 `matched`；`needs_review` | 行为正确（`matched` 不下发） | 12.1-4 |
| ⑬ | `Jean-Pierre Dupont` | `Dupont Jean Pierre` | `same_strong` | `matched`（正确） | 连字符切分 |
| ⑭ | 中文 `张三` | `张四` | `different` → `inconsistent` | `inconsistent`（正确） | 中文整名比较 |

**风险控制**：姓氏命中率高的中文/常见姓（张、王、李、Smith、Lee）一律只给 `same_weak`；只有当“姓 + 名”同时可比时才 `same_strong`；任何 `unknown` 不得参与“匹配成功”的论证。

---

## 7. 编辑后自动重跑设计（最小方案，无任务队列）

### 7.1 时序与事务边界

```
[UI] 保存按钮
  → reference_edit_service.save_reference_fields()          # 单个 write_transaction
      ├ 校验 + 写入字段 + 追加/保留确认历史
      ├ match_status='unverified'；清空 confidence/diff_json/source_*/query_time
      └ recompute_reference_list_sync()
  → 事务提交（外部 I/O 仍未发生）
  → reference_edit_service.save_and_reverify()（新增薄封装，不在核验服务内）
      ├ 调用 verification_service.verify_reference(ref_id, source_name="Crossref")
      └ 返回 (edit_result, verify_result)
  → [UI] 展示“已保存 + 核验状态/失败原因”
```

- 旧结果失效**必须**与编辑在同一事务（现已如此），保证“要么都生效，要么都不生效”。
- 自动核验**必须**在提交后调用：`verification_service` 内部已有 `db.assert_no_external_io("metadata_verification")`（现实现），事务内调用会抛错。
- 触发入口唯一性：只允许 `save_and_reverify` 被 UI 调用；`verify_reference` 仍可被“手动执行核验”按钮单独调用（同一函数，不复制逻辑）。

### 7.2 各结果处理

| 结果 | `references` 写入 | 页面 | 是否回滚编辑 |
| --- | --- | --- | --- |
| 成功且 `matched` / `needs_review` / `inconsistent` | 正常写聚合结论 | 显示状态 + 来源 + 查询时间 | 否 |
| 成功但零候选 | `not_found`（仅在 `query_status='success'`） | “未找到记录”，禁止表述“文献不存在” | 否 |
| 信息不足（无 DOI 且标题 <8 字符） | 不写记录、不下发 `not_found` | “信息不足，无法自动核验” | 否 |
| 网络异常/超时/429/5xx（重试耗尽） | 仅追加 `query_status=error` 记录；`match_status` 保持 `unverified` | 并列“已保存 + 本次失败原因 + 重试按钮” | 否 |
| 自动核验期间页面刷新/中断 | 无第三次写入，库内保持 `unverified` + `query_time=NULL` | 下次进入显示“待核验”，可手动重试 | 否 |

### 7.3 “待重新核验”无 Schema 表达的最小方案

- 现有字段可表达：`match_status='unverified'` + `source_type/source_name/query_time` 均为 `NULL` → 即“当前内容没有有效核验结果”。
- 区分“从未核验”与“编辑后失效”：查 `verification_records` 是否存在该 `reference_id` 的历史记录（只读派生，无需改 Schema）。
- 限制（必须写入文档与界面）：无法记录“失效原因/失效时间”；如需该能力，需 D2 或新列（本轮不做）。

---

## 8. 跨来源字段级合并设计（只设计）

### 8.1 单字段规则

| 字段 | 规则 | 冲突处理 |
| --- | --- | --- |
| `doi` | 规范化（小写、去前缀）；两源一致 → 采用；仅一源有 → 采用并标注来源 | **两源均存在且不同 → `needs_review`**，两侧值都保留，禁止自动选一个 |
| `title` | 归一化（NFKC/小写/去标点/折叠空白）后比较；完全相同 → 采用；仅一源有 → 采用 | 不同 → 保留本地值 + `conflicts[title]`，展示两源原文；不静默覆盖 |
| `authors` | **不合并列表**：保留 `authors_by_source`，展示“各来源作者列表”；`merged.authors` 仅当两源完全相同才给值 | 不同 → 标记差异，不裁掉任何一方 |
| `year` | 相同 → 采用；仅一源有 → 采用 | 不同 → 保留本地值 + 冲突信息 + `needs_review` |
| `venue` | 本地为空且仅一源有 → 采用；本地非空且不同 → 保留本地 | 不同 → 记录冲突，不覆盖 |

### 8.2 三层值的区分

| 层 | 载体 | 展示 |
| --- | --- | --- |
| 来源值 | `verification_records.candidates_json`（每源一条记录） | 候选表按来源分组 |
| 合并建议值 | 服务层派生 `merged`（不写 `references` 主字段） | 标注“合并建议（未采用）” |
| 人工确认值 | `references.confirmed_text/title/authors/year/venue/doi` | 标注“已确认值（优先展示）” |

规则：合并建议值**永不**自动写入人工确认字段；只有用户显式编辑/确认才改变主字段。

### 8.3 可追溯与保留

```json
"diff_json": {
  "conflicts": [{"field": "year", "local": 2015, "external": 2016, "source": "Crossref"}],
  "merged": {
    "title": {"value": "Deep learning", "source": "Crossref", "record_ids": [12, 19]},
    "authors": {"by_source": {"Crossref": ["LeCun Y"], "OpenAlex": ["Yann LeCun"]}, "source": null},
    "year": {"value": null, "conflict": true, "values": {"Crossref": 2015, "OpenAlex": 2016}}
  },
  "merged_from": ["Crossref", "OpenAlex"]
}
```

- 每个字段都能回溯到 `verification_records.id`；原始记录**只增不删**。
- 无全局赢家：`merged` 是“字段级建议”，不是“来源胜出”。
- 人工确认后再次核验：`merged` 重新计算，但**不覆盖**已确认字段；若合并建议与确认值不同，仅提示“与已确认值不一致”。

---

## 9. 实施顺序（依赖明确）

| 阶段 | 内容 | 前置依赖 | 产出 |
| --- | --- | --- | --- |
| S0 规范提案与审批 | Addendum-03（C-1/C-2/C-4/C-6/C-7）、ADR-019（C-3）、Q7/C-8 裁决 | 负责人批准 | 批准后的规范文本 |
| S1 作者匹配修复 | §6 规则 + 14 条对抗测试 | S0 中 C-6/Q7 批准 | 误匹配/误冲突修复；`needs_review` 上升需接受 |
| S2 A′ 确认历史 | §4 结构 + 唯一入口 + 并发 + 损坏保护 + 页面历史 | S0 中 C-1 批准 | 应用层追加历史；界面标注“非 DB 级不可变” |
| S3 fp1 实现 | §5 规范 + v0 兼容 + 示例用例 | S0 中 Q3 细节批准（本文件即提案） | 指纹版本化；旧确认仍可验证 |
| S4 编辑后自动重跑 | §7 时序 | S0 中 C-7 批准；S3 完成（核验基于确认内容） | 保存后自动单源核验 |
| S5 字段级合并 | §8 规则 | S0 中 C-4 批准；S4 完成（双源触发路径稳定） | 合并建议 + 冲突展示 |
| S6 回归与验收 | 全量 pytest + 可靠性复测 + 文档一致性 | S1–S5 | 0.4 验收报告 |

依赖调整说明：作者匹配（S1）先于 A′/fp1，因为它只影响核验结论，不依赖确认历史；A′（S2）先于 fp1（S3）实施可以，但**fp1 必须先于首次对外使用 A′ 历史**，否则历史指纹会在升级时全部失效——因此推荐 S2 与 S3 同一批次交付，或 S3 先落地。自动重跑（S4）依赖 fp1 完成，否则“确认后自动核验”的绑定关系无法自证。

---

## 10. 需审批的 ADR / Addendum 清单（只列，不创建）

| 文档 | 动作 | 必含内容 | 关联决策 |
| --- | --- | --- | --- |
| `docs/revisions/PaperProof_2.3_PDR_Addendum_03.DRAFT.md` | **新增草案** | `edited_fields` 可扩展容器定义（C-1）；Demo 归档范围（C-2）；字段级合并细则（C-4）；作者“明确冲突/信息不足”判定表（C-6）；5.2 自动重跑口径（C-7）；G2 与“信息不足”的关系（C-8） | Q1/Q4/Q5/Q7 |
| `docs/decisions/ADR-019-content-confirmation-audit.DRAFT.md` | **新增草案** | 内容确认 vs 机器结论确认的术语与边界（C-3）；A′ 过渡定位与限制；D2 目标态与迁移前置；指纹版本策略 | Q1/Q2/Q3/Q8 |
| `docs/decisions/ADR-020-schema-2400-content-confirmation.DRAFT.md` | **新增草案（仅 D2 获批后）** | 新表 DDL、触发器、FK RESTRICT、索引、迁移与回滚、备份要求 | Q1（D2） |
| `PaperProof_2.3_PDR.md` | **不改** | — | — |
| `Addendum-01`、`Addendum-02.DRAFT`、`ADR-016~018.DRAFT` | **不改** | — | — |

---

## 11. 未解决风险与待负责人裁决事项

| # | 风险/待裁决 | 影响 | 建议 |
| --- | --- | --- | --- |
| R1 | `edited_fields` 用途列字面冲突（C-1） | A′ 可能被判“超出规范” | 尽快批准 Addendum-03 |
| R2 | Demo 重置不归档 A′ 历史（C-2） | 演示项目确认历史不可回查 | 二选一：纳入归档 / 明确声明不属审计范围 |
| R3 | G2 与“信息不足”冲突（C-8） | 报告门禁可能永远不满足 | 裁决 G2 是否接受“信息不足”完成态 |
| R4 | 作者规则收紧后 `needs_review` 数量上升 | 用户体验与“自动核验率”下降 | 接受为正确性优先；页面解释原因 |
| R5 | v0 旧指纹无版本位 | 迁移期需按前缀识别 | 本设计已定：前缀即版本；不批量重算 |
| R6 | A′ 事件体积（快照 + 规范化串）上限 4 KB/事件、200 事件 | 极端情况拒绝确认 | 归档/新表 D2 解决 |
| R7 | `title_raw/title_main/title_sub` 未纳入指纹 | 若未来可编辑，需 `fp2` | 暂不纳入，写入 ADR-019 |
| R8 | 合并建议值与人工确认值的展示优先级 | 误覆盖风险 | 强制“人工确认值优先、合并建议只读” |
| R9 | 自动重跑失败时的用户感知 | 可能误以为核验成功 | 页面必须“已保存（核验失败）”双状态并列 |
| R10 | C-5（DOI 不同判 `inconsistent`）属现行实现缺陷 | 结论过强 | 纳入 S1 同批修复 |
| R11 | O10 无冻结规范依据 | 无法据此判断发布门禁 | 按 [材料不足暂无法确认] 处理，不据此设计 |

---

## 12. 本轮实际检查范围、未检查项目与执行结果

### 12.1 已实际读取（含字节数）

- `PaperProof_2.3_PDR.md`（93054 B）：§5.2、5.4、5.5、8.5、8.7、8.9、8.13、8.15、8.16、11.1–11.5、12.1–12.6、13.1–13.3、14.1–14.3
- `docs/revisions/PaperProof_2.3_PDR_Addendum_01.md`（41020 B）：头部与 R1–R13
- `docs/decisions/ADR-008-010-runtime-database.md`（状态行）
- `database/schema.sql`：`projects` L10–28、`"references"` L111–148、`reference_confirmations` L401–434
- `services/reference_edit_service.py`（L41–273）、`repositories/reference_repo.py`（L117–152）、`ui/views.py`（L1084、L1159–1212）、`services/verification_service.py`（L41–110、decide 分支）
- `parsers/normalization.py:117-129`（`extract_doi` 语义）
- 目录检索：`docs/**/*.md` 全量清单（确认草案与实际文件名）、`docs/reviews/` 目标文件不存在

### 12.2 未检查 / 未核实

- ADR-016/017/018 草案的完整条款（仅确认状态为草案、未作依据）
- `docs/revisions/PaperProof_2.3_PDR_Addendum_02-R3.DRAFT.md`、`ADR-016-R3-SUPPLEMENT.DRAFT.md`、`ADR-017-R3-SUPPLEMENT.DRAFT.md` 的细节
- O10 相关评审材料的内容（仅确认 PDR 无该标识）
- 迁移脚本与 `init_db.py` 的具体实现（本轮不涉迁移）
- 页面其余部分、测试文件内容（本轮不改测试）

### 12.3 执行结果与变更声明

- 代码：**未改**任何业务代码与测试；**未**新增 `.py`。
- Schema/迁移/真实库：**未改**；未连接真实库；未执行 checkpoint/WAL 操作。
- Git：只读检查；HEAD `de58486`；`git status --porcelain` 71 行（与上一轮一致）；暂存区 44 文件不变；未 stage/unstage/reset/clean/checkout。
- 真实库指纹：`2B1BFD59DBE4583FE6A61CAF8EC8500E3C1A87F57D32F083D758F7FEE37A4EFF`（188416 B，mtime 2026-12-13T13:39:36Z），与基线一致。
- 计算验证：仅在系统临时目录运行一个**纯计算**脚本（`%TEMP%\pp_review_035\fp1_examples.py`），不导入项目代码、不连库、不联网，用于生成 §5.3 的确定性示例；未写入仓库。
- 新增文件：仅本文件 `docs/reviews/PaperProof_decision_resolution.md`。
