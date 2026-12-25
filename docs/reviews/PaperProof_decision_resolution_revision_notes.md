# PaperProof 决策规范修订说明与实施准备（2026-12-20）

- 性质：设计文档修订说明 + 实施准备清单。**不含**代码实施
- 关联：`docs/reviews/PaperProof_decision_resolution.md`（下称 D0，决策记录）、`docs/revisions/PaperProof_2.3_PDR_Addendum_03.DRAFT.md`（下称 A3）、`docs/decisions/ADR-019-content-confirmation-audit.DRAFT.md`（下称 ADR-019）
- 未修改 D0 正文（决策记录作为历史留痕），差异全部记录在本文件

---

## 1. 与 D0 的差异（逐项）

| # | D0 原内容 | 本轮修订 | 原因 |
| --- | --- | --- | --- |
| 1 | 容器版本键名 `schema_version` | 改为 **`format_version`** | 避免与数据库 `user_version`/`SCHEMA_VERSION=2302` 混淆（A3 §1.3） |
| 2 | fp1 固定覆盖六个字段 | 改为**按 `confirmed_fields` 动态覆盖**；`snapshot` 与指纹范围一致 | 解决“未确认字段被描述为已确认”和 `title_*` 范围不一致（ADR-019 D-06.1） |
| 3 | fp1 canonical = `{六个字段}` | 改为 `{"fields":[…], "values":{…}}` | 范围进入哈希，范围不同即指纹不同，可独立重建 |
| 4 | Demo 重置仅提示“归档缺口” | 升级为归档清单 + 三阶段行为 + 4 条保证（A3 §2） | 闭环要求 |
| 5 | 作者规则只给判定思路 | 给四值判定 + 聚合 + 8 行状态矩阵 + 20 条样本（A3 §3） | 可判定、可测试 |
| 6 | DOI 冲突仅在“合并”章节提及 | 单列规则：双方 DOI 不同一律 `needs_review`，并给组合冲突与证据保留（A3 §5） | 12.1-7 明确化 |
| 7 | 自动重跑只给时序 | 增加两阶段边界、7 种结果、状态不足的最小方案、G2 待裁决（A3 §4） | 可实施 |
| 8 | 建议新增 ADR-019/020 与 Addendum-03 | 已产出 A3 与 ADR-019 草案；**不创建 ADR-020** | D2 未获批 |

---

## 2. A′ 事件字段审查结论（详见 ADR-019 D-03）

- **冗余但保留**：`seq` 与 `previous_event_id`（顺序 vs 链）、`actor_label` 与 `actor_mode`（D7 11.5 要求）、`fingerprint` 与 `fingerprint_version`（前缀即版本，保留以便显式校验）、`fingerprint_input` 与 `snapshot`（规范化值 vs 原值）。
- **语义重叠需固定优先级**：`confirmed` 投影与 `confirmations[-1]` 不一致时，以数组为准并标记 `projection_mismatch`，不静默改写。
- **缺失但有意不加**：`event_type`（仅一种事件）、`superseded_by`（可派生）。
- **边界**：指纹验证快照；`previous_event_id` 表达顺序与关联；二者不互替，且**不构成密码学意义的不可篡改审计链**。

---

## 3. 两项现行实现违规的修复方案（只出方案，不改代码）

### 3.1 违规一：DOI 冲突被判 `inconsistent`

**规范依据**：PDR 12.1-7（L1401）“DOI 不同但标题、作者高度相似 → `needs_review`”；Q5“DOI 冲突必须人工复核”。

**现状（代码事实）**：`services/verification_service.py`
- L198–199 计算 `doi_equal` / `doi_diff`；
- L248–257：`doi_equal` 分支中 `year_conflict or author_conflict → inconsistent 0.8`；
- L258–270：`title_exact` 分支中 `doi_diff → needs_review 0.6`（符合）；
- L271–272：`doi_diff and title_similar → needs_review`（符合）；
- **L273–274：`doi_diff`（标题既不精确也不高度相似）→ `inconsistent 0.7`** ← 违反 12.1-7 与 Q5。

**最小修改范围**：
1. `decide()` 中删除 L273–274 的 `inconsistent` 分支，改为 `needs_review`（置信度沿用 0.7 或统一 0.6，需在实现时固定并写测试）。
2. `doi_equal` 分支中的 `year_conflict or author_conflict → inconsistent` 需按 A3 §3.4/§5.2 拆分：`author_conflict` 仅在 `disjoint` 时允许 `inconsistent`；`year_conflict` 一律 `needs_review`（保留冲突字段）。
3. 不改函数签名、不改调用方、不重构聚合（`_aggregate_status` 的“来源冲突 → needs_review”保持）。

**回归测试**（新增，不改既有断言）：
- `test_doi_diff_is_needs_review_even_without_title_similarity`（L273 分支）；
- `test_doi_equal_with_year_conflict_is_needs_review`；
- `test_doi_equal_with_author_disjoint_is_inconsistent`；
- `test_doi_conflict_keeps_both_values_in_conflicts`（`diff_json` 含两侧 DOI）；
- 既有 `test_different_doi_*` 用例需核对是否符合新规则（若原断言为 `inconsistent`，需在报告中说明并按 12.1-7 修订 —— 属“原断言与冻结规范冲突”，不是放宽）。

**验收条件**：上述 4 条新测试通过；全量 pytest 无新增失败；页面在 DOI 冲突时显示“人工复核”而非“不一致”；`verification_records` 两条来源记录保留。

### 3.2 违规二：编辑后未自动重跑

**规范依据**：PDR 5.2（L248）“须重跑相应元数据核验”；Addendum-01 R8/D10（外部 I/O 不得在写事务内）。

**现状**：`save_reference_fields`（`reference_edit_service.py:195-206`）只把 `match_status` 置 `unverified` 并清空来源字段，UI 需手动点“执行核验”。

**最小修改范围**：
1. 新增薄封装 `save_and_reverify(...)`（同文件或 `services/` 内新函数），调用顺序：`save_reference_fields(...)` → 成功后 `verification_service.verify_reference(reference_id, source_name="Crossref", db_path=...)`。
2. `ui/views.py:1162-1192` 的保存分支改为调用该封装；两段结果分别展示（保存成功 + 核验状态/失败原因）。
3. 不改 `verification_service` 内部结构、不加队列、不改 Schema。
4. 阶段一（事务内）只做失效与保存；阶段二在事务提交后执行，依赖现有 `db.assert_no_external_io` 保证不被误放进事务。

**异常测试**（新增）：
- 网络失败：保存成功、`match_status` 保持 `unverified`、记录 `error`、页面显示双状态；
- 超时：同上；
- 零候选：`not_found` 且文案不含“不存在”；
- 信息不足：不发请求、无记录、提示“信息不足”；
- 保存成功但核验写库失败：页面显示“核验结果未保存”，不得显示核验成功；
- 提交后中断（用 monkeypatch 让核验抛 `KeyboardInterrupt` 模拟）：库内 `unverified` + `query_time IS NULL`，重新进入显示“待核验”。

**验收条件**：6 条异常测试通过；编辑成功不依赖网络（断网时编辑仍保存）；无幽灵 `matched`（`query_time` 为空时页面不得显示“已核验”）。

---

## 4. 实施准备与验收清单

| 阶段 | 交付物 | 前置批准 | 验收要点 |
| --- | --- | --- | --- |
| S0 | A3 + ADR-019 获批 | 负责人 | 无代码 |
| S1 作者判定 | 新判定函数 + 20 条对抗测试 | A3 §3 | ①–⑳ 全部符合预期；`needs_review` 上升需在报告说明 |
| S2 DOI 修复 | `decide()` 最小修改 + 4 条测试 | A3 §5 | 任何 DOI 冲突都不出现 `inconsistent`（除作者 disjoint） |
| S3 A′ 历史 | 容器读写 + 唯一入口 + 损坏拒绝 + 历史展示 | A3 §1、ADR-019 D-02~D-05 | legacy v0 不丢；并发无丢事件；损坏时拒绝写入 |
| S4 fp1 | 版本化指纹 + v0 兼容 + 示例用例 | ADR-019 D-06 | F1–F8/F10 可复现；旧确认不被判失效 |
| S5 自动重跑 | 封装 + UI + 6 条异常测试 | A3 §4 | 断网时编辑仍成功；无幽灵结论 |
| S6 字段级合并 | 合并建议（不写主字段）+ 冲突展示 | A3 §6 | 无全局赢家；每字段可追溯；原始记录保留 |
| S7 回归 | 全量 pytest + 可靠性复测 | S1–S6 | 0 失败；真实库不变 |

**依赖说明**：S4 必须先于或同批于 S3 对外交付，否则历史指纹升级即失效；S5 依赖 S4；S6 依赖 S5（双源触发路径稳定）。

---

## 5. 自检结论（对应任务要求 ①–⑩）

| # | 自检项 | 结论 |
| --- | --- | --- |
| ① | Addendum-03 是否真正解决 8.5 冲突 | **是**。§1 明确现状超范围，给出带 `format_version` 的容器、允许键、未知键保留、legacy 兼容矩阵、阻断条件，并声明批准前不得写新格式 |
| ② | Demo 归档/恢复/重置是否闭环 | **基本闭环，但实现未落地**：清单含 A′ 事件/修改记录/顺序/指纹/身份；三阶段与四条保证明确；现状仓库无重置与归档实现（仅 schema/tests），已在 §2.1 记录 |
| ③ | ADR-019 是否与 D7 严格隔离 | **是**。D-01 隔离表 + §3 六项检查全部为“否”；不写 `reference_confirmations`/`human_review_status` |
| ④ | fp1 是否覆盖本次确认全部字段 | **是**（D-06.1：范围 = `confirmed_fields`，snapshot 与 input 同范围；未纳入字段不得称已确认） |
| ⑤ | v0 是否兼容 | **是**（D-06.5：前缀分派、保留 v0 验证器、禁止用 fp1 重算旧指纹、无法验证标 `legacy_unverified`） |
| ⑥ | 作者规则是否避免“信息不足判匹配/冲突” | **是**（`weak/unknown` 最高 `needs_review`；`disjoint` 需可解析性+数量完整；单 token/不足 → unknown） |
| ⑦ | DOI 方案是否严守 12.1-7 | **是**（双方 DOI 不同一律 `needs_review`，仅作者 disjoint 可 `inconsistent`；保留双侧值与记录） |
| ⑧ | 自动重跑是否严守 5.2 与 R8 | **是**（两阶段；阶段一事务内失效；阶段二事务外；失败不回滚；无队列/无 Schema） |
| ⑨ | 是否把待批提案写成已生效规范 | **否**。A3/ADR-019 头部均标“草案，待批准”，正文用“若获批则…”措辞；D0 原文未改 |
| ⑩ | 是否发生未授权代码/Schema/真实库/Git 变更 | **否**。见 §6 |

---

## 6. 本轮变更与文件状态

**新增（未跟踪）**
- `docs/revisions/PaperProof_2.3_PDR_Addendum_03.DRAFT.md`
- `docs/decisions/ADR-019-content-confirmation-audit.DRAFT.md`
- `docs/reviews/PaperProof_decision_resolution_revision_notes.md`（本文件）

**修改**：无。D0 未改（差异写入本文件）；未创建 ADR-020。

**代码/Schema/真实库/Git**
- 无业务代码、测试、Schema、迁移改动；未执行 A′/fp1/DOI/自动重跑实施。
- 未连接真实库；未执行 WAL/SHM 操作；`data/paperproof.db` SHA256 与基线一致（`2B1BFD59…37A4EFF`，188416 B）。
- Git：HEAD `de58486`；未 stage/unstage/reset/clean/checkout；工作区仅新增上述 3 个未跟踪文档。
- 未触碰 `reset_guard`、未处理孤儿 DOCX、未绕过 ADR-017 保护。

---

## 7. 未解决规范问题（需负责人批准）

| # | 事项 | 选项 | 阻塞点 |
| --- | --- | --- | --- |
| A1 | A3 与 ADR-019 是否整体批准 | 批准 / 修改后批准 | 未批准前不得实施 S1–S6 |
| A2 | `format_version` 命名与容器键集合 | 按 A3 §1.2 / 调整 | 影响所有读写方 |
| A3 | `confirmations` 上限 200 条、256 KB | 按建议 / 调整 | 超出即拒绝确认 |
| A4 | G2 是否接受“信息不足/中断”为等价完成态 | 接受 / 不接受 | 报告门禁可能永远不满足 |
| A5 | Demo 归档是否本轮实现（当前判定：不实现） | 实现 / 规范先行 | 14.1 与实现差距需在报告披露 |
| A6 | 两项违规修复是否立即执行（DOI、自动重跑） | 立即 / 随 S2/S5 | 不修则与 5.2、12.1-7 持续不一致 |
| A7 | 作者规则收紧后 `needs_review` 扩大是否接受 | 接受 / 需阈值调参 | 影响用户体验与验收指标 |
