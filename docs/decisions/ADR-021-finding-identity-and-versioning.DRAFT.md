# ADR-021 · Finding 身份、证据与文档版本归属（草案 v1，待批准）

- **状态：** 草案，整体待批准；**本轮只做设计，未实施代码、未改 Schema**
- **编号：** 由原 ADR-020 迁入（D-01 已确认：编号 020 归还 D2，本次四份改为 ADR-021~024）。
- **关联：** `ADR-016-uncited-finding-representation.DRAFT.md`、`PaperProof_2.3_PDR.md` 第 8.6 章、`database/schema.sql` L187-216。
- **不变更范围：** 不改 PDR/Addendum-01、不改 D7/D8/D9/D10/G1/G6/O10；本文声明的唯一索引迁移见 §4，需单独审批。

---

## 1. 问题

0.4 要开始**真正写入 `findings`**，但当前存在规范空白与一处**去重索引缺陷**：

1. `quote_hash` 无计算公式（PDR 8.6 只给唯一索引，不给算法）。
2. `locations_json` / `ref_snapshots_json` 结构未冻结。
3. 现有唯一索引 `ux_findings_dedup(project_id, paragraph_index, signal_type, quote_hash)` **不含 `document_id`**，会把「不同文档版本但同段落同 quote」的 finding 误判为同一条，违反「不同版本默认独立」。
4. `finding_key` 组成未显式定义。

---

## 2. 决策记录

### D-01 身份、归属与版本

- 主键 `findings.id`。
- 归属：`project_id`（项目）、`document_id`（文档，指向**版本化的 `documents` 行**）。
- **文档版本归属**：`document_id` 指向某一行 `documents`（`is_current` 标记当前主版本；`documents.sha256`/`content_text` 不可变）。一个 finding 的「文档版本」= 其 `document_id` 对应的那一行。**不在 findings 另设 `document_version` 列**；需要版本证据时从 `document_id → documents.sha256` 或快照取得。
- 类型/信号：`finding_type ∈ {citation_structure, evidence_gap}`；`signal_type ∈ {dangling_citation, uncited_reference, no_citation_marker}`。
- 定位锚点：`paragraph_index`（NOT NULL）+ `char_start`/`char_end`（可空）+ `locations_json`。
- 原文证据：`quote`（NOT NULL，存**未折叠原文**，可回查）+ `quote_hash`。
- 时间与历史：`created_at` 为首次生成；`updated_at` 仅随投影/元数据变更刷新；**历史由 `reviews` 承载，findings 不存历史**。

### D-02 `finding_key` 组成与唯一约束

```text
finding_key = (project_id, document_id, paragraph_index, signal_type, quote_hash)
```

- **幂等语义**：同 `finding_key` 的重复分析（同版本重跑）**不产生新 finding**，返回既有行。
- **版本独立**：`document_id` 进入键 ⇒ 不同文档版本默认独立，互不覆盖、互不去重。
- **冲突语义**：同键 → 幂等返回；不同键 → 各自保留，不覆盖。

### D-03 `quote_hash` 计算规范（冻结）

```text
quote_hash = "sha256:" + hex(sha256(normalize_quote(quote)))
normalize_quote(s) = NFC(s) → CRLF/CR→LF→空格 → 连续空白折叠为单空格 → trim
```

- 用 Unicode **NFC** + 空白折叠 + trim，**不用 NFKC**（避免 ①→1 等有义字符变化，与 `parsers/normalization.py` 一致）。
- `quote_hash` 仅用于身份/去重/内容定位，**不描述为防篡改**。

### D-04 `locations_json` / `ref_snapshots_json` 结构（冻结）

- `locations_json`：定位数组，元素 `{"paragraph_index": int, "char_start": int|null, "char_end": int|null}`。
- `ref_snapshots_json`：检测时**参考文献快照**数组（PDR 8.6 方向），元素含 `reference_id`/`seq_no`/`title`/`document_id`/`location`。报告生成时据此回查，**不动态重读当前文献表**。
- `snapshot_incomplete`：快照采集不完整（reference 已删/版本切换）时置 1，报告须显式标注「快照不完整」。

### D-05 版本独立与历史保护

- 同版本重复分析 → 幂等，不重复。
- 不同版本默认**独立**：新版本分析产生新 `document_id` 下的新 finding，**不得覆盖**旧 finding、学生回应、教师复核与报告。
- **跨版本关联暂不实现**（除非另行批准）。
- 解析失败/API 超时等**系统问题**（`documents.parse_status ∈ failed/partial`、`verification_records.query_status ∈ error/timeout/rate_limited/invalid_response`）**不得伪装成学生学术问题**，一律走各自错误字段，不进 `findings`。
- Finding 只针对**实际支持的有限审查规则**（三种 signal_type），不扩展为自动学术不端判定。

---

## 3. 迁移需求

### M-1（本 ADR 声明，需审批）`findings` 去重索引纳入 `document_id`

现有 `ux_findings_dedup(project_id, paragraph_index, signal_type, quote_hash)` 不含 `document_id`，无法支撑「不同版本独立」。迁移：

```sql
DROP INDEX ux_findings_dedup;
CREATE UNIQUE INDEX ux_findings_dedup
    ON findings(project_id, document_id, paragraph_index, signal_type, quote_hash);
```

- 旧数据兼容：迁移前需检查是否存在「跨 document_id 的同键行」，若有须先处置（归档或去重），再重建索引。
- 回滚：重建旧索引（`DROP` 新索引 + `CREATE` 旧索引）。

> `reviews` 的迁移（`in_response_to_review_id`）在 ADR-023 声明；二者合并为一个迁移文件时须一并审批。

---

## 4. 待确认

- M-1（`findings` 去重索引纳入 `document_id`）是否批准。
- `quote_hash` 归一化口径（NFC + 空白折叠 + trim，不含 NFKC）。
