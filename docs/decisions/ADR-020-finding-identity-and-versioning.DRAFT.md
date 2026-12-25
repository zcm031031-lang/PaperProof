> **编号让渡说明：** 本文件内容已迁至 `ADR-021-finding-identity-and-versioning.DRAFT.md`；编号 020 归还 D2（`schema-2400-content-confirmation`）。本文件状态 **superseded**，归档保留、不删除，待用户决定是否移除。

# ADR-020 · Finding 身份、证据与文档版本归属（草案 v1，待批准）

- **状态：** 草案，整体待批准；**本轮只做设计，未实施代码、未改 Schema**
- **编号说明：** 本编号在 `PaperProof_next_stage_decision_review.md`/`PaperProof_decision_resolution.md` 中曾被预留为 `ADR-020-schema-2400-content-confirmation`（D2，未获批、未创建）。本文**复用 ADR-020** 承载「Finding 身份与版本」；若保留该预留名，可将本文改为 ADR-021 并顺延后续编号（决策项 D-01）。
- **关联：** `ADR-016-uncited-finding-representation.DRAFT.md`（`uncited_reference` 表示方式）、`PaperProof_2.3_PDR.md` 第 8.6 章（`findings`）、`database/schema.sql` L187-216。
- **不变更范围：** 不改 PDR/Addendum-01、不改 Schema/迁移、不改 D7/D8/D9/D10/G1/G6/O10。

---

## 1. 问题

0.4 要开始**真正写入 `findings`**，但当前存在三处规范空白，导致无法可靠生成、去重、定位与回溯：

1. `quote_hash` **无计算公式**（PDR 8.6 只给唯一索引，不给算法；ADR-016 §1 已指出）。
2. `locations_json` / `ref_snapshots_json` 结构未冻结，定位证据不可稳定。
3. 「文档版本归属」仅靠 `document_id` FK 隐式承担，没有明确定义「一个 finding 绑定到哪一版文档、哪条参考文献」。
4. 去重索引 `ux_findings_dedup(project_id, paragraph_index, signal_type, quote_hash)` 在「同段落不同文献却同 hash」时会误撞（ADR-016 §1 已提示）。

本 ADR 冻结这四个问题的口径，不改表结构。

---

## 2. 决策记录

### D-01 唯一身份与去重

- 主键 `findings.id`（INTEGER PRIMARY KEY）。
- 幂等键：`ux_findings_dedup(project_id, paragraph_index, signal_type, quote_hash)`（沿用，不改）。
- 生成幂等：同一 `(project_id, paragraph_index, signal_type, quote_hash)` 重复检测 → 返回既有 finding，不重复 INSERT。检测与去重在同一写事务内完成。
- 冲突语义：同段落同信号类型但 `quote_hash` 不同 → 视为**不同 finding**（各自保留），不覆盖。

### D-02 `quote_hash` 计算公式（冻结）

```text
quote_hash = "sha256:" + hex(sha256(normalize_quote(quote)))
normalize_quote(s) = NFC(s) → CRLF/CR→LF→空格 → 连续空白折叠为单空格 → trim
```

- 使用 Unicode NFC + 空白折叠 + trim（**不使用** NFKC，避免 ①→1 等有义字符变化，与 `parsers/normalization.py` 现有约定一致）。
- `quote` 存**原文未折叠**版本（可回查），`quote_hash` 只用于身份与去重。
- 不把 `quote_hash` 描述为「防篡改」——它只做身份/去重/内容定位。

### D-03 定位证据结构（冻结 `locations_json` / `ref_snapshots_json`）

- `locations_json`：定位数组，元素为 `{"paragraph_index": int, "char_start": int|null, "char_end": int|null}`，允许空数组但不为 `null` 语义上等价空。
- `ref_snapshots_json`：检测时的**参考文献快照**数组（PDR 8.6 方向），元素含 `reference_id` / `seq_no` / `title` / `document_id` / `location`。快照用于「报告生成时不再重查当前文献表」。
- `snapshot_incomplete`：快照未能完整采集（如 reference 已删除/文档版本切换）时置 1，报告必须显式标注「快照不完整」。

### D-04 文档版本归属

- `document_id` 指向**版本化的 `documents` 行**（`is_current` 标记当前主版本；`documents.sha256`/`content_text` 由 `trg_documents_immutable` 不可变）。一个 finding 的「文档版本」= 其 `document_id` 对应的那一行，**不在 findings 另设 `document_version` 列**。
- 报告/回溯需要「当时文档哈希」时，从 `document_id → documents.sha256` 取得，或由快照携带；不依赖动态重读当前 `is_current` 行。

### D-05 触发与「不生成 Finding」边界

- 生成入口仅允许 `signal_type ∈ {dangling_citation, uncited_reference, no_citation_marker}`，`detection_source` MVP 取 `rule_baseline`（`llm`/`manual` 预留）。
- **不得生成 finding** 的「系统问题」：DOCX 解析失败/部分解析（`documents.parse_status ∈ failed/partial`）、核验 API 超时/限流/无效响应（`verification_records.query_status ∈ error/timeout/rate_limited/invalid_response`）。此类走各自错误字段，**不伪装成学生学术问题**。
- `trigger_reason` NOT NULL：记录触发本次 finding 的规则/原因。

---

## 3. 迁移需求

**无 schema 迁移**。D-02/D-03/D-04 均为**取值与生成规范**，在服务层实现；不新增列、不改约束、不改索引。

---

## 4. 待确认

- ADR-020 编号复用（决策项 D-01）。
- `quote_hash` 归一化口径（NFC + 空白折叠 + trim，不含 NFKC）是否可接受。
