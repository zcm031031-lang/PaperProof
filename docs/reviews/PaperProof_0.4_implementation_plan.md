# PaperProof 0.4 实施计划（Implementation Plan，修订草案）

- **状态：** 草案，待审批；**本轮不写业务代码、不执行迁移、不做 git 操作、不连正式库**。
- **前置：** `PaperProof_0.4_preflight_audit.md` + 四份 ADR 草案（**ADR-021~024**）。
- **技术栈约束：** Python 3.11 + Streamlit + SQLite；不引 FastAPI/React/PostgreSQL/任务队列；DOCX 主文档、PDF 仅附件；不做查重/AI 率/自动学术不端。

---

## 1. 依赖分析（先于顺序）

### 1.1 硬依赖链

```text
① Finding 生成 + 证据规范 + 身份与幂等
        │  （② 的响应对象是 finding；教师复核需读学生回应版本）
        ▼
② 学生回应 / 附件 / 教师复核与审计闭环（内部可拆「回应」「教师复核」）
        │  （③ 的证据时间线来自 reviews + attachments）
        ▼
③ 固定 HTML 证据报告
        │  （④ 归档需覆盖 findings/reviews/attachments/report_snapshots）
        ▼
④ Demo 归档重置（可独立评估或并行）
```

### 1.2 A′/fp1 不在关键路径（D-04 已确认）

- A′/fp1 只承载「书目内容确认历史」，写 `references.edited_fields`；0.4 的 ①②③④ 走 `findings`/`reviews`/`attachments`/`report_snapshots`，互不读取。**可并行或后置**。

### 1.3 可并行项

- **migration 设计/审批**（M-1 + M-2）与 **①** 并行（① 学生提交路径不依赖 M-2，教师结论才依赖）。
- **附件存储层**（`storage/attachments/` 落盘 + hash + 读取，`config.ATTACHMENTS_DIR` 已定义）与 **①** 并行。
- **A′/fp1** 与 ①②③ 完全并行。
- **③ 报告 HTML 渲染模板**可在 ② 进行时并行搭骨架（用测试夹具预演）。
- **④ Demo 归档重置**可独立评估。

---

## 2. 阶段划分（依赖序）

### 阶段 0：migration（M-1 + M-2，需单独审批）

- **M-1 `findings`**：重建去重索引为 `ux_findings_dedup(project_id, document_id, paragraph_index, signal_type, quote_hash)`。
- **M-2 `reviews`**：`ADD COLUMN in_response_to_review_id INTEGER REFERENCES reviews(id)` + `idx_reviews_in_response` 部分索引。
- 迁移文件：仿 `database/migrations/0000_2200_to_2300.sql` 模板，新增 `2302_to_2400.sql`；`SCHEMA_VERSION` 变更**单独审批**。
- 旧数据兼容：M-2 新列可空；M-1 重建前检查跨 `document_id` 同键行并先处置。
- 事务/回滚：单事务执行，失败回滚；先 `db.backup_database` 备份；配 `integrity_check`/`foreign_key_check` 完整性测试。

### 阶段 1：① Finding 生成、证据规范、身份与幂等

- **服务层**：`services/finding_service.py`（生成 + 去重 + 快照）。
- **数据层**：`repositories/finding_repo.py`。
- **规范落地**：ADR-021 的 `finding_key`、`quote_hash`、`locations_json`/`ref_snapshots_json`、文档版本归属、触发边界（系统问题不进 findings）。
- 验收：同版本重跑幂等、不同版本独立、`quote_hash` 规范、快照不完整标注、解析失败/API 超时不产生 finding。

### 阶段 2：② 学生回应、附件、教师复核与审计闭环

- **服务层**：`services/review_service.py`（`submit_student_response`/`decide_teacher`/`verify_projection`）。
- **数据层**：`repositories/review_repo.py`、`repositories/attachment_repo.py`。
- **附件**：`storage/attachments/` 落盘 + hash；`original_filename` 转义。
- **规范落地**：ADR-022 状态机 + ADR-023 数据关系（同事务、服务层校验、外键边界）。
- 页面：学生查看 finding + 提交说明/附件；教师查看证据 + 独立复核 + 结论（复用 Demo 角色切换，不代表认证）。
- 验收：多次回应不覆盖、复核准确指向指定回应、附件关联正确、状态转换合法、事件与投影一致、事务失败完整回滚、幂等。

### 阶段 3：③ 固定 HTML 证据报告

- **服务层**：`services/report_service.py`（自包含 HTML + 落盘 + sha256 + 写 `report_snapshots`）。
- **数据层**：`repositories/report_snapshot_repo.py`。
- **规范落地**：ADR-024 内容最小集、`document_id`+`document_sha256`、原子写、HTML 转义、不内嵌大附件、SHA-256 非防篡改。
- 验收：打开快照不读库、watermark 截止、用户内容转义、文件失败不留成功记录、快照与事件范围一致。

### 阶段 4：④ Demo 归档重置

- 按 PDR 14.1 顺序归档 + 受控删除 + 完整性检查；若 A′/fp1 已获批则归档清单纳入 `edited_fields`（Addendum-03 §2）。
- 验收：仅 `is_demo=true` 可重置；归档 JSON + sha256 校验；`foreign_key_check` 为空；失败回滚。

---

## 3. 涉及文件 / 表 / 接口（预估）

| 层 | 新增/修改 | 说明 |
|---|---|---|
| 迁移 | `database/migrations/2302_to_2400.sql` | M-1（findings 索引）+ M-2（reviews 列/索引） |
| 服务 | `services/finding_service.py`、`review_service.py`、`report_service.py` | 生成/状态机/报告 |
| 仓库 | `finding_repo.py`、`review_repo.py`、`attachment_repo.py`、`report_snapshot_repo.py` | 写路径 |
| 页面 | `ui/views.py`（finding 列表/学生回应/教师复核/报告页） | 复用 `app.py` 入口 |
| 存储 | `storage/attachments/`、`storage/reports/`（`config.ATTACHMENTS_DIR`/`REPORTS_DIR` 已定义） | 附件与报告落盘 |
| 表 | `findings`/`reviews`/`attachments`/`report_snapshots`/`projection_repairs`/`reset_guard` | 复用；`findings` 索引 + `reviews` 列迁移 |

---

## 4. 测试方案与可量化验收标准

- 每阶段专项测试 + 全量回归；沿用「隔离临时库 + 真实库守卫」（`db.identify_database`/`assert_path_allowed`）；写事务内 `db.assert_no_external_io`。
- **状态机**：转移表逐行断言（含非法转移拒绝）；终态拒绝正式事件；幂等/并发唯一约束兜底。
- **数据关系**：教师复核 `in_response_to_review_id` 必须指向同 finding 的 student_submission；跨 finding/跨 project 拒绝；附件 `finding_id == 被引用 review.finding_id`。
- **报告**：HTML 转义；不读库；`review_event_watermark` 固定；文件失败不留成功记录；sha256 非防篡改文案。
- **迁移**：`integrity_check=ok` + `foreign_key_check` 为空 + 旧数据不破坏。
- **Demo 重置**：归档完整 + 重置后无孤儿行。

### 端到端验收路径（实施阶段执行）

```text
上传 DOCX → 产生 Finding → 回应 A → 回应 B → 教师复核 A → 要求补充
        → 回应 C → 教师再复核 → 生成报告 → 重开报告验证历史一致性
```

- 验证点：Finding 幂等；多次回应不覆盖；复核准确指向指定回应；附件关联正确；状态转换合法；事件与投影一致；事务失败完整回滚；报告快照与事件范围一致；报告失败不留错误成功记录；重新分析不丢历史。
- **不得用单测通过或页面可展示代替端到端。**

---

## 5. 风险与边界条件

1. 「表已存在/测试通过/页面可展示」≠「闭环已实现」——四表生产零写入。
2. `project_repo.fetch_project_status` 生产数据源为空，恒 `zero_findings`；0.4 接上写入后生效。
3. 0.3 `confirm_reference` 与 PDR 11.2 `confirm_reference` 同名不同语义；0.4 不得写 `reference_confirmations`/`human_review_status`。
4. Demo 角色切换不代表认证。
5. 迁移须先备份、可回滚；不擅自执行正式库迁移。

---

## 6. 未解决与仍需批准的决策

- **D-06（待决）** 旧 ADR-020~023 四份文件（已加「编号让渡说明」）归档还是删除。
- **D-07（待决）** M-1（`findings` 去重索引纳入 `document_id`）是否批准。
- **D-08（待决）** `document_version` 复用为「内容标识 SHA-256」，或新增 `document_sha256` 列。
- 已确认：D-01（编号 021~024）、D-02（M-2 + CHECK 暂缓 + attachments 复用）、D-03（状态机口径）、D-04（A′/fp1 非前置）、D-05（document_id+sha256、storage/reports/）。

---

## 7. 边界与不做事项（冻结）

- 不改 PDR/Addendum-01 原文；新增设计走 ADR/Addendum。
- 不改 `citation_sync`/`reference_list_sync` 独立性。
- 保留 append-only 审计与事务一致性；写事务内禁外部 I/O；保留正式库保护。
- 不启用/不修改 `reference_confirmations` 与 `human_review_status`（D7 语义）。
- 不把「Schema 存在/测试通过/页面可展示」等同于闭环已实现。
