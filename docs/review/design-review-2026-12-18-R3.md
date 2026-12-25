# PaperProof 第三轮设计补充审查报告（2026-12-18，R3）

- **性质：** 纯文档补充审查；不改代码/Schema/迁移/保护代码/测试断言，不跑测试
- **状态：** 全部新增规范为草案待批准
- **关系：** 第二轮草案原样保留；本轮产出独立新文件（见 §6）
- **不变更范围：** 冻结 PDR、Addendum-01、D8/D9/D10/G1/G6/O10、方案 C、引用格式范围

## 1. 开工核对（实际执行）

| 项 | 结果 |
|---|---|
| 暂存树 | `fc5342ed8723fd965815e313ec8eab42936e3464`（未变） |
| 第二轮草案 | Addendum-02 18,833 字节；ADR-016 17,859 字节；ADR-017 16,713 字节；均保留 |
| 本轮新增 | 4 个独立文件（见 §6），未覆盖任何既有文件 |
| 真实库 | 188,416 字节；mtime `2026/12/13 21:39:36`；WAL/SHM=0 |
| 冻结 PDR | `git status` 未列出，未修改 |
| Addendum-01 | 工作区存在既有改动（前序轮次），本轮未触碰 |

## 2. T4 修正与 T1–T8 复查

### 2.1 修正前后

| 项 | 修正前 | 修正后 |
|---|---|---|
| T4 | `撤销说明 → A 重评` | `撤销说明 → A 不变；仅 B=revoked；资格按未变 A 重算` |
| 依据 | v2 §2.1 已规定 A 不受说明影响 | 消除自相矛盾 |

### 2.2 T1–T8

| # | 操作 | A | 结论 |
|---|---|---|---|
| T1 | confirmed 提交说明 | 不变 | 通过 |
| T2 | candidate 提交说明 | 不变 | 通过 |
| T3 | cited 提交说明 | 不变 | 通过 |
| T4 | 撤销说明 | **修正为不变** | 已修正 |
| T5 | 文献内容变化 | 重算（机器输入变化） | 通过，需独立机器事件 |
| T6 | 身份不可确认 | 不变 | 通过 |
| T7 | 重新解析/重传 | 重算（版本/解析变化） | 通过，需独立机器事件 |
| T8 | 教师关闭后再提交 | 不变；C 改为 accepted/rejected + 复审请求 | 通过 |

结论：T1–T8 中不存在学生/教师操作直接改变 A 的路径（T4 已修）。

## 3. C 维度与 B 组合（摘要）

- C 枚举：`not_reviewed` / `accepted` / `rejected` / `need_more`。
- 移除 `closed`（终局展示）；`awaiting_review` 由 B/C 派生，不存储。
- 教师“接受说明”≠“机器问题不成立”；教师拒绝后 A 不变。
- 转移与非法组合见 Addendum-02-R3 §3.2–3.3；非法组合包括 `no_explanation`+accepted/rejected/need_more。

## 4. 计数单位

| 指标 | 单位 | 批准状态 |
|---|---|---|
| 机器确认数 | 参考文献条数 | 待批准 |
| 有效说明文献数 | 参考文献条数 | 待批准 |
| 说明事件数 | 追加事件数 | 待批准 |
| 候选数 | 参考文献条数 | 待批准 |
| 已引用数 | 参考文献条数 | 待批准 |
| 待教师处理数 | 复审单元数 | 待批准 |
| 教师接受/拒绝数 | 复审单元数 | 待批准 |
| 已创建 Finding 数 | Finding 行数（当前 0） | 待批准 |
| 已处理 Finding 数 | Finding 行数（当前 0） | 待批准 |
| 无效参考文献数 | 参考文献条数 | 待批准 |
| `actionable_confirmed_count` | — | **未批准**（行动主体/行动定义/rejected 处理未定） |

## 5. 22 场景（摘要，详见 Addendum-02-R3 §5）

| # | 场景 | A | B | C | 资格 | 页面 |
|---|---|---|---|---|---|---|
| 1 | 仅 confirmed | confirmed | 无 | not_reviewed | Y | 已确认 1 |
| 2 | 仅 candidate | candidate | 无 | not_reviewed | N | 候选+原因 |
| 3 | 仅 cited | cited | 无 | not_reviewed | N | 已引用 1 |
| 4 | 仅有效说明 | confirmed | active | not_reviewed | N | 待复核 |
| 5 | cited+说明 | cited | active | not_reviewed | N | 引用附说明 |
| 6 | confirmed+candidate | 混合 | 无 | not_reviewed | Y（前者） | 并列 |
| 7 | confirmed+说明 | confirmed | active | not_reviewed | N | 同 #4 |
| 8 | confirmed+candidate+说明 | 混合 | active | not_reviewed | N | 三类并列 |
| 9 | 撤销说明 | 不变 | revoked | not_reviewed | Y（按未变 A） | 恢复待处理 |
| 10 | 修改文献内容 | 重算 | stale | not_reviewed | Y（若仍 confirmed） | 旧说明失效 |
| 11 | 重传文档 | 新版本 | 无 | not_reviewed | 仅新版本 | 两版本分列 |
| 12 | 教师关闭后再提交 | 不变 | active | accepted/rejected | N | 已关闭+复审请求 |
| 13 | 身份无法确认 | 不变 | identity_unconfirmed | 任意 | N | 身份不可确认 |
| 14 | 覆盖不足 | candidate | 任意 | not_reviewed | N | 无法断言 |
| 15 | rejected 后再提交 | 不变 | active | rejected | N | 待教师决定重开 |
| 16 | accepted 后规则升级 | 重评（规则） | 不变 | accepted | N | 结论基于旧规则 |
| 17 | 旧版本已复核、新版本上传 | 新版本 | 无 | not_reviewed | 仅新版本 | 分列 |
| 18 | 撤销与复核并发 | 不变 | revoked | accepted/rejected | N | 按事件顺序，依据失效 |
| 19 | 多次提交/撤销/重提 | 不变 | active（最新） | not_reviewed | N | 只显示当前有效 |
| 20 | 同文献不同版本不同结论 | 各版本独立 | 独立 | 独立 | 各自 | 不跨版本合并 |
| 21 | 内容变化+教师关闭 | 重算 | stale | accepted/rejected | Y（若仍 confirmed） | 旧结论标依据失效 |
| 22 | 重复解析幂等继承 | 不变 | 未验证 | 未验证 | N | 标未验证 |

## 6. 新文件清单与对应关系

| 新文件 | 对应第二轮文件 | 关系 |
|---|---|---|
| `docs/revisions/PaperProof_2.3_PDR_Addendum_02-R3.DRAFT.md` | `PaperProof_2.3_PDR_Addendum_02.DRAFT.md` | 补充/修订指定条目；原文件保留 |
| `docs/decisions/ADR-016-R3-SUPPLEMENT.DRAFT.md` | `ADR-016-uncited-finding-representation.DRAFT.md` | 补六层身份与 B1 约束 |
| `docs/decisions/ADR-017-R3-SUPPLEMENT.DRAFT.md` | `ADR-017-pytest-real-db-guard.DRAFT.md` | 补哨兵可信度与非测试策略 |
| `docs/review/design-review-2026-12-18-R3.md` | 本报告 | 审查记录 |

## 7. 状态组合问题检查

| # | 问题 | 结果 |
|---|---|---|
| 1 | 无定义状态 | `need_more` 与 `no_explanation` 等 3 个非法组合，已标非法 |
| 2 | 无法到达状态 | 无说明却有教师结论，标非法 |
| 3 | 无法退出状态 | accepted/rejected 需教师显式开新周期，已定义出口 |
| 4 | 矛盾状态 | revoked/stale + accepted → `review_basis_invalid` |
| 5 | 人工覆盖机器 | T4 已修；无其他路径 |
| 6 | 旧版本污染 | 全部记录绑定 document_id；旧版本只读 |
| 7 | 重复计数 | 十项计数分离；事件按 ID 去重 |
| 8 | 身份错误继承 | 未验证 → `identity_unconfirmed`，不自动继承 |

## 8. 验证与安全状态

| 项 | 结果 |
|---|---|
| 测试 | **未运行**；新增测试 0 |
| 已执行检查 | 文件清单/大小、`git status`、`git write-tree`、真实库 stat、读取 T1–T8 原文 |
| 冻结 PDR / Addendum-01 | 未修改（Addendum-01 前序改动保留，本轮未触碰） |
| Schema / 迁移 / 保护代码 | 未改、未执行 |
| 真实库 | 未打开、未备份、未迁移；字节/mtime/WAL 无变化 |
| index / commit / O10 | 未变 / 未 commit / 未运行 |

## 9. 待决与建议

1. 先批 C 的 `need_more`/`closed` 写法与教师重开规则。
2. 再批十项计数与 `actionable_confirmed_count`（当前未批准）。
3. ADR-016 B1 仅研究优先；未完成迁移与四类测试前不实施。
4. ADR-017 非测试身份不确定策略三选一；不得写成 fail-safe。
