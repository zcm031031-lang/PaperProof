# PaperProof 0.3 当前阶段剩余验收报告（第二轮）

- 日期：2026-12-20
- 范围：完成 0.3 剩余验收项（P0-1 `applied`、P0-2 页面 AppTest、P0-3 当前工作树 O10），不开启新阶段、不重构
- 环境：`.venv\Scripts\python.exe` → Python 3.11.9；SQLite 3.45.1
- 原则：先核查、再补测、后报告；待审批项只记录不实施

---

## A. 执行摘要

目标：完成 0.3 剩余验收，确认 DOI 判定修复与编辑后自动核验的既有结论仍成立，补齐 `applied` 结构一致性与页面状态文案覆盖，并在隔离临时库执行当前工作树的 O10。

最终状态：**PASS（本轮剩余验收范围内）**。

不构成“全部能力完全可靠”或“进入下一阶段”的宣告：学生说明/教师复核为 0.1 范围外功能（未实现，明确标注）；作者四值模型、A′/fp1、Demo 归档、DOI 未审批组合、`updated_at` 版本模型均属待审批事项，本轮按任务要求“保留设计决策、不实施”。

## B. 修改清单

| 文件 | 原因 | 内容 | 涉库结构 | 影响调用方 |
| --- | --- | --- | --- | --- |
| [verification_service.py](file:///d:/PaperProof/services/verification_service.py) | P0-1：`applied` 结构不一致 | `insufficient_information` 与 `query_failed` 两个早返回分支新增 `"applied": None`（语义：未产生结论，无结论可应用；与 `_persist_result` 的 `applied` bool 区分） | 否 | 否（调用方 `views.py` 用 `.get("applied") is False`，`None is False` 为假，行为不变） |
| [test_verification_service.py](file:///d:/PaperProof/tests/test_verification_service.py) | P0-1 补测 | 两条既有用例各加 `assert result["applied"] is None`（`insufficient_information`、`query_failed`） | 否 | 否 |
| [test_product_flow.py](file:///d:/PaperProof/tests/test_product_flow.py) | P0-2 补测 | 新增 4 条页面 AppTest（见 C） | 否 | 否 |

说明：`applied` 的既定语义 = “本次核验结论是否写入当前 `references` 状态”，仅在 `_persist_result`（live_api / local_cache / 迟到丢弃）路径上为 `bool`；`insufficient_information`（未查询）与 `query_failed`（查询失败、无结论）两个分支语义上“无可应用的结论”，故取 `None`。此为结构一致性修复，不改业务语义、不重构结果模型。

## C. 新增测试（名称 / 场景 / 断言）

| 测试 | 场景 | 关键断言 |
| --- | --- | --- |
| `test_reference_edit_page_needs_review_is_not_shown_as_done` | 外部返回 DOI 不同记录 → needs_review | “核验状态：仅候选记录”出现、“核验状态：匹配成功”不出现、无“已处理”；DB `match_status=needs_review` |
| `test_reference_edit_page_query_failed_is_not_not_found` | 外部超时 | “核验状态：查询失败”出现、“核验状态：未找到记录/匹配成功”不出现；DB `match_status=unverified` |
| `test_reference_edit_page_insufficient_information_is_not_failure` | 无 DOI 且标题过短 | “核验状态：信息不足”出现、无“查询失败/未找到记录”；未发起查询（`calls==[]`）；DB `unverified` |
| `test_reference_edit_page_stale_requires_refresh_and_confirm` | 确认后再修改 | “确认已过期”“重新确认”出现；`confirmation.stale=True`、`confirmed=False` |

学生说明 / 教师复核：**0.1 未实现**（`views.py:113` 明确“不做学生说明与教师复核”；`reference_confirmations` / `human_review_status` 仅 schema 存在、无页面渲染、无服务写入）。本轮未编造测试、未伪造页面。

## D. 测试结果

| 项 | collected | passed | skipped | failed | error | 耗时 | 退出码 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 专项 `test_verification_service.py` | 36 | 36 | 0 | 0 | 0 | 16.8s | 0 |
| 页面 `test_product_flow.py` | 15 | 15 | 0 | 0 | 0 | 93.0s | 0 |
| 全量 `pytest -q` | 405 | 403 | 2 | 0 | 0 | 217.5s | 0 |

- 较上轮基线 401 collected / 399 passed：+4 条（4 条页面 AppTest），无删除、无放宽、无新增 skip。
- 2 skipped 均为环境原因（非功能缺陷）：
  1. `test_db_access_policy.py:350` 符号链接用例 —— `WinError 1314`（无创建符号链接特权）；
  2. `test_db_access_policy.py:370` junction 用例 —— 环境无法创建/遍历 junction。
- 全量日志：`%TEMP%\pp_accept2\full.txt`。

## E. O10（当前工作树，隔离临时库）

装置为**本轮新构建**，非历史脚本；路径 `%TEMP%\pp_accept2\o10_harness.py`，SHA256 `F683737A6CC9477FF91C7B9BFF603968672052E543AEB7E84B2F81041C0E40F1`。

### E.1 隔离与安全检查
- 库路径 `%TEMP%\pp_o10_19u_8o0f\o10.db`；连接前校验 `db.identify_database()==independent_database`、canonical path 与 `config.REAL_DB_PATH` 不同、且位于系统临时目录，任一不符即 `assert` 拒绝。
- SQLite 3.45.1；库 `user_version=2302`；`journal_mode=WAL`、`synchronous=FULL`（由 `db.connect` PRAGMA 校验读回）。

### E.2 硬门槛逐项
| 门槛 | 结果 | 证据 |
| --- | --- | --- |
| 零重复编号（H1） | 通过 | `dup_seq=false`（唯一索引 `ux_refs_seq_active` 使正常路径结构性恒为 0） |
| 零不连续编号（H2） | 通过 | `contiguous=true`（每场景 `seq_no=1..N`） |
| 零 guard 残留（H3） | 通过 | `guard_residue=0` |
| 零部分提交（H4） | 通过 | 故障注入后 `count_unchanged=true` + 各场景 gate 全过；服务内部 `_apply_renumber` 存在性断言 |
| 零重复审计（H5） | 通过 | `audit_dup=0`（按 `(operation_id,reference_id,old_seq,new_seq)` 分组无重复；**查询级，无唯一索引兜底**） |
| `integrity_check=ok`（H6） | 通过 | 每场景 `integrity=ok` |
| `foreign_key_check` 空（H7） | 通过 | `fk_empty=true` |

场景 gate 序列（8/8 通过）：`seed(20)` / `renumber(20)` / `append×5` / `delete(1)` / `reorder` / `after-fault-injection` / `concurrent-append` / `concurrent-tx-write`。

### E.3 故障注入与事务回滚
注入“插入后抛 RuntimeError”→ `db.write_transaction` 整体回滚 → 行数不变、gate 通过。

### E.4 并发与重排
8 线程 × 3 次并发 `append_reference` → 0 错误、`seq` 连续、无损坏（gate `concurrent-append` 通过）。并发追加**非**“依赖未完成 Phase 2 接口”：当前工作树已实现 `append_reference`（含 `expected_seq_map` 乐观锁），本装置实际执行并通过，不适用“未执行”标注。

### E.5 进程 kill（区分“kill ≠ 断电”）
对临时库副本 spawn 子进程执行 `BEGIN IMMEDIATE → INSERT → 就绪信号 → sleep`，父进程 `terminate` 于 COMMIT 前：验证副本 `partial_committed=false`、`integrity=ok`。明确标注：`terminate`（进程 kill）不等于断电；SQLite WAL/回滚日志保证未提交事务回滚，本装置**未模拟**无 fsync 的断电场景。

### E.6 性能（与正确性分开，不设通过线）
| 指标 | append（n=30） | renumber（n=10） |
| --- | --- | --- |
| P50 | 31.0 ms | 31.0 ms |
| P95 | 47.0 ms | 47.0 ms |
| max | 47.0 ms | 47.0 ms |
| retry | 0 | — |
| 错误码 | tx_errors=[]、concurrency errors=[] | — |

汇总证据：`%TEMP%\pp_o10_19u_8o0f\o10_summary.json`（SHA256 `7C081EC0A395830F85A910B08492AFCAC67AC1D2E45E0A6F6482B4E5F1210386`）。

## F. 保留的设计决策（未实施，待审批）

1. `updated_at` 保留单一字段，不新增 content/verification 版本列、不迁移；核验写回导致的 stale 通过提示与刷新后核对处理（未发现数据错误证据，故未提 ADR）。
2. DOI 未审批组合（DOI 同+年冲突+作者 disjoint、DOI 不同+作者 disjoint、DOI 缺失+标题不同+作者 disjoint、多候选混合）：现有代码触及的组合按既有规则运行，本轮**未补规则**，标“待决策”。
3. 作者四值模型、A′/fp1、Demo 归档：只记录不影响本轮验收，未展开实施。

## G. 数据与 Git 安全

| 项 | 结果 |
| --- | --- |
| 正式库连接/修改 | 否（测试用临时库夹具，O10 用独立临时库且前置 `assert` 身份校验） |
| 正式库 SHA256 | `2B1BFD59DBE4583FE6A61CAF8EC8500E3C1A87F57D32F083D758F7FEE37A4EFF`（未变） |
| 正式库 大小 / mtime | 188,416 B / `2026-12-13T13:39:36.6419877Z`（未变） |
| WAL/SHM | `data` 目录仅 `paperproof.db`，未见 `-wal`/`-shm`；未处理、未重建 |
| `reset_guard` / 孤儿 DOCX | 未触碰 |
| Git HEAD | `de58486`（未变） |
| Git 工作区/暂存区 | `status --porcelain` 73 行；暂存区 44 文件；未 add/commit/reset/clean/checkout/restore |

## H. 最终验收判断

**已满足（本轮剩余验收范围）**：
- 两项整改（`_Unset` 存在性语义 + 自动重跑三条失败路径）仍在且测试覆盖；
- P0-1 `applied` 结构一致性已修复并验证（`None` 语义明确，调用方行为不变）；
- P0-2 页面状态 AppTest 已覆盖 `needs_review` / stale / `query_failed` / `insufficient_information`，DB 与 UI 双重断言通过；学生说明/教师复核标注“未实现/不适用”；
- P0-3 当前工作树 O10 全部硬门槛通过、故障注入回滚、并发无损坏、kill 无部分提交、性能已采集。

**未满足 / 待审批（不阻塞本轮，属后续阶段或产品决策）**：作者四值模型（ADR-019）、A′/fp1（Addendum-03）、Demo 归档、DOI 未审批组合、`updated_at` 版本模型；以及 0.1 范围外的学生说明/教师复核/Finding。

**下一步最小必要工作**：审批上述待审批事项后，按已定顺序进入作者匹配收紧 → A′ 确认历史 → fp1 → 编辑后自动重跑与字段级合并；Demo 归档需先完成独立归档链路验收再允许破坏性重置。本轮不自动进入下一阶段。
