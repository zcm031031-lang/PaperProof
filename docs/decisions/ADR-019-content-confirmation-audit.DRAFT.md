# ADR-019 · 内容确认审计模型与 fp1 指纹（草案 v1，待批准）

- **状态：** 草案，整体待批准；**本轮只做设计，未实施任何代码**
- **关联决策：** Q1（A′ 过渡）、Q2（可选理由）、Q3（版本化指纹）、Q8（Demo 身份）
- **关联文档：** `PaperProof_2.3_PDR_Addendum_03.DRAFT.md`（容器/Demo 归档/作者/重跑/DOI 规则）、`PaperProof_2.3_PDR.md` 第 11 章（D7）、12.1、8.13、8.15、14.1
- **不变更范围：** 不改 PDR 与 Addendum-01、不改 D7/D8/D9/D10、不改 Schema/迁移、**不启用或修改** `reference_confirmations`、不新增 ADR-020（D2 未获批）

---

## 1. 问题与背景

0.3 的“确认当前书目信息”把结果写在 `references.edited_fields.confirmed`（单值），再次确认会覆盖上一枚指纹，无法回答“谁在何时确认了什么内容”。同时 PDR 的 `reference_confirmations` 是 **D7 机器结论确认**的追加式审计表，其 `confirmed_status` 只允许 `matched/inconsistent/needs_review`，与“书目内容确认”不是同一语义。

本 ADR 决定：**内容确认（A）与机器结论确认（B）是两条互不写入的事件流**；过渡期 A 以 A′（应用层追加数组）承载，目标态为独立追加式表（D2，另行审批）。

---

## 2. 决策记录

### D-01 两条事件流严格隔离

| 维度 | A 内容确认（本 ADR） | B 机器结论确认（D7，不变） |
| --- | --- | --- |
| 回答的问题 | “我确认这条书目信息以此为准” | “我确认/质疑机器的匹配结论” |
| 写入载体 | `references.edited_fields.confirmations`（A′） | `reference_confirmations`（追加式表） |
| 状态域 | 不需要状态 | `matched/inconsistent/needs_review` |
| 投影 | `edited_fields.confirmed` | `references.human_review_status` |
| 理由 | 可选（Q2 枚举） | 必填 ≥10 字符（11.4） |
| 身份 | `actor_mode` + `actor_label`（Demo 必须含“演示”） | 同左（11.5） |

禁止：用 A 写 `human_review_status`；用 B 表达“书目内容已确认”；两者互相读取作为前提。

### D-02 A′ 的承载与唯一写入口

- 载体：`references.edited_fields.confirmations`（数组），容器规则见 Addendum-03 §1。
- 唯一写入口：`reference_edit_service.confirm_reference`（确认追加）与 `save_reference_fields`（仅保留，不追加、不删除）。
- 其他任何模块不得直接改 `edited_fields`；Repository 的 `update_editable_fields` 只接受 Service 组装好的整串。
- 普通编辑必须原样保留 `confirmations` 与 `confirmations_meta`；写回前断言事件数量未变，否则中止事务。

### D-03 事件模型（字段、类型、冗余审查）

| 字段 | 类型 | 必需 | 语义 | 冗余/重叠审查结论 |
| --- | --- | --- | --- | --- |
| `event_id` | UUID4 hex | 是 | 事件唯一标识 | 与 `seq` 不重叠：一个全局唯一、一个同文献内有序 |
| `seq` | int ≥1 | 是 | 同文献内单调序号 | 与 `previous_event_id` 部分重叠（都能定位前驱），但 `seq` 支持稳定排序与重复检测，保留两者 |
| `at` | UTC `…Z` 毫秒 | 是 | 事件时间 | 不得与 `updated_at` 混用（后者会被后续写入刷新） |
| `actor_role` | `student`/`teacher` | 是 | 操作角色 | 白名单校验；越界拒绝 |
| `actor_mode` | `demo`/`authenticated` | 是 | 身份模式 | 当前仅 `demo`；服务端取值，不由前端传入 |
| `actor_label` | string | 是 | 展示标识 | 与 `actor_mode` 部分重叠（demo 时固定含“演示”），因 D7 11.5 要求而保留；**不得**写虚构真实身份 |
| `is_demo_project` | bool | 是 | 事件时点 `projects.is_demo` 快照 | 与 `actor_mode` 不重叠：前者是项目属性，后者是操作身份 |
| `reason_code` | 枚举/null | 否 | 用户操作说明 | Q2；枚举固定为四个值 |
| `reason_note` | string/null | 否 | 补充说明 | 仅 `other` 时有意义；上限 200 字符，超长报错 |
| `confirmed_fields` | string[] | 是 | 本次确认覆盖的字段集合 | 与 `snapshot` 键集合一致（见 D-06）；两者不是冗余：一个表达范围，一个表达值 |
| `snapshot` | object | 是 | 被确认字段的原值 | 与 `fingerprint_input` 部分重叠：snapshot 是原值，input 是规范化结果；规范化规则会演进，故都必须保留 |
| `fingerprint` | string | 是 | `fp1:<64hex>` | 与 `fingerprint_version` 冗余（前缀即版本），保留以显式校验、防止前缀被误改 |
| `fingerprint_version` | int | 是 | 1 | 同上 |
| `fingerprint_input` | string | 是 | 规范化 JSON | 保证长期可验证；无它则升级后历史不可解释 |
| `previous_event_id` | string/null | 是 | 前一事件 id | 与 `seq` 不互替：seq 表达顺序，previous 表达链；首条为 `null` |

**缺失项（有意不加）**：`event_type`（当前只有“确认”一种事件；若未来出现“撤销确认/重新确认”，须先批准再增，见 §9 R-3）；`superseded_by`（可由“下一条事件”派生，不落库）。

### D-04 并发、事务与链一致性

1. 全部写入在 `db.write_transaction`（`BEGIN IMMEDIATE`，单写者串行，Addendum-01 R8）内完成：读当前行 → 校验 → 追加 → 写回。
2. 乐观锁：`UPDATE "references" … WHERE id=? AND deleted_at IS NULL AND updated_at=?`；`updated_at` 为毫秒精度 UTC 字符串（`_now_iso()`）。
3. 两个并发确认：第二个写者等待第一个提交后，其 `expected_updated_at` 已不匹配 → `rowcount=0` → 抛 `ReferenceStateStaleError`；**不自动重试**（避免重复事件），页面提示“已被其他操作修改，请刷新后重载再确认”。
4. `seq = last.seq + 1` 在事务内生成；`previous_event_id` 必须等于最后一条事件的 `event_id`；不相等即中止（防乱序/篡改）。
5. 确认与编辑并发：同一机制；编辑写回前断言 `len(confirmations)` 未变。
6. 不新增锁、不引入队列、不改事务框架。

### D-05 完整性与异常处理

| 情况 | 行为 |
| --- | --- |
| `edited_fields` 为空/NULL | 视为无历史，正常新建 |
| JSON 解析失败 / 顶层非对象 / `confirmations` 非数组 | **拒绝写入**（编辑与确认都拒绝）；保留原始字符串；页面报“确认历史损坏，已阻止写入”；提供只读原文查看 |
| 事件缺 `event_id/at/fingerprint/fingerprint_version/seq` | 视为损坏；只读展示；禁止追加 |
| `seq` 重复、`previous_event_id` 断链 | 只读展示“事件链校验失败（第 N 条）”；禁止追加 |
| `sha256(fingerprint_input) != fingerprint` | 标记 `tampered`；禁止追加；不影响当前内容状态计算，但页面必须提示 |
| 事件数 > 200 或总长 > 256 KB | 拒绝追加，提示“请先归档”；**不截断旧事件** |
| `format_version > 1` | 只读；禁止降级写入 |

**禁止**：解析失败后返回空对象继续追加；自动备份后重建；删除“坏事件”。

### D-06 fp1 指纹规范（覆盖本次确认的全部字段）

#### D-06.1 覆盖范围

- `confirmed_fields` ⊆ `{confirmed_text, title, authors, venue, year, doi}`，非空、去重、排序后写入。
- `snapshot` **恰好**包含 `confirmed_fields` 中的字段（不多不少）。
- `fingerprint_input` 由 `confirmed_fields + snapshot` 独立重建，不依赖 `references` 当前行。
- 未纳入 `confirmed_fields` 的字段**不得**被描述为“已获得可验证确认”。

#### D-06.2 规范化

| 字段 | 规则 | 空值 |
| --- | --- | --- |
| `title` / `venue` / `confirmed_text` | NFKC → strip → 连续空白折叠为单空格 | `None`/`""`/纯空白 → `null` |
| `authors` | 按 `[,;，；、]` 或 `" and "` 切分 → 每段同上规范化 → 去空段 → **保持原顺序、不去重** | 无 → `[]` |
| `year` | `int` | `null` |
| `doi` | NFKC → 去 `http(s)://(dx.)?doi.org/` 与 `doi:` 前缀 → 匹配 `10.\d{4,9}/\S+` → 去尾 `.,;:` → 小写 | `null` |

- 指纹用 **NFKC**（变音字面区分）；作者匹配用 NFKD（Addendum-03 §3.1）。两者不得互换。
- `None`、缺失、空串在指纹层等价为 `null`；存储层不清洗原值。

#### D-06.3 确定性序列化与哈希

```
payload = {"fields": sorted(confirmed_fields), "values": {字段: 规范化值}}
canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
fingerprint = "fp1:" + sha256(canonical.encode("utf-8")).hexdigest()
```

- 键必须显式写出（不允许省略未确认字段以外的键，也不允许把未确认字段写为 null）。
- 禁止浮点、本地化数字、时区依赖。

#### D-06.4 可复现示例（Python 3.11.9 实算）

| # | 场景 | `confirmed_fields` | 规范化输入（canonical） | fp1 |
| --- | --- | --- | --- | --- |
| F1 | 六字段全确认 | 全部 | `{"fields":["authors","confirmed_text","doi","title","venue","year"],"values":{…}}` | `fp1:68d2c2132a0c0e6290bcc2524dc55c72b9e5a9c270ec2ce65dc7c72cd01d8f29` |
| F2 | 只确认标题 | `["title"]` | `{"fields":["title"],"values":{"title":"Deep learning"}}` | `fp1:b249bf79a6cb072cdfdb2cce6cdf61b7c61ed35681542aa82615d110852243ee` |
| F3 | 确认标题+年份（范围不同 → 值同也不同指纹） | `["title","year"]` | `{"fields":["title","year"],"values":{"title":"Deep learning","year":2015}}` | `fp1:7275d962e7273ec920b4bd099c1c9a04b0e73b77eb96bcf7536d7e0de39ef7d3` |
| F4 | 标题+作者（原序） | `["title","authors"]` | `{"fields":["authors","title"],"values":{"authors":["LeCun Y","Bengio Y","Hinton G"],"title":"Deep learning"}}` | `fp1:dc053f2623e72f704d180546fa5cb29effafa16e6848e88f6178a685bad3aa85` |
| F5 | 标题+作者（换序） | 同上 | 作者数组 `["Hinton G","Bengio Y","LeCun Y"]` | `fp1:57ff63a9a214ff1c92270c08872f3463ed43f3ff3df02ecaf54c6b657af079ae` |
| F6 | `venue` 空串/纯空白 | `["title","venue"]` | `{"fields":["title","venue"],"values":{"title":"Deep learning","venue":null}}` | `fp1:25e6f3e31d759a9d7815250dfe204396b3da89a50aa0eb4049507782c642362e` |
| F7 | DOI URL 前缀+大写 | `["title","doi"]` | `{"fields":["doi","title"],"values":{"doi":"10.1038/nature14539","title":"Deep learning"}}` | `fp1:f023fb8127fa15c47e76d015329ba63204fc5d0687bb2a0d940fc40519420ee4` |
| F8 | 全角字母 + 全角空格 | `["title"]` | 同 F2 | `fp1:b249bf79a6cb072cdfdb2cce6cdf61b7c61ed35681542aa82615d110852243ee` |
| F10 | 篡改（`Deep learninx`） | `["title"]` | `{"fields":["title"],"values":{"title":"Deep learninx"}}` | `fp1:e2dc35e7aa35c526f106d9c6fbc25faa1b2e58fa8e0892909185953549d4f4da` |

**验证失败示例**：把 F2 的指纹当作 `["title","year"]` 的指纹来核对 F3 的输入 → 不相等（范围不同即不同指纹）；把 F1 的指纹用于 F10 输入 → 不相等（内容被篡改）。两者都必须显示“指纹校验失败”，不得自动修复。

#### D-06.5 v0 兼容

- v0 现行算法（`reference_edit_service.py:51-63`）：`sha256(json.dumps({confirmed_text,title,authors,venue,year,doi}, ensure_ascii=False, sort_keys=True))`，前缀 `sha256:`，无规范化、作者为整串。
- 读取到 `sha256:` 前缀 → 用 v0 规则验证；读取到 `fp1:` → 用 D-06.3。
- **不得**用 fp1 重算替代 v0 判定；升级不得使历史确认失效；v0 无法验证时标记 `legacy_unverified`，不自动修复、不覆盖。
- 示例对照（同一内容）：v0 = `sha256:31f40357834203c9fb2907c23706acf789b7bbc5961b6fd40ce76cde5398cb2d`；fp1（六字段全确认）= F1 值。两者不同属预期。

#### D-06.6 未来升级

`fp2` 需同时保留 fp1 与 v0 验证器，并在事件中同时写 `fingerprint_version=2` 与 `fingerprint_input`；禁止批量重算改写历史。

### D-07 边界声明（必须出现在界面与文档）

1. 内容确认 **不代表**文献真实存在，也不代表元数据已被外部证明。
2. 机器核验成功 **不代表**引用内容支持论点。
3. 角色标记（学生/教师/演示）**不代表**真实身份认证；当前无登录。
4. A′ 是**应用层追加**，不是数据库级不可变审计；`previous_event_id` + `fingerprint` **不**构成密码学意义上的不可篡改审计链（无签名、无外部锚定、数据库层不禁止改写）。
5. 确认历史 **不得**被后续编辑覆盖；新文档版本 **不得**继承旧确认。

### D-08 目标态（不启动）

独立追加式表（D2）需另提 ADR-020 并审批；本 ADR 不创建、不预置 DDL、不改 Schema。

---

## 3. 与 D7 的关系（严格隔离）

| 检查项 | 结论 |
| --- | --- |
| 是否写 `reference_confirmations` | 否 |
| 是否写 `references.human_review_status` | 否 |
| 是否复用 `confirmed_status` 三值 | 否 |
| 是否改 D7 事务伪代码/理由校验/历史保护 | 否 |
| 是否把 A 说成 D7 的一部分 | 否（本 ADR 明确 A 不在 D7 覆盖范围） |
| 是否把 A 说成“审计级不可变” | 否（D-07-4） |

---

## 4. 后果

**正面**：确认历史可查、可校验、可按范围解释；旧指纹不被破坏；与 D7 不冲突；不改 Schema 即可过渡。

**负面/代价**：无数据库级不可变；`edited_fields` 体积增长；需维护 v0/fp1 双验证器；需要 Addendum-03 与负责人批准才能落地；作者规则收紧会使 `needs_review` 增多。

---

## 5. 未解决与风险

| # | 风险 | 处理 |
| --- | --- | --- |
| R-1 | `format_version` 与 DB 版本被误用 | Addendum-03 §1.3 已明确；实现注释必须引用 |
| R-2 | `title_*` 未纳入确认范围 | 当前 UI 不可编辑；若未来开放，需 `fp2` 与新增 `confirmed_fields` 取值 |
| R-3 | 无“撤销确认”事件 | 需先批准 `event_type`，本轮不做 |
| R-4 | 事件体积上限 | 200 条 / 256 KB 为待批参数 |
| R-5 | 无签名，无法防有权限者改写 | 明确定位；D2 与报告快照（12.5）才是后续锚点 |
| R-6 | Demo 归档未实现 | 规范先行，本轮不写代码 |

---

## 6. 本 ADR 不包含

- 任何代码改动、Schema 改动、迁移、测试改动；
- `reference_confirmations` 的启用或扩展；
- D2 的表结构与迁移（须 ADR-020 单独审批）；
- DOI 判定修复与自动重跑的实现步骤（见修订说明中的“两项违规修复方案”，仍需批准后执行）。
