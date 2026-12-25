# PaperProof 2.3 核验证据 Schema 设计（DRAFT）

- **状态：** **DRAFT v2（设计草案，未生效）**。按负责人 2026-12-25 第二轮裁决更新。本文件不是迁移文件，不授权修改 `database/schema.sql`，不授权创建或执行 0005 迁移。
- **关联规范：** `docs/revisions/PaperProof_2.3_PDR_Addendum_05.DRAFT.md`
- **关联 PDR：** 8.9（L982–1007）、8.10（L1009–1029）、8.15（L1119–1127）、12.2、12.4、12.6
- **当前基线：** `database/db.py::SCHEMA_VERSION = 2304`；`verification_records` 现有 20 列，无 `project_id`、无内容指纹列、无快照列、无 `origin_record_id`、无不可变触发器。
- **本轮边界：** 只产出设计文档与 DDL 草案；不建迁移文件、不改 `schema.sql`、不写生产代码、不改测试、不连接任何数据库、不做 Git 操作。
- **第一阶段结论（裁决 1）：** 仅批次状态门控不需要任何新列、新索引或新触发器，可在 0005 前独立落地；但明确不构成内容级证据资格验证。完整证据资格（Q、`vf1` 指纹、快照、`origin_record_id`、不可变触发器）依赖 0005。

> 本文中的 SQL 均为**草案**，用于评审；其中 `ALTER TABLE` / `CREATE TRIGGER` / `CREATE INDEX` 未在任何数据库执行。

---

## 0. 设计目标与非目标

### 0.1 目标

1. 让每条核验记录能证明“查了什么内容、向哪个来源查的、返回了什么、结论如何得出”。
2. 用独立命名空间的 `vf1:` 内容指纹绑定“文献内容 ↔ 核验事件”，支持同项目、同指纹的事件序列判定。
3. 支持缓存血缘（`origin_record_id`）与删除保护（`ON DELETE RESTRICT`），防止删文献级联删证据。
4. 让 `verification_records` 成为追加式证据表，历史记录不可静默改写。
5. 兼容 0 行新库与已有行旧库：旧行全部新列 `NULL` / 默认值，不回填、不推断。

### 0.2 非目标

- 不在本轮决定是否执行 0005 迁移，不设计数据回填。
- 不实现新的 HTTP 客户端、不修改核验服务、不修改 G6 代码。
- 不新增 `verification_evidence_blobs` 等外部证据文件表（仅在第 3.6 节说明取舍，留作未来选项）。
- 不改变 `verification_batches` 的现有列结构（其计数语义由 Addendum 05 规范，不由本 Schema 设计改变）。
- 不修改 `references.edited_fields.confirmed.fingerprint`（A 线）与 `reference_confirmations`（B 线）的现有结构。

### 0.3 第一阶段（仅批次状态门控）与 Schema 的关系（裁决 1）

- **第一阶段不需要任何新列**：只读取现有 `verification_batches` 的 `id`、`document_id`、`project_id`、`is_current`、`batch_status`，以及现有 `"references".deleted_at`；不新增列、不新增索引、不新增触发器、不建迁移。
- **第一阶段不构成内容级证据资格验证**：不得使用或宣称 `content_fingerprint`、`fingerprint_version`、快照列、`evidence_version=1`、`origin_record_id`；不得以 `query_hash` 冒充 `vf1`。门禁 detail/报告必须披露 `phase1_batch_status_gating_only`。
- **计数刷新与零文献不需要新列**：计数刷新复用现有 `verification_batches.total_refs/done_refs/failed_refs/unresolved_failures`；零文献由现有 `"references"` 有效行数推导；两者均在现有 Schema 上可实施。
- **完整证据资格（Q）依赖 0005**：`vf1` 指纹、证据资格列、快照、缓存血缘、不可变触发器等待 0005 获批并执行后启用。

---

## 1. 表级变更总览

| 对象 | 变更 | 说明 |
|---|---|---|
| `verification_records` | 追加 13 个可空/默认列 | 证据版本、项目归属、内容指纹、指纹输入、三类快照、响应摘要、尝试序号、来源关联 |
| `verification_records` | 外键策略 | `origin_record_id` 使用 `ON DELETE RESTRICT`；目标 DDL 中 `reference_id`、`batch_id` 改为 `RESTRICT`；最小迁移路径用删除保护触发器兜底 |
| `verification_records` | 触发器 | 新增不可变（禁 UPDATE、受控 DELETE）、插入不变量、来源约束、时间戳约束；移除 `trg_vr_updated_at` |
| `"references"` | 触发器 | 新增“存在核验记录时禁止物理删除”的删除保护触发器（软删除不受影响） |
| `verification_batches` | 触发器（建议） | 存在核验记录时禁止删除批次（受控重置先删记录） |
| 索引 | 新增 5 个 | 作用域事件序列、批次覆盖、来源关联、证据资格部分索引、作用域缓存 |
| 其他表 | 不变 | `report_snapshots`、`reference_confirmations`、`reviews` 等不改 |

---

## 2. `verification_records` 新增列

### 2.1 列定义（按迁移追加顺序）

| # | 列名 | 类型 | 可空/默认 | 约束 | 用途 |
|---|---|---|---|---|---|
| 1 | `project_id` | INTEGER | 是 / NULL | FK `projects(id)` ON DELETE RESTRICT；`evidence_version=1` 时必填 | 证据作用域与跨项目隔离；旧行 NULL |
| 2 | `content_fingerprint` | TEXT | 是 / NULL | `vf1:<64hex>`；长度 68；`GLOB 'vf[0-9]:*'` | 核验内容指纹（B 线/核验线，不是 A 线） |
| 3 | `fingerprint_version` | INTEGER | 是 / NULL | `>= 1`；与指纹前缀一致 | 指纹算法版本；当前仅 `1` 有资格 |
| 4 | `fingerprint_input_json` | TEXT | 是 / NULL | 合法 JSON；UTF-8 紧凑 canonical | 指纹哈希的精确原像，保证长期可复核 |
| 5 | `content_snapshot_json` | TEXT | 是 / NULL | 合法 JSON | 构造查询时使用的原始文献字段快照 |
| 6 | `query_snapshot_json` | TEXT | 是 / NULL | 合法 JSON | 实际发送的查询参数与来源（脱敏） |
| 7 | `response_snapshot_json` | TEXT | 是 / NULL | 合法 JSON；成功时必须非空 | 判定相关响应摘要与判定结果 |
| 8 | `response_sha256` | TEXT | 是 / NULL | 64 位小写十六进制 | 原始 HTTP 响应体字节的 SHA-256（不存原文） |
| 9 | `response_bytes` | INTEGER | 是 / NULL | `>= 0` | 原始响应体字节数 |
| 10 | `response_truncated` | INTEGER | 否 / 0 | `CHECK IN (0,1)` | 响应摘要是否发生截断；1 时不得具备证据资格 |
| 11 | `attempt_no` | INTEGER | 是 / NULL | `>= 1` | 同一次查询的第几次 HTTP 尝试（PDR 8.9 每次尝试一条） |
| 12 | `evidence_version` | INTEGER | 否 / 0 | `CHECK IN (0,1)` | 0=历史记录/不具备新规则证据资格（只读展示，不参与 G2/G6）；1=新规则完整结构化证据 |
| 13 | `evidence_error_code` | TEXT | 是 / NULL | — | 证据未达资格的原因码（如 `snapshot_too_large`） |
| 14 | `origin_record_id` | INTEGER | 是 / NULL | FK `verification_records(id)` ON DELETE RESTRICT | 缓存血缘；仅 `local_cache` 可填 |

> 说明：上表实际新增 14 列（含 `evidence_error_code`）；`response_truncated` 有默认值 0，其余可空或默认 0。旧行在迁移后：`response_truncated=0`、`evidence_version=0`，其余全部 `NULL`。

### 2.2 语义约束

- **S-1（必须）** `evidence_version=1` 的行必须同时具备：`project_id`、`content_fingerprint`、`fingerprint_version`、`fingerprint_input_json`、`content_snapshot_json`、`query_snapshot_json`、`attempt_no`。
- **S-2（必须）** `evidence_version=1` 且 `source_type='live_api'` 且 `query_status='success'` 时，还必须有 `match_status`、`response_snapshot_json`、`http_status ∈ 200..299`。
- **S-3（必须）** `evidence_version=1` 且 `query_status != 'success'` 时，`match_status` 必须为 `NULL`。
- **S-4（必须）** `source_type='local_cache'` 且 `evidence_version=1` 时，`origin_record_id` 必须非空；`live_api` 的 `origin_record_id` 必须为 `NULL`。
- **S-5（必须）** `project_id` 必须等于 `reference_id` 所属 `"references".project_id`。
- **S-6（不得）** 旧行（`evidence_version=0`）不得被自动升级；任何新列不得回填。
- **S-6a（必须）** `evidence_version=0` 仅用于历史只读展示；不参与新规则下 G2 或 G6 的成功判定（覆盖、失败解决、来源冲突成功方均不得使用）。
- **S-6b（不得）** 不得通过缓存、迁移、字段回填、批量重算或兼容分支赋予 `evidence_version=0` 记录新资格；新规则生效后必须通过重新实时核验写入 `evidence_version=1` 的有效证据。
- **S-6c（必须）** `evidence_version=0` 行不得作为 `origin_record_id` 的合法 origin（origin 必须 `evidence_version=1`）。
- **S-6d（必须）** `evidence_version` 仅取 0/1；不得新增“2=历史但视为有效”等模糊语义。

### 2.3 零文献、批次计数与列需求结论（裁决 4/5）

| 事项 | 是否需要新增列 | 说明 |
|---|---|---|
| 零文献强制草稿 | 否 | 由现有 `"references"`（属于当前文档版本且 `deleted_at IS NULL`）计数为 0 推导；门禁原因码 `zero_references`；强制披露语句属于报告文案，不落新列。 |
| 批次计数同事务刷新 | 否 | 复用现有 `verification_batches.total_refs/done_refs/failed_refs/unresolved_failures`；编辑/追加/删除/恢复文献时同事务刷新当前批次计数，失败一起回滚；G6 仍实时重算；不新增计数列或脏标记列。 |
| 状态/计数/实际覆盖三重不一致 fail-closed | 否 | 运行时重算与比较即可；不需要新增列或触发器；完整“实际覆盖”在 0005 后按 `vf1` 计算，0005 前第一阶段只做状态门控。 |
| `evidence_version=0` 资格否弃 | 否（语义更新） | 复用 0005 已规划的 `evidence_version` 列；仅明确 0/1 语义，不新增列。 |
| `origin_record_id` | 不变 | 仍为 0005 规划的可空 FK `ON DELETE RESTRICT`；仅 `local_cache` 可填；第一阶段不使用；历史行保持 NULL。 |

- **S-6e（必须）** 第一阶段不得新增任何列/索引/触发器；不得以“过渡”为由新增 `phase1_*` 列，阶段标识只在门禁 detail/报告文案中体现。

---

## 3. 快照字段设计

### 3.1 `content_snapshot_json`（原始内容快照）

用途：证明“当时用的是哪一版文献内容”。保存构造查询时实际使用的原始字段值，不做规范化（规范化结果在 `fingerprint_input_json`）。

```json
{
  "schema": "content_snapshot.v1",
  "reference_id": 12,
  "document_id": 5,
  "project_id": 3,
  "text_source": "confirmed_text",
  "title": "Deep Learning",
  "authors": "LeCun, Y.; Bengio, Y.; Hinton, G.",
  "venue": "Nature",
  "year": 2015,
  "doi": "10.1038/nature14539",
  "raw_text": "LeCun, Y., Bengio, Y. & Hinton, G. Deep learning. Nature 521, 436–444 (2015).",
  "field_sources": {
    "title": "reference.title",
    "authors": "reference.authors",
    "venue": "reference.venue",
    "year": "reference.year",
    "doi": "reference.doi",
    "text": "reference.confirmed_text"
  }
}
```

约束：

- 必须保存参与指纹的全部原始字段；`text_source` 明确是 `confirmed_text` 还是 `raw_text`。
- 如果某字段为空，写 `null`，不得省略键。
- 不保存 API 密钥、Cookie、认证头等敏感信息。
- **体积上限：32 KB（UTF-8）**。超限处理见 3.5。

### 3.2 `fingerprint_input_json`（指纹原像）

用途：保存参与哈希的**规范化后 canonical JSON**，使长期复核不依赖未来 Python/Unicode 版本的规范化行为。

```json
{"domain":"paperproof.verification.fingerprint.v1","fields":{"authors":["lecun","y","bengio","y","hinton","g"],"doi":"10.1038/nature14539","query_kind":"doi","query_value":"10.1038/nature14539","text":"lecun, y., bengio, y. & hinton, g. deep learning. nature 521, 436–444 (2015).","title":"deep learning","venue":"nature","year":2015}}
```

- 该字符串必须**逐字节等于**计算 `content_fingerprint` 时的哈希输入（UTF-8 编码前）。
- 校验方式：`"vf1:" + sha256(fingerprint_input_json.encode("utf-8")).hexdigest() == content_fingerprint`。
- **体积上限：16 KB（UTF-8）**。超限不得截断后计算指纹；超限处理见 3.5。

### 3.3 `query_snapshot_json`（查询快照）

用途：证明实际向哪个来源、用什么参数、第几次尝试发起了查询。

```json
{
  "schema": "query_snapshot.v1",
  "source_name": "Crossref",
  "query_kind": "doi_lookup",
  "query_value": "10.1038/nature14539",
  "endpoint": "https://api.crossref.org/works/10.1038%2Fnature14539",
  "http_method": "GET",
  "attempt_no": 1,
  "timeout_s": 10.0,
  "batch_id": 7,
  "query_time": "2026-12-25T08:00:00.123Z"
}
```

约束：

- 必须脱敏：不得包含 API Key、Authorization、Cookie；`mailto` 等联系信息如必须记录，应使用配置中的公开值或省略。
- 必须记录 `attempt_no`，与列 `attempt_no` 一致。
- **体积上限：8 KB**。

### 3.4 `response_snapshot_json`（响应摘要）

用途：保存判定所需的响应事实与判定结果，使 `match_status` 可解释、可复核。**不保存原始响应体全文**（取舍见 3.6）。

```json
{
  "schema": "response_snapshot.v1",
  "source_name": "Crossref",
  "http_status": 200,
  "content_type": "application/json",
  "request_id": "req-abc123",
  "response_bytes": 18432,
  "response_sha256": "3f7c...（64 位小写十六进制）",
  "raw_body_stored": false,
  "candidate_count": 3,
  "candidates": [
    {
      "source": "Crossref",
      "title": "Deep learning",
      "authors": ["Yann LeCun", "Yoshua Bengio", "Geoffrey Hinton"],
      "year": 2015,
      "venue": "Nature",
      "doi": "10.1038/nature14539",
      "url": "https://doi.org/10.1038/nature14539",
      "type": "journal-article"
    }
  ],
  "decision": {
    "match_status": "matched",
    "confidence": 0.92,
    "conflicts": [],
    "best_candidate_index": 0
  },
  "truncated": false,
  "truncation_reason": null
}
```

约束：

- `candidates` 必须包含参与判定的候选（至少 Top N，当前 `VERIFY_MAX_CANDIDATES=5`），字段与 `_slim_candidate` 对齐并补足判定所需字段。
- `decision.match_status` 必须与 `verification_records.match_status` 一致；`not_found` 必须对应 `candidate_count=0` 且 `query_status='success'`。
- `raw_body_stored=false` 表示原文未入库；`response_sha256` 与 `response_bytes` 仍记录原始响应体摘要，供未来外部归档核对。
- `truncated=true` 时不得具备证据资格；`evidence_error_code` 记录原因。
- **体积上限：128 KB**。超限时按 3.5 处理。

### 3.5 体积上限与超限处理

| 快照 | 上限（UTF-8） | 超限处理 |
|---|---|---|
| `content_snapshot_json` | 32 KB | 不截断参与指纹的字段；若确实超限，记录仍可写入但 `evidence_version=0`、`evidence_error_code='content_snapshot_too_large'`，不具备证据资格 |
| `fingerprint_input_json` | 16 KB | **不得**对输入截断后再算指纹；写入 `evidence_version=0`、`evidence_error_code='fingerprint_input_too_large'`，不具备证据资格 |
| `query_snapshot_json` | 8 KB | 脱敏/裁剪非必要字段（如超长 URL 参数）；仍超限则 `evidence_version=0`、`evidence_error_code='query_snapshot_too_large'` |
| `response_snapshot_json` | 128 KB | 仅保留参与判定的 Top N 候选与判定结果；若仍超限，截断候选长文本并置 `truncated=true`，同时 `evidence_version=0`、`evidence_error_code='response_snapshot_too_large'` |

原则：

- **S-7（必须）** 指纹必须基于完整规范化内容计算，绝不能用截断后的内容计算。
- **S-8（必须）** 超限不得静默；必须写入 `evidence_error_code`，并让该记录在 G6 中按“不具备证据资格”处理。
- **S-9（必须）** 超限记录仍保留 `query_status` 与原始失败/成功语义，但不得被表述为“已取得有效成功”。

### 3.6 是否保存原始 HTTP 响应体：取舍与结论

**结论：0005 不保存原始 HTTP 响应体全文。** 只保存 `response_snapshot_json`（判定相关摘要）+ `response_sha256` + `response_bytes` + `response_truncated`。

| 方案 | 优点 | 缺点 | 结论 |
|---|---|---|---|
| A. 在 `verification_records` 存原始响应体 TEXT/BLOB | 证据最完整；可离线复算 | 单条可达数百 KB～数 MB；SQLite 行膨胀、备份/查询变慢；摘要/全文重复；可能含大量无关元数据；清理与保留策略复杂 | 不采用 |
| B. 摘要快照 + 原文哈希/字节数（本设计） | 体积可控；足以证明“查了什么、返回了什么候选、如何判定”；与现有 Top N 候选模型一致 | 无法从库内重新解析原始全文；哈希只能作承诺，需外部归档才能复核原文 | **采用** |
| C. 外部对象存储/文件保存原文 | 证据完整且不膨胀数据库 | 需新增存储路径、生命周期、权限、备份与引用完整性；本轮无授权 | 未来可选，不在 0005 |

理由：

1. 当前判定只依赖 `_slim_candidate` 的 Top N 候选与字段差异，保存判定相关摘要即可解释结论；
2. 文献元数据是公开数据，但原始响应可能很大且包含与判定无关的内容，入库收益低；
3. 审计级“原文可复核”若将来确有必要，应作为独立设计（如 `storage/evidence/` + 清单 + SHA-256），而不是把大字段塞进主表；
4. `response_sha256` 保留了对原始响应体的承诺，未来若接入外部归档可核对。

---

## 4. `vf1` 指纹规范化算法完整规格

### 4.1 命名空间

| 指纹线 | 载体 | 前缀 | 校验器 | 消费者 | 状态 |
|---|---|---|---|---|---|
| A 线 v0 | `references.edited_fields.confirmed.fingerprint` | `sha256:` | `reference_edit_service.fingerprint` | 内容确认状态、报告“人工确认”列 | 现行 |
| A 线 fp1（提案） | `edited_fields.confirmations[].fingerprint` | `fp1:` | ADR-019 提案校验器 | 内容确认审计 | 未生效 |
| B 线 | `reference_confirmations` | 无 | 无 | 人工复核投影 | 现行，明确无指纹 |
| **核验线** | `verification_records.content_fingerprint` | **`vf1:`** | **本设计 `verification_fingerprint.vf1`** | **G6、事件序列、缓存匹配** | **本设计** |

- **S-10（必须）** 四条线的前缀互不通用；任何比较前必须校验前缀，前缀不符即拒绝比较（fail-closed）。
- **S-11（不得）** 不得把 A 线 `sha256:` 或 `fp1:` 写入 `content_fingerprint`，也不得把 `vf1:` 写入 `edited_fields`。
- **S-12（不得）** 不得用核验指纹推断“用户已确认内容”，也不得用 A 线指纹推断“核验证据有效”。
- **S-13（必须）** B 线当前没有内容指纹；不得从 `verification_records` 反推 B 线事件针对哪一版文字。

### 4.2 参与字段与来源

指纹输入取自“构造查询时实际使用的文献内容”，来源固定如下：

| 字段 | 来源 | 缺失时 |
|---|---|---|
| `title` | `reference.title`，为空时使用查询构造推断的标题 | `null` |
| `authors` | `reference.authors`，为空时使用查询构造推断的作者 | `[]` |
| `venue` | `reference.venue`（**必须参与**） | `null` |
| `year` | `reference.year`，为空时使用查询构造推断的年份 | `null` |
| `doi` | `reference.doi`，为空时使用从 `raw_text` 提取的 DOI | `null` |
| `text` | `confirmed_text` 非空则用它，否则 `raw_text` | `null` |
| `query_kind` | 查询构造得到的 kind（`doi` / `bibliographic`） | `null` |
| `query_value` | 查询构造实际使用的查询值 | `null` |

- **S-14（必须）** `venue` 必须参与指纹；编辑 `venue` 必须导致指纹变化（修补旧 `query_hash` 缺失 `venue` 的缺陷）。
- **S-15（必须）** `text` 同时绑定参考文献原文/确认文本，避免只改原文不改结构化字段时指纹不变。
- **S-16（必须）** 所有字段先按 4.3 规范化，再进入 4.4 的 payload。

### 4.3 规范化步骤

#### 4.3.1 通用文本（`title`、`venue`、`text`、`query_kind`、非 DOI 的 `query_value`）

```text
norm_text(s):
  if s is None: return None
  s = unicodedata.normalize("NFKC", str(s))
  s = re.sub(r"\s+", " ", s).strip()
  s = s.casefold()
  return s if s != "" else None
```

- NFKC 统一全角/半角与兼容字符；
- 所有 Unicode 空白折叠为单个 ASCII 空格并去首尾；
- `casefold` 做大小写无关化；
- 规范化结果为空串时统一为 `null`；原字段不清洗。

#### 4.3.2 作者（`authors`）

```text
norm_authors(s):
  if s is None: return []
  s = unicodedata.normalize("NFKC", str(s))
  s = re.sub(r"\band\b", " ", s, flags=re.IGNORECASE)
  tokens = re.findall(r"[^\W_]+", s.casefold(), flags=re.UNICODE)
  return tokens
```

- 分隔符与标点（`, ; ， ； 、 & . - /` 等）均作为 token 边界；
- 保留作者顺序、保留重复；**不排序、不去重**；
- 连字符、缩写点、分隔符差异归一为同一 token 序列（例如 `LeCun, Y.; Bengio, Y.` 与 `LeCun, Y., Bengio, Y.` 等价）；
- 作者换序必须导致指纹变化；
- CJK 姓名连续字符保留为 token；空白分隔会导致 token 差异，属预期（原文差异）。

#### 4.3.3 DOI（`doi`、`query_value` 当 `query_kind='doi'`）

```text
norm_doi(s):
  if s is None: return None
  s = unicodedata.normalize("NFKC", str(s)).strip().casefold()
  if s == "": return None
  s = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", s)
  s = s.strip().rstrip(".,;:")
  if re.fullmatch(r"10\.\d{4,9}/\S+", s):
      return s
  return "invalid:" + s
```

- 去 `http(s)://doi.org/`、`http(s)://dx.doi.org/`、`doi:` 前缀；
- 去尾部 `.,;:`；
- 合法 DOI 小写保存；非法但非空的 DOI 以 `invalid:` 前缀保留，保证不同非法输入仍产生不同指纹；
- 空/缺失统一为 `null`。

#### 4.3.4 年份（`year`）

- 整数直接使用；
- 字符串去空白后若为纯数字则转整数；否则 `null`；
- 不推断年份，不把 `2020a` 截断为 `2020`。

### 4.4 序列化与哈希

```text
payload = {
  "domain": "paperproof.verification.fingerprint.v1",
  "fields": {
    "authors": norm_authors(authors),
    "doi": norm_doi(doi),
    "query_kind": norm_text(query_kind),
    "query_value": norm_doi(query_value) if query_kind == "doi" else norm_text(query_value),
    "text": norm_text(text),
    "title": norm_text(title),
    "venue": norm_text(venue),
    "year": year_int_or_null
  }
}
canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
fingerprint = "vf1:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()
```

- **S-17（必须）** `fingerprint_input_json` 必须原样保存 `canonical` 字符串。
- **S-18（必须）** `fingerprint_version=1`；未知版本不得按 vf1 重算。

### 4.5 测试向量（评审用）

基准输入：

```text
title   = "Deep Learning"
authors = "LeCun, Y.; Bengio, Y.; Hinton, G."
venue   = "Nature"
year    = 2015
doi     = "10.1038/nature14539"
text    = "LeCun, Y., Bengio, Y. & Hinton, G. Deep learning. Nature 521, 436–444 (2015)."
query_kind  = "doi"
query_value = "10.1038/nature14539"
```

| 向量 | 变更 | 预期指纹 | 说明 |
|---|---|---|---|
| V1 | 基准 | `vf1:9b6fd8c378a3817958c52d5f3687ab8c2cccc9c9b39f1a9eb48bd8a5afbd5c0d` | 基准 |
| V2 | `doi` 改为 `https://doi.org/10.1038/NATURE14539` | 同 V1 | DOI 前缀/大小写归一 |
| V3 | `title` 改为 `"  deep   learning "`，`venue` 改为 `"NATURE"` | 同 V1 | 空白/大小写归一 |
| V4 | `authors` 改为 `"LeCun, Y., Bengio, Y., Hinton, G."` | 同 V1 | 分隔符/标点归一 |
| V5 | `authors` 换序为 `"Hinton, G.; Bengio, Y.; LeCun, Y."` | `vf1:263f6c25ad2050a3b42e8dbf7414cea48f24385f59ab50c91c3de548032c5892` | 作者顺序参与指纹 |
| V6 | `venue` 改为 `"Science"` | `vf1:85a16a810c21ba8fecca1ddb6209544c4604f4bf230307ddf5965ca89439e4d5` | `venue` 参与指纹 |
| V7 | `title` 改为 `"Deep Learning!"` | `vf1:5ddc54ed980d9db56ee81c281857a81f011829e93f80b4154384c81e2ad3d6b0` | 标题实质变化 |
| V8 | `title` 改为全角 `"Ｄｅｅｐ　Ｌｅａｒｎｉｎｇ"` | 同 V1 | NFKC 归一 |

> 说明：以上哈希由本设计规范化规则计算，用于评审对齐；若实现与向量不一致，以本文件规则为准并先修正实现，不得反向修改规则。

### 4.6 计算时机与责任方

| 时机 | 行为 |
|---|---|
| 构造查询时 | 核验服务读取文献行，形成 `content_snapshot_json`；基于同一份内容计算 `vf1` |
| 写入记录时 | 在同一写事务内写入 `content_fingerprint`、`fingerprint_version`、`fingerprint_input_json` 与三类快照；`evidence_version=1` 仅当全部成功 |
| 报告/G6 判定时 | 读取文献当前内容，重新计算当前 `vf1`，与记录中的 `content_fingerprint` 比较；**不重算历史记录的指纹** |
| 缓存读取时 | 用当前 `vf1` + `project_id` 匹配；不得仅用旧 `query_hash` 跨项目匹配 |

- **S-19（必须）** 指纹由应用层核验服务计算；数据库只存储与校验前缀/不变量，不负责计算。
- **S-20（必须）** `fingerprint_input_json` 与 `content_snapshot_json` 必须来自同一次读取；写入后不可更新。
- **S-21（必须）** Unicode 规范化依赖 Python `unicodedata` 版本；实现必须在 `content_snapshot_json` 的元数据中记录 `normalizer_unicode_version`（不参与哈希）用于诊断；若升级 Python 导致规范化结果变化，必须升 `vf2` 并保留 vf1 校验器，不得让旧指纹失效。

### 4.7 版本演进策略

1. `vf1` 冻结后不得修改规范化规则或 payload 结构；任何语义变更必须发布 `vf2:`。
2. 新版本上线后，新记录写 `vf2:` + `fingerprint_version=2`；旧记录保留 `vf1:`，继续用 vf1 校验器验证。
3. **不得**批量重算、改写旧记录；**不得**把 vf1 与 vf2 当作同一指纹比较。
4. 跨版本迁移/映射必须单独设计、单独审批；在获批前，不同版本指纹互不解决失败、互不覆盖。
5. 读取未知前缀（如 `vf9:`）时按“不具备证据资格”处理，只读展示。

### 4.8 防止 A 线 / B 线 / 核验指纹误比较

| 风险 | 防护 |
|---|---|
| 把 `sha256:` 与 `vf1:` 直接比较 | 统一 `require_prefix(value, expected)`；前缀不符抛错/判不通过；测试覆盖 |
| 把 A 线指纹写入核验列 | 写入入口按来源列白名单；数据库 CHECK 限制 `content_fingerprint` 必须以 `vf<digit>:` 开头 |
| 把核验指纹写入 `edited_fields` | A 线写入器只接受 `sha256:` / `fp1:`；核验指纹模块不暴露给 A 线 |
| 报告把“内容已确认”与“核验成功”混为一谈 | 报告字段分离：`content_confirmation` 只读 A 线；`verification_evidence` 只读核验线；不得互相推导 |
| B 线被误认为有指纹 | 保留 `B_LINE_NO_FINGERPRINT_DISCLOSURE`；B 线表不新增指纹列；不得用核验指纹补 B 线 |
| SQL 跨列相等比较 | 代码审查规则：禁止 `edited_fields... == content_fingerprint` 类比较；测试覆盖 |
| 历史 `query_hash` 被当作指纹 | 新判定不使用 `query_hash` 作为证据资格；`query_hash` 仅保留旧记录兼容与展示 |

---

## 5. 缓存来源约束与删除策略

### 5.1 `origin_record_id` 写入规则

- **S-22（必须）** 只有 `source_type='local_cache'` 的新记录可以设置 `origin_record_id`；`live_api`、`demo_data` 必须为 `NULL`。
- **S-23（必须）** `origin_record_id` 指向的记录必须满足：
  1. 存在且 `id != 新记录.id`（禁止自引用）；
  2. `source_type='live_api'`；
  3. `query_status='success'`；
  4. `origin_record_id IS NULL`（禁止链式引用）；
  5. `evidence_version=1` 且 `content_fingerprint` 非空；
  6. `project_id = 新记录.project_id`（禁止跨项目）；
  7. `content_fingerprint = 新记录.content_fingerprint`（同内容）；
  8. `source_name`、`query_kind`、`query_hash` 与新记录一致（同来源同查询）。
- **S-24（不得）** 不得链式引用（缓存→缓存）；不得跨项目引用；不得指向失败记录、演示数据或历史无指纹记录。
- **S-25（必须）** 无法证明来源时（找不到符合条件的 origin），核验服务不得写入新的 `local_cache` 记录；若仅为诊断展示，必须标注“来源无法证明”，且不参与任何成功判定。
- **S-26（必须）** 缓存记录即使来源可证明，也不具备 G6 成功资格（`evidence_version=1` 但 `source_type='local_cache'`，资格判定明确排除）。

### 5.2 删除策略：`ON DELETE RESTRICT` 与参考文献软删除

1. **`origin_record_id`**：外键 `REFERENCES verification_records(id) ON DELETE RESTRICT`。存在缓存引用时，删除原始实时记录会被数据库拒绝。
2. **参考文献删除**：
   - 正常路径只允许软删除：`UPDATE "references" SET deleted_at = ...`，保留 `id`、原编号与全部核验记录；
   - 物理删除仅允许在受控 Demo 重置事务中；
   - 为防止现有 `verification_records.reference_id ... ON DELETE CASCADE` 级联删除证据，新增 `BEFORE DELETE ON "references"` 保护触发器：存在核验记录且非对应项目受控重置时 `RAISE(ABORT)`；
   - 目标 DDL 中把 `reference_id` 外键改为 `ON DELETE RESTRICT`；最小迁移路径不改外键，用触发器兜底（见 7.3）。
3. **批次删除**：目标 DDL 把 `batch_id` 外键改为 `ON DELETE RESTRICT`；最小迁移路径保留现状，但新增触发器禁止删除仍被核验记录引用的批次（受控重置先删记录）。
4. **Demo 重置顺序**：必须调整为先删 `verification_records` 中的 `local_cache` 行（避免 `origin_record_id RESTRICT` 阻断），再删其余核验记录，再删 `"references"`、`verification_batches`；`report_snapshots` 必须先于 `verification_batches` 删除（现有 `report_snapshots.verification_batch_id ON DELETE RESTRICT`）。

---

## 6. 不可变性与删除策略

### 6.1 触发器

| 触发器 | 时机 | 行为 |
|---|---|---|
| `trg_vr_no_update` | `BEFORE UPDATE ON verification_records` | 一律 `RAISE(ABORT, 'verification_records is append-only')` |
| `trg_vr_no_delete` | `BEFORE DELETE ON verification_records` | 非受控重置（或项目不匹配）时 `RAISE(ABORT)` |
| `trg_vr_insert_evidence_required` | `BEFORE INSERT` | `evidence_version=1` 时必需字段缺失则拒绝 |
| `trg_vr_insert_success_rules` | `BEFORE INSERT` | 成功记录必须有 `match_status`、`response_snapshot_json`、2xx `http_status` |
| `trg_vr_insert_failure_rules` | `BEFORE INSERT` | 失败记录 `match_status` 必须为 `NULL` |
| `trg_vr_insert_project_match` | `BEFORE INSERT` | `project_id` 必须与文献所属项目一致 |
| `trg_vr_insert_fingerprint_prefix` | `BEFORE INSERT` | 前缀必须与 `fingerprint_version` 一致 |
| `trg_vr_insert_cache_origin` | `BEFORE INSERT` | 新 `local_cache` 必须有合法 `origin_record_id` |
| `trg_vr_insert_origin_rules` | `BEFORE INSERT` | 来源关联必须满足同项目、同指纹、同来源、非链式、非自引用 |
| `trg_vr_insert_timestamps` | `BEFORE INSERT` | `evidence_version=1` 时 `updated_at = created_at` |
| `trg_refs_no_hard_delete_with_evidence` | `BEFORE DELETE ON "references"` | 存在核验记录且非受控重置时拒绝物理删除 |
| `trg_vb_no_delete_with_records` | `BEFORE DELETE ON verification_batches` | 仍被核验记录引用时拒绝删除 |

同时移除现有 `trg_vr_updated_at`（普通表自动刷新触发器），否则与不可变冲突。

### 6.2 不可变范围

- 禁止 UPDATE 全部列（包括 `batch_id`、`source_type`、`match_status`、快照列）。
- 禁止普通 DELETE；受控 Demo 重置例外，且必须满足 `reset_guard.is_resetting=1` 且 `project_id` 匹配。
- 新行 `updated_at = created_at`；旧行保持原值，不回填。

### 6.3 回滚边界

- **有数据后不可回滚**：只要存在任意 `evidence_version >= 1` 或 `content_fingerprint IS NOT NULL` 或 `origin_record_id IS NOT NULL` 的行，0005 回滚必须拒绝。
- 回滚前必须再次备份；优先通过恢复迁移前备份回滚，而不是 `DROP COLUMN`（SQLite 删列受索引/触发器/FK 限制）。
- 迁移本身在单一事务内执行；失败整体回滚，`user_version` 保持 2304。

---

## 7. 更新后的 DDL 草案

### 7.1 目标结构（新库 / 未来 `schema.sql` 评审用，未执行）

```sql
CREATE TABLE verification_records (
    id                    INTEGER PRIMARY KEY,
    reference_id          INTEGER NOT NULL REFERENCES "references"(id) ON DELETE RESTRICT,
    batch_id              INTEGER REFERENCES verification_batches(id) ON DELETE RESTRICT,
    source_type           TEXT    NOT NULL CHECK (source_type IN ('live_api', 'local_cache', 'demo_data')),
    source_name           TEXT    NOT NULL CHECK (source_name IN ('Crossref', 'OpenAlex')),
    query_kind            TEXT    NOT NULL CHECK (query_kind IN ('doi_lookup', 'bibliographic_search', 'title_search')),
    query_status          TEXT    NOT NULL DEFAULT 'success'
                          CHECK (query_status IN ('success', 'error', 'timeout', 'rate_limited', 'invalid_response')),
    match_status          TEXT    CHECK (match_status IS NULL OR match_status IN ('matched', 'inconsistent', 'not_found', 'needs_review')),
    query_hash            TEXT    NOT NULL,
    query_value           TEXT,
    query_time            TEXT    NOT NULL,
    http_status           INTEGER,
    latency_ms            INTEGER,
    candidates_json       TEXT,
    best_candidate_json   TEXT,
    diff_json             TEXT,
    error_code            TEXT,
    error_message         TEXT,
    created_at            TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at            TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    -- 0005 追加列（顺序与 ALTER TABLE ADD COLUMN 迁移一致）
    project_id            INTEGER REFERENCES projects(id) ON DELETE RESTRICT,
    content_fingerprint   TEXT    CHECK (
                              content_fingerprint IS NULL OR (
                                  length(content_fingerprint) = 68
                                  AND content_fingerprint GLOB 'vf[0-9]:*'
                              )
                          ),
    fingerprint_version   INTEGER CHECK (fingerprint_version IS NULL OR fingerprint_version >= 1),
    fingerprint_input_json TEXT,
    content_snapshot_json TEXT,
    query_snapshot_json   TEXT,
    response_snapshot_json TEXT,
    response_sha256       TEXT    CHECK (
                              response_sha256 IS NULL OR (
                                  length(response_sha256) = 64
                                  AND response_sha256 NOT GLOB '*[^0-9a-f]*'
                              )
                          ),
    response_bytes        INTEGER CHECK (response_bytes IS NULL OR response_bytes >= 0),
    response_truncated    INTEGER NOT NULL DEFAULT 0 CHECK (response_truncated IN (0, 1)),
    attempt_no            INTEGER CHECK (attempt_no IS NULL OR attempt_no >= 1),
    evidence_version      INTEGER NOT NULL DEFAULT 0 CHECK (evidence_version IN (0, 1)), -- 0=历史/不具新规则资格；1=新规则有效证据
    evidence_error_code   TEXT,
    origin_record_id      INTEGER REFERENCES verification_records(id) ON DELETE RESTRICT,
    CHECK (origin_record_id IS NULL OR origin_record_id != id)
);
```

### 7.2 索引清单

```sql
-- 作用域事件序列（失败解决、跨批次判断）
CREATE INDEX idx_vr_scope_time
    ON verification_records(project_id, content_fingerprint, query_time, id);

-- 当前批次逐条覆盖
CREATE INDEX idx_vr_batch_ref
    ON verification_records(batch_id, reference_id, query_status, content_fingerprint);

-- 缓存血缘反查与 RESTRICT 辅助
CREATE INDEX idx_vr_origin
    ON verification_records(origin_record_id)
    WHERE origin_record_id IS NOT NULL;

-- 有效成功事件部分索引（G6 热路径）
CREATE INDEX idx_vr_evidence
    ON verification_records(project_id, content_fingerprint, query_status, source_type, query_time DESC, id DESC)
    WHERE evidence_version = 1;

-- 作用域缓存匹配（替代跨项目 find_cached_success）
CREATE INDEX idx_vr_cache_scoped
    ON verification_records(project_id, content_fingerprint, source_name, query_kind, query_hash, query_time DESC);
```

保留现有 `idx_vr_ref_time`、`idx_vr_cache`、`idx_vr_batch`（旧读取方兼容；新判定不得依赖无项目过滤的 `idx_vr_cache` 路径）。

### 7.3 最小迁移路径草案（若未来 0005 获批；本轮不建文件）

```sql
-- 1) 追加列（全部可空或带安全默认；不修改既有行）
ALTER TABLE verification_records ADD COLUMN project_id INTEGER REFERENCES projects(id) ON DELETE RESTRICT;
ALTER TABLE verification_records ADD COLUMN content_fingerprint TEXT;
ALTER TABLE verification_records ADD COLUMN fingerprint_version INTEGER;
ALTER TABLE verification_records ADD COLUMN fingerprint_input_json TEXT;
ALTER TABLE verification_records ADD COLUMN content_snapshot_json TEXT;
ALTER TABLE verification_records ADD COLUMN query_snapshot_json TEXT;
ALTER TABLE verification_records ADD COLUMN response_snapshot_json TEXT;
ALTER TABLE verification_records ADD COLUMN response_sha256 TEXT;
ALTER TABLE verification_records ADD COLUMN response_bytes INTEGER;
ALTER TABLE verification_records ADD COLUMN response_truncated INTEGER NOT NULL DEFAULT 0 CHECK (response_truncated IN (0, 1));
ALTER TABLE verification_records ADD COLUMN attempt_no INTEGER;
ALTER TABLE verification_records ADD COLUMN evidence_version INTEGER NOT NULL DEFAULT 0 CHECK (evidence_version IN (0, 1));
ALTER TABLE verification_records ADD COLUMN evidence_error_code TEXT;
ALTER TABLE verification_records ADD COLUMN origin_record_id INTEGER REFERENCES verification_records(id) ON DELETE RESTRICT;

-- 2) 索引（见 7.2）
-- 3) 移除旧的 updated_at 自动刷新触发器
DROP TRIGGER trg_vr_updated_at;

-- 4) 创建不可变与不变量触发器（见 7.4）
```

> 说明：SQLite 的 `ALTER TABLE ADD COLUMN` 不能追加表级 `CHECK`（如 `origin_record_id != id`）或修改既有外键；因此最小路径用触发器执行跨列不变量与删除保护，目标 DDL 才把 `reference_id` / `batch_id` 外键改为 `RESTRICT`。若负责人要求数据库层直接使用 `RESTRICT`，需要另立“重建 `verification_records`”迁移并评估风险（表重建、外键关闭、索引/触发器重建、数据拷贝），本轮不建议与 0005 合并。

### 7.4 触发器草案

```sql
-- 不可变：禁止 UPDATE
CREATE TRIGGER trg_vr_no_update
BEFORE UPDATE ON verification_records
BEGIN
    SELECT RAISE(ABORT, 'verification_records is append-only');
END;

-- 不可变：仅受控 Demo 重置允许 DELETE
CREATE TRIGGER trg_vr_no_delete
BEFORE DELETE ON verification_records
WHEN COALESCE((SELECT is_resetting FROM reset_guard WHERE id = 1), 0) = 0
  OR COALESCE(
        OLD.project_id,
        (SELECT r.project_id FROM "references" r WHERE r.id = OLD.reference_id)
     ) IS NOT (SELECT project_id FROM reset_guard WHERE id = 1)
BEGIN
    SELECT RAISE(ABORT, 'verification_records is append-only');
END;

-- evidence_version=1 必需字段
CREATE TRIGGER trg_vr_insert_evidence_required
BEFORE INSERT ON verification_records
WHEN NEW.evidence_version = 1 AND (
    NEW.project_id IS NULL OR NEW.content_fingerprint IS NULL
    OR NEW.fingerprint_version IS NULL OR NEW.fingerprint_input_json IS NULL
    OR NEW.content_snapshot_json IS NULL OR NEW.query_snapshot_json IS NULL
    OR NEW.attempt_no IS NULL
)
BEGIN
    SELECT RAISE(ABORT, 'evidence_version=1 requires complete evidence fields');
END;

-- 成功记录规则
CREATE TRIGGER trg_vr_insert_success_rules
BEFORE INSERT ON verification_records
WHEN NEW.evidence_version = 1 AND NEW.query_status = 'success' AND (
    NEW.match_status IS NULL OR NEW.response_snapshot_json IS NULL
    OR NEW.http_status IS NULL OR NEW.http_status NOT BETWEEN 200 AND 299
)
BEGIN
    SELECT RAISE(ABORT, 'success evidence requires match_status, response snapshot and 2xx');
END;

-- 失败记录规则
CREATE TRIGGER trg_vr_insert_failure_rules
BEFORE INSERT ON verification_records
WHEN NEW.evidence_version = 1 AND NEW.query_status != 'success' AND NEW.match_status IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'failed query must not carry match_status');
END;

-- 项目归属
CREATE TRIGGER trg_vr_insert_project_match
BEFORE INSERT ON verification_records
WHEN NEW.evidence_version = 1 AND NEW.project_id IS NOT (
    SELECT r.project_id FROM "references" r WHERE r.id = NEW.reference_id
)
BEGIN
    SELECT RAISE(ABORT, 'verification project_id mismatch');
END;

-- 指纹版本前缀一致
CREATE TRIGGER trg_vr_insert_fingerprint_prefix
BEFORE INSERT ON verification_records
WHEN NEW.evidence_version = 1 AND (
    NEW.content_fingerprint IS NULL OR NEW.fingerprint_version IS NULL
    OR substr(NEW.content_fingerprint, 1, 4) != 'vf' || NEW.fingerprint_version || ':'
)
BEGIN
    SELECT RAISE(ABORT, 'fingerprint prefix/version mismatch');
END;

-- 新缓存必须有来源
CREATE TRIGGER trg_vr_insert_cache_origin
BEFORE INSERT ON verification_records
WHEN NEW.evidence_version = 1 AND NEW.source_type = 'local_cache'
 AND NEW.origin_record_id IS NULL
BEGIN
    SELECT RAISE(ABORT, 'new local_cache record requires origin_record_id');
END;

-- 来源关联规则（非链式、同项目、同指纹、同来源、同查询、非自引用）
CREATE TRIGGER trg_vr_insert_origin_rules
BEFORE INSERT ON verification_records
WHEN NEW.origin_record_id IS NOT NULL AND (
    NEW.source_type != 'local_cache'
    OR NEW.origin_record_id = NEW.id
    OR NOT EXISTS (
        SELECT 1 FROM verification_records o
         WHERE o.id = NEW.origin_record_id
           AND o.source_type = 'live_api'
           AND o.query_status = 'success'
           AND o.origin_record_id IS NULL
           AND o.evidence_version = 1
           AND o.project_id = NEW.project_id
           AND o.content_fingerprint = NEW.content_fingerprint
           AND o.source_name = NEW.source_name
           AND o.query_kind = NEW.query_kind
           AND o.query_hash = NEW.query_hash
    )
)
BEGIN
    SELECT RAISE(ABORT, 'invalid origin_record_id');
END;

-- 时间戳（新证据行）
CREATE TRIGGER trg_vr_insert_timestamps
BEFORE INSERT ON verification_records
WHEN NEW.evidence_version = 1 AND NEW.updated_at IS NOT NEW.created_at
BEGIN
    SELECT RAISE(ABORT, 'new evidence row must have updated_at = created_at');
END;

-- 删文献不得级联删核验记录（最小路径兜底）
CREATE TRIGGER trg_refs_no_hard_delete_with_evidence
BEFORE DELETE ON "references"
WHEN EXISTS (SELECT 1 FROM verification_records vr WHERE vr.reference_id = OLD.id)
 AND (
    COALESCE((SELECT is_resetting FROM reset_guard WHERE id = 1), 0) = 0
    OR OLD.project_id IS NOT (SELECT project_id FROM reset_guard WHERE id = 1)
 )
BEGIN
    SELECT RAISE(ABORT, 'reference has verification evidence; soft delete required');
END;

-- 批次仍被核验记录引用时不得删除
CREATE TRIGGER trg_vb_no_delete_with_records
BEFORE DELETE ON verification_batches
WHEN EXISTS (SELECT 1 FROM verification_records vr WHERE vr.batch_id = OLD.id)
BEGIN
    SELECT RAISE(ABORT, 'verification batch has records; delete records first');
END;
```

> 注：`trg_vr_insert_project_match` 在 `reference_id` 不存在时 `IS NOT` 结果为真（NULL 比较），会拒绝，符合 fail-closed。`trg_vr_insert_origin_rules` 中 `NEW.id` 在自增插入时为 NULL，`= NEW.id` 不成立；显式指定 id 的自引用会被拒绝。

### 7.5 兼容性：0 行新库与已有行旧库

| 场景 | 行为 |
|---|---|
| 新库（0 行） | 目标 DDL 建表；所有新列按定义；无历史行；触发器从建库起生效 |
| 旧库（已有行） | `ALTER TABLE ADD COLUMN` 后：`evidence_version=0`、`response_truncated=0`，其余新列 `NULL`；既有行不被 UPDATE；触发器的 `evidence_version=1` 条件不触发，旧行保持合法；历史行只读展示、不参与新规则 G2/G6 |
| 旧代码在迁移后继续写入 | 旧 `insert_record` 不写新列 → 新行 `evidence_version=0`、新列 NULL；可写入但不具备证据资格；G6 不通过（fail-closed）；属于过渡期预期 |
| 新代码写入 | 所有新记录写 `evidence_version=1` 与完整快照；`live_api` 成功记录具备证据资格；`local_cache` 必须带 `origin_record_id` |
| 历史 `trg_vr_updated_at` | 迁移时删除；历史行 `updated_at` 保持原值；新行由应用写 `updated_at=created_at` |
| 旧 `find_cached_success` | 仍按旧 `query_hash` 查询；新规则要求按 `project_id + content_fingerprint` 查询；旧查询结果不得用于 G6 资格判定 |

---

## 8. 迁移与回滚风险

### 8.1 风险清单

| 风险 | 影响 | 缓解 |
|---|---|---|
| 加列期间有写入 | 半迁移/锁冲突 | 停写、备份、单事务执行、`BEGIN IMMEDIATE`；失败整体回滚 |
| 外键无法在最小路径改 `RESTRICT` | 物理删除文献仍可能触发 CASCADE | 删除保护触发器兜底；正常路径只允许软删除；目标 DDL 再改 FK |
| 删除保护触发器误伤测试/重置 | 测试中直接删文献失败 | 受控重置走 `reset_guard` 并先删核验记录；测试需显式使用软删除或 guard；本轮不改测试 |
| 移除 `trg_vr_updated_at` | 依赖该触发器的测试/行为变化 | 迁移前检索引用；新行应用层保证 `updated_at=created_at` |
| `origin_record_id RESTRICT` 阻断删除原始记录 | 重置顺序错误导致失败 | 重置先删 `local_cache` 行，再删其余核验记录；设计已明确顺序 |
| 新代码未同步写入证据字段 | 新记录 `evidence_version=0`，G6 永久草稿 | 实施时同事务写入；加触发器/测试校验；过渡期明确披露 |
| Python/Unicode 版本变化导致 vf1 重算不一致 | 当前内容指纹漂移 | 保存 `fingerprint_input_json`；记录 `normalizer_unicode_version`；升级时升 vf2 |
| 旧代码 `query_hash` 与新指纹并存 | 误把 `query_hash` 当指纹 | 代码隔离；测试覆盖；G6 只认 `content_fingerprint` |

### 8.2 迁移前置检查（若未来获批）

1. 备份数据库（`VACUUM INTO` 或等价）；确认正式库/运行库/备份的只读边界。
2. 检查 `PRAGMA user_version = 2304`，`verification_records` 现有列与触发器（尤其 `trg_vr_updated_at`）。
3. 统计 `verification_records` 行数、现有 `source_type` 分布、是否存在 `origin_record_id` 同名冲突。
4. 检查是否有代码/测试依赖 `verification_records` 可 UPDATE/DELETE。
5. 确认 `reset_guard` 存在且唯一行预置。

### 8.3 回滚风险与限制

- 回滚脚本必须检查新证据数据：存在任一 `evidence_version >= 1`、`content_fingerprint IS NOT NULL`、`origin_record_id IS NOT NULL` 即拒绝回滚。
- 优先恢复迁移前备份；`DROP COLUMN` 需先删索引/触发器，且受 SQLite 版本与外键限制，风险高。
- 迁移失败（事务内）自动回滚，`user_version` 保持 2304；不得手工改版本号。

---

## 9. 本轮未做与待批准事项

- 未创建 `database/migrations/0005_*.sql`；未修改 `database/schema.sql`。
- 未修改任何 `.py` / 测试；PDR 正文仅按负责人明确指示修改 12.6 L1455（G2 行），其余未改。
- 未连接任何数据库，未执行任何 DDL。
- 第一阶段（仅批次状态门控）不需要任何新列，可先于 0005 实施，但需另行授权；当前阶段不得宣称已完成内容级证据资格验证。
- 待批准：本 Schema 设计、Addendum 05、是否以及何时执行 0005 迁移、是否采用最小迁移路径或表重建路径、是否新增外部原始响应归档（未来选项）。

---

## 10. 修订记录

| 版本 | 日期 | 说明 |
|---|---|---|
| v1 DRAFT | 2026-12-25 | 首版 Schema 设计草案：14 个新增列、快照、指纹、缓存血缘、不可变触发器与迁移/回滚草案。 |
| v2 DRAFT | 2026-12-25 | 按第二轮裁决更新：明确 `evidence_version` 0/1 语义与历史资格否弃；补充零文献/计数/三重不一致无需新增列；新增“第一阶段不需要任何新列”范围界定；确认 `origin_record_id` 不变；记录 PDR L1455 修改边界。 |
