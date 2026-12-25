# PaperProof 2.3 PDR 受控增量修订 · Addendum 03（草案 v1，待批准）

- **修订编号：** Addendum-03
- **状态：** **草案，整体待批准**。批准前不得按本文件实施任何代码或数据写入
- **关联决策：** Q1（A′ 内容确认历史）、Q2（可选理由）、Q4（编辑后自动重跑）、Q5（字段级合并）、Q7（作者判定收紧）、Q8（Demo 身份）
- **关联文档：** `docs/decisions/ADR-019-content-confirmation-audit.DRAFT.md`（事件模型与 fp1 指纹）、`docs/reviews/PaperProof_decision_resolution.md`（决策记录）、`docs/reviews/PaperProof_decision_resolution_revision_notes.md`（本轮修订说明）
- **不变更范围：** 冻结 `PaperProof_2.3_PDR.md` 正文、Addendum-01、ADR-008~015、D7/D8/D9/D10/G1/G6/O10、数据库 Schema 与迁移、`reference_confirmations` 表语义、引用格式支持范围、Finding/说明/复核/报告功能
- **性质：** 受控增量修订（与 Addendum-01 同性质）。本文件只增补条款，**不修改** PDR 原文；若与本文件冲突，以“批准后的最近版本”为准，未批准前以 PDR 原文为准

> 说明：本文件所有条款均为**提案**。文中的“必须/不得”描述的是“若本 Addendum 获批，则实施时必须遵守”，不代表当前已生效规则。

---

## 0. 背景与差异总表

| # | PDR 条款 | PDR 原文要点 | A′/Q1–Q8 需要 | 本 Addendum 处理 | 状态 |
| --- | --- | --- | --- | --- | --- |
| D-1 | 8.5 `edited_fields`（L856） | “JSON：被修改字段名” | 承载追加式确认事件、快照、指纹与理由 | §1 重定义为“带版本标识的结构化容器”，保留旧格式兼容 | 待批准 |
| D-2 | 14.1 Demo 重置（L1529–1534） | 归档 4 张审计表后按序删除 | A′ 历史位于 `references.edited_fields`，不在归档清单 | §2 补归档/恢复/重置三阶段与清单 | 待批准 |
| D-3 | 12.1-3（L1397） | “作者明确冲突不能被标题相似度抵消” | 需要可判定的“明确冲突/信息不足/明确同一人” | §3 给判定表与聚合规则 | 待批准 |
| D-4 | 5.2（L248） | “须重跑相应元数据核验” | 未写自动/手动、失败与中断 | §4 两阶段时序与状态表 | 待批准 |
| D-5 | 12.1-7（L1401） | “DOI 不同但标题、作者高度相似 → needs_review” | 明确“双方 DOI 均存在且不同”一律不得 `inconsistent` | §5 DOI 冲突规则 | 待批准 |
| D-6 | 12.1-11（L1405） | DOI 一致、主标题符、副标题差异 → `needs_review` | 与 D-5 同一规则族，需并列说明 | §5.3 | 待批准 |
| D-7 | 12.3（L1414–1424） | DOI 强键、取字段更完整者、冲突记 `diff_json` | 字段级合并细则（不设全局赢家） | §6 合并细则（与 ADR-019 §6 配合） | 待批准 |
| D-8 | 8.15（L1121–1127） | 追加式审计表清单 | A′ 不在清单内 → 不得称审计级 | §1.6 明确限制 | 无需改 PDR，属解释性声明 |
| D-9 | 12.6 G2（L1455） | 每条有效文献至少一次 `query_status='success'` 或已完成回退 | “信息不足”无法产生 success | §4.4 提为待裁决项，本 Addendum 不擅自放宽 | **待负责人裁决** |

---

## 1. R-A：`edited_fields` 结构化容器（解决 PDR 8.5 冲突）

### 1.1 现定义与实际差异

PDR 8.5（L856）把 `edited_fields` 定义为“JSON：被修改字段名”，而 0.3 实现（`services/reference_edit_service.py:166-190`、`242-263`）实际写入：

```json
{"fields": ["title"], "at": "…", "role": "student", "previous": {"title": "…"}, "change_count": 2, "confirmed": {"at": "…", "role": "student", "fingerprint": "sha256:…"}}
```

差异有三点：① 不只是“字段名”，而是“字段名 + 时间 + 角色 + 前值 + 计数 + 确认投影”；② 无版本标识，无法安全演进；③ A′ 还要追加 `confirmations` 数组。**结论：现状已超出 8.5 字面范围，属 [规范存在歧义]，需本 Addendum 收口，而不是把现状当作规范。**

### 1.2 最小修订：版本化容器

`edited_fields` 定义为“UTF-8 JSON 对象”，允许的顶层键：

| 键 | 类型 | 引入版本 | 说明 |
| --- | --- | --- | --- |
| `format_version` | int | 本 Addendum | **容器格式版本**，当前 `1`。**不是**数据库 `user_version`/`SCHEMA_VERSION`（后者为 2302），二者无关，禁止互相推导 |
| `fields` | string[] | 0.3（沿用） | 最近一次编辑涉及的字段名，排序后写入 |
| `at` / `role` / `change_count` / `previous` | 沿用 | 0.3 | 语义不变，保留以兼容现有读取方 |
| `confirmed` | object | 0.3（沿用） | 最近一次确认的投影：`at/role/fingerprint/fingerprint_version/event_id` |
| `confirmations` | object[] | 本 Addendum | 追加式确认事件，结构见 ADR-019 §3 |
| `confirmations_meta` | object | 本 Addendum | `count/last_event_id/last_fingerprint/last_confirmed_at`，**派生**字段，可由 `confirmations` 重算 |

约束：

1. 未知顶层键**保留**，不得因写入而丢弃（前向兼容）。
2. `format_version` 只增不减；缺失即视为 legacy（见 1.4）。
3. `confirmations` 与 `confirmations_meta` 只能由 `reference_edit_service.confirm_reference` 追加，其他任何写 `edited_fields` 的路径必须原样保留。
4. `confirmed` 必须始终等于 `confirmations` 最后一项的投影（若两者不一致，以 `confirmations` 为准，并在读取时标记 `projection_mismatch`，不得静默改写）。
5. 单文献上限：`confirmations` ≤ 200 条、`edited_fields` 总长 ≤ 256 KB（**待批参数**，见 §7）。

### 1.3 `format_version` 与数据库版本的区别（必须写入实现注释与文档）

| 概念 | 取值 | 归属 | 变更方式 |
| --- | --- | --- | --- |
| `format_version` | 1 | JSON 容器内部 | 由本 Addendum 及其后续版本定义 |
| `user_version` / `SCHEMA_VERSION` | 2302 | SQLite 数据库 | 由迁移脚本（15 章）定义 |

二者**不得**互相校验、不得用 `format_version` 推导是否需要迁移。

### 1.4 旧数据读取与兼容（legacy v0）

| 读到的形态 | 归类 | 读取行为 | 写入行为（编辑） | 写入行为（确认） |
| --- | --- | --- | --- | --- |
| `NULL` / 空串 | 无历史 | 视为“无编辑、无确认” | 新建对象，写 `format_version=1` | 新建对象 + 追加首事件 |
| 合法 JSON 对象，无 `format_version` | legacy v0（0.3 形态） | **按原样读取**：`fields/at/role/previous/change_count/confirmed` 均可用；`confirmed.fingerprint` 以 `sha256:` 前缀按 v0 规则验证（ADR-019 §5.4） | 保留全部既有键（含未知键），补 `format_version=1`，**不**删除任何键 | 保留全部既有键，补 `format_version=1`，追加 `confirmations` 首事件；`confirmed` 升级为含 `fingerprint_version` 与 `event_id` 的投影 |
| 合法 JSON 对象，`format_version=1` | v1 | 正常读取；校验 `confirmations` 结构 | 保留 `confirmations`/`meta` 原样，只更新编辑相关键 | 追加事件并同步投影 |
| `format_version` > 1 | 未来版本 | **只读**；页面提示“该记录由更高版本写入” | **拒绝**（不得降级写入） | **拒绝** |
| 非法 JSON / 顶层不是对象 / `confirmations` 非数组 / 事件缺键 | 损坏 | 只读展示 + 报错态；保留原始字符串 | **拒绝写入** | **拒绝写入** |

**旧格式历史不得丢失**：任何写入都必须保留 `fields/at/role/previous/change_count/confirmed` 原值（除非本次编辑/确认按语义更新），不得“换容器即重建”。

### 1.5 新旧并存期的读写行为

1. 读取方必须同时支持 legacy v0 与 v1；不得因为缺少 `format_version` 就判为损坏。
2. 写入方只能在**确认或编辑事务内**补写 `format_version=1`；不得有“批量升级脚本”在未获批准时改写历史。
3. 混合状态（同一库内 v0 与 v1 并存）是**预期状态**，持续到用户下次编辑/确认该条文献。

### 1.6 禁止静默转空（实现前置项）

现状 `services/reference_edit_service.py:41-48 _parse_json` 在解析失败时返回 `{}`，按 A′ 使用会导致**历史被清空**。实施 A′ 前必须改为：

- 原始字符串为空/NULL → 返回“无历史”；
- 非空但解析失败 → 抛 `ReferenceHistoryCorruptedError`，**拒绝**确认与编辑写入，页面显示“确认历史损坏，已阻止写入”，并保留原字符串供排查；
- 不得自动备份后重写、不得清空、不得“尽量修复”。

### 1.7 生效条件与阻断条件

- **生效条件**：本 Addendum 获批 + ADR-019 获批。
- **阻断条件**（任一成立则停止实施并升级给负责人）：
  1. 发现既有对象含 `confirmations` 但非数组；
  2. 既有对象超过 256 KB 或事件数超过上限且无归档方案；
  3. legacy 字段与新语义冲突（例如 `confirmed` 存在但指纹无法按 v0 验证且无法解释）；
  4. 读取方无法同时兼容 v0/v1（例如外部工具直接依赖“只有 fields”）。

### 1.8 A′ 的定位声明（必须原样出现在 UI 与报告）

> `edited_fields.confirmations` 是**应用层追加**的确认历史，受服务层唯一写入口与事务保护；数据库层未禁止对该列执行 `UPDATE`，因此它**不是**数据库级不可变审计。数据库级不可变的确认记录需另行批准独立追加式表（D2）。

---

## 2. R-B：Demo 归档、恢复与重置（Q8 / PDR 14.1）

### 2.1 现状核对（重要）

- PDR 14.1–14.3 已定义流程与严格控制（归档 → 校验 → 重置事务 → 完整性检查）。
- **代码未实现**：仓库内无 `scripts/reset_demo.py`、无归档写入实现、无 `storage/audit/` 写入代码；仅 `database/schema.sql` 定义了 `reset_guard` 与触发器，`tests/test_schema.py:328-338` 只验证触发器放行条件。
- 结论：本节是**为未来实现补齐规范**，本轮不写任何重置代码。

### 2.2 归档清单（在 14.1 清单基础上扩展）

| 类别 | 内容 | 是否已包含 | 处理 |
| --- | --- | --- | --- |
| 既有审计表 | `reference_confirmations`、`reference_number_changes`、`reviews`、`projection_repairs` | 是（PDR 14.1-2） | 保持不变 |
| 业务表 | `projects`、`documents`、`"references"`、`findings`、`attachments`、`verification_records`、`verification_batches`、`report_snapshots` | 否（仅按删除顺序出现） | 归档 JSON 中新增 `references` 全量快照（含 `raw_text/confirmed_text/title/authors/venue/year/doi/match_status/human_review_status`） |
| **A′ 确认历史** | `references.edited_fields.confirmations` | 否 | **必须新增**，逐条保留事件原文（不裁剪） |
| 既有字段修改记录 | `edited_fields` 的 `fields/at/role/previous/change_count`、legacy v0 形态 | 否 | **必须新增**，原样保留 |
| 事件顺序与关联 | `seq`、`event_id`、`previous_event_id` | 否 | 原样保留，并在归档 JSON 中按 `seq` 排序 |
| 指纹与版本 | `fingerprint`、`fingerprint_version`、`fingerprint_input` | 否 | 原样保留；不得重算后写入归档 |
| Demo 标识 | `projects.is_demo`、`demo_key`、事件内 `is_demo_project`/`actor_mode`/`actor_label` | 否 | 必须保留，用于恢复后识别 |

### 2.3 三阶段行为

| 阶段 | 必须行为 | 禁止行为 |
| --- | --- | --- |
| 归档 | 目标项目 `is_demo=1` 才继续；读取上述全部数据生成单一 JSON；写入 `storage/audit/{project_id}-{ts}.json`；回读并计算 SHA-256 写入清单；归档内容含 `archive_version` | 归档失败仍继续删除；把归档描述为“数据库级不可变审计”（它是文件，PDR 14.3 已声明与事务不具原子性） |
| 重置 | 归档校验通过后才开启 reset 事务；`reset_guard.is_resetting=1` 且 `project_id` 匹配；按 PDR 14.1-7 顺序删除；失败回滚并清除 guard；结束后 `PRAGMA foreign_key_check` | 删除真实项目数据；跨项目删除；用删除触发器实现重置；遗留 `is_resetting=1` |
| 恢复（未来能力，未实现） | 仅恢复到新项目且 `is_demo=1`；恢复时校验 `archive_version` 与 `project_id` 归属；恢复后的项目 `demo_key` 必须命中 Demo 命名空间；确认事件 `actor_mode` 必须为 `demo`；恢复只写 Demo 项目 | 恢复到 `is_demo=0` 项目；跨项目覆盖既有数据；把恢复数据当作“真实使用数据” |

### 2.4 必须保证的四条

1. **历史不静默丢失**：A′ 事件必须在归档内；若归档 JSON 缺少 `confirmations` 字段，视为归档不完整 → 禁止重置。
2. **恢复后仍可识别为 Demo**：项目 `is_demo=1` + 事件 `is_demo_project=true` + `actor_mode='demo'`；页面与报告必须显示“演示身份（未经认证）”。
3. **归档失败不得继续破坏性重置**：与 PDR 14.3 一致；本 Addendum 补充“归档 SHA-256 校验失败同样阻断”。
4. **不改真实项目数据**：重置与恢复都只能作用于 `is_demo=1`；`reset_guard` 的 `project_id` 必须与目标一致；真实项目不进入任何重置路径。

### 2.5 待批参数

- 归档文件命名与保留期限；
- 恢复入口是否纳入本轮范围（本轮判定：不纳入，仅保留规范位置）。

---

## 3. R-C：作者判定规范（Q7 / PDR 12.1-3）

### 3.1 规范化（与指纹分离）

```
normalize_person(s):
  NFKD → 去掉组合变音符 → casefold → 标点转空格 → 折叠空白 → strip
tokens = split(" ")
姓 = 最后一个非虚词 token；名 = 其余 token
虚词 = {de,la,van,der,von,da,di,del,bin,al,el}
CJK 姓名：整名比较，不拆姓/名
```

- NFKD 去变音**只作辅助判断**（把 `Müller` 与 `Muller` 视作同一人），**不得**作为独立匹配证据，也不得单独据此判冲突。
- 指纹使用 NFKC（按字面区分变音），作者匹配使用 NFKD；两者分工固定，不得互换。

### 3.2 单个作者对判定（四值）

| 判定 | 条件 | 说明 |
| --- | --- | --- |
| `same_strong` | 规范化整名相同；或姓相同且名首 token 相同；或姓相同且名首字母相同 | 唯一可作为“正向身份证据”的判定 |
| `same_weak` | 仅姓相同（名不同或缺失） | 只降级，不作为证据 |
| `unknown` | 任一侧为单 token 且长度 ≤2；任一侧为空；只剩虚词；两侧脚本不同且无公共 token；候选列表明显不完整 | 信息不足 |
| `different` | 两侧均可解析出姓（≥2 token 或 CJK ≥2 字），姓不同，且不存在 `same_strong` 条件 | 明确不同 |

### 3.3 列表级聚合

| 聚合 | 条件 |
| --- | --- |
| `strong` | 至少一对 `same_strong` |
| `weak` | 无 `strong`，至少一对 `same_weak` |
| `unknown_only` | 无 strong/weak，至少一对 `unknown` |
| `disjoint` | 全部本地作者可解析、候选作者全部可解析、候选数量 ≥ 本地数量、所有对均 `different` |

### 3.4 状态判定矩阵

| 条件 | 状态 | 理由 |
| --- | --- | --- |
| `strong` + 标题精确 + 年份一致 + 无 `disjoint` | `matched` | 有正向身份证据（DOI 可缺） |
| DOI 相同 + 标题相关 + 年份一致 + 无冲突 + 无 `disjoint` | `matched` | DOI 为强键；仍需通过其他冲突检查 |
| `weak` 或 `unknown_only` | 最高 `needs_review` | Q7：不得凭姓氏/短片段匹配；信息不足 |
| `disjoint` | `inconsistent`（冲突字段=作者） | Q7：明确不同作者才判冲突 |
| 部分作者 `different` 但有 `strong` | `matched` 或 `needs_review`（看其他字段），并记录“作者列表差异” | 不得因单个作者差异判整篇冲突 |
| 部分作者 `different` 且无 strong/weak | `needs_review` | 单点差异不足以判冲突 |
| 作者缺失（任一侧空） | 不得 `matched`（12.1-4） | 保持 |
| 年份缺失 | 不得 `matched`（12.1-5） | 保持 |

### 3.5 对抗样本（预期=本规范；实际=0.3 现行实现，供逐条修复）

| # | 引用作者 | 候选作者 | 预期 | 现行实际 | 依据 |
| --- | --- | --- | --- | --- | --- |
| ① | `John Smith` | `Jane Smith` | `needs_review` | `matched`（错误） | 仅姓相同 → weak |
| ② | `Müller H` | `Muller H` | `same_strong` → 可 matched | `inconsistent`（错误） | NFKD 辅助 |
| ③ | `Li` | `Li Wei` | `needs_review` | `inconsistent`（错误） | unknown |
| ④ | `Yann LeCun` | `LeCun Y` | strong → 可 matched | matched（正确） | 顺序无关 |
| ⑤ | 3 人逆序 | 3 人 | strong → 可 matched | matched（正确） | 顺序无关 |
| ⑥ | 3 人 | `Andrew Ng` 单作者 | 候选不完整 → `unknown_only` → `needs_review` | `inconsistent`（错误） | 候选数量 < 本地 |
| ⑦ | 3 人 | 其中 1 人不同、2 人 strong | 不判 `inconsistent`，记录差异 | matched（结果可接受，缺差异记录） | Q7 |
| ⑧ | `Johannes van der Waals` | `Jan van der Berg` | 姓 waals vs berg，均可解析、数量相等 → `disjoint` → `inconsistent` | matched（错误） | 虚词不作姓 |
| ⑨ | `Alexander Smith` | `Alexandra Smith` | 仅姓相同 → weak → `needs_review` | matched（错误） | 名不同 |
| ⑩ | `Smith J Jr` | `Smith J` | strong | matched（正确） | 后缀忽略 |
| ⑪ | `LECUN Y` | `Yann LeCun` | strong | matched（正确） | casefold |
| ⑫ | 空作者 | 任意 | 不得 matched | 行为正确 | 12.1-4 |
| ⑬ | `Jean-Pierre Dupont` | `Dupont Jean Pierre` | strong | matched（正确） | 连字符切分 |
| ⑭ | `张三` | `张四` | `different` → inconsistent | inconsistent（正确） | CJK 整名 |
| ⑮ | `Zhang Wei` | `Wei Zhang` | 姓/名互换歧义 → `needs_review` | 现行按片段判 matched（错误） | 顺序歧义 |
| ⑯ | `J. Smith` | `John Smith` | 首字母同名 → strong | matched（正确） | 缩写 |
| ⑰ | `Smith` | `John Smith` | 单 token → `unknown` → `needs_review` | 现行判 matched（错误） | 信息不足 |
| ⑱ | 3 人 | 其中 1 人完全一致、2 人缺失 | strong + 记录“候选不完整” | matched（正确） | 乐观但可解释 |
| ⑲ | 3 人 | 1 人与之不同（候选仅 1 人） | `unknown` → `needs_review` | inconsistent（错误） | 候选不完整 |
| ⑳ | 全相同作者 + DOI 不同 | 同左 | `needs_review`（DOI 冲突） | 现行 `needs_review`（正确） | 12.1-7 |

### 3.6 禁止项

- 禁止“全部姓氏不同即冲突”这种一刀切（必须先通过可解析性、数量完整性、单 token 门槛）。
- 禁止把短片段命中（≥3 字符）当作身份证据；该规则在本 Addendum 获批后废止。
- 禁止仅凭一个作者差异判整篇 `inconsistent`。
- 禁止为了提升匹配率而放宽 `matched` 条件（12.1-10）。

---

## 4. R-D：编辑后自动重跑（Q4 / PDR 5.2、Addendum-01 R8）

### 4.1 两阶段时序

| 阶段 | 位置 | 内容 | 失败处理 |
| --- | --- | --- | --- |
| 阶段一（事务内） | `db.write_transaction` | 保存字段 → 保留/追加确认历史 → `match_status='unverified'`、清空 `confidence/diff_json/source_*/query_time` → 重算 `reference_list_sync` → 提交 | 任一失败 → 整体回滚；**不发起任何网络请求** |
| 阶段二（事务外） | 提交后 | 调单来源（Crossref）`verify_reference` → 写 `verification_records` → 聚合写 `references` 结论 | 失败只写 `error` 记录，不回滚阶段一 |

依赖：`verification_service` 已在事务内调用 `db.assert_no_external_io("metadata_verification")`，因此阶段二不得包在事务里（与 Addendum-01 R8/D10 一致）。

### 4.2 状态处理

| 情况 | `references` 结果 | `verification_records` | 页面 |
| --- | --- | --- | --- |
| 成功（matched/needs_review/inconsistent） | 写聚合结论 + 来源 + 查询时间 | `success` + 单源结果 | “已保存；核验：<状态>” |
| 成功但零候选 | `not_found` | `success` + `not_found` | “未找到记录”（禁止“文献不存在”） |
| 信息不足（无 DOI 且标题 <8 字符） | 保持 `unverified` | 不写记录 | “信息不足，未发起查询” |
| 网络异常 / 超时 / 429 / 5xx（重试耗尽） | 保持 `unverified` | `error` + 错误码 | “已保存；本次核验失败：<原因>”，提供重试 |
| 核验结果保存失败（外部成功但写库失败） | 保持 `unverified` | 无新记录或部分失败（事务回滚） | “已保存；核验结果未能保存，请重试”；**不得**显示成功 |
| 提交后、核验前进程中断 | 保持 `unverified`，`query_time=NULL` | 无记录 | 下次进入显示“待核验” |

### 4.3 不产生幽灵 `matched`

阶段一已清空 `source_*/query_time` 并置 `unverified`；阶段二未成功前不会有任何“当前有效结论”。读取方必须以 `match_status + query_time` 同时判断，禁止只看历史记录推断“当前已核验”。

### 4.4 “待重新核验”状态不足时的最小方案

- 不新增字段：用 `match_status='unverified'` + `query_time IS NULL` 表达“当前内容无有效核验”；
- 用 `verification_records` 是否存在该 `reference_id` 记录派生“曾经核验过”；
- 限制：无法区分“从未核验 / 编辑后失效 / 自动重跑中断”。若需要该区分，属新字段或 D2 表，**本轮不加**。
- **待裁决**：G2（12.6）要求每条有效文献至少一次 `success` 或已完成回退；信息不足与自动重跑中断都无法满足。本 Addendum 不擅自放宽 G2，列入 §7 待裁决项。

---

## 5. R-E：DOI 冲突规则（Q5 / PDR 12.1-7、12.1-11）

### 5.1 原文

> 12.1-7（L1401）：DOI 不同但标题、作者高度相似 → `needs_review`。
> 12.1-11（L1405）：DOI 一致、主标题相符但副标题有差异 → `needs_review`，保留 `title_raw/title_main/title_sub` 与差异，由人确认。

### 5.2 规则（本 Addendum 明确化）

1. **双方 DOI 均存在且不同 → 一律 `needs_review`**，不得 `inconsistent`，不得 `matched`（即使标题、作者、年份完全一致）。
2. DOI 冲突 + 其他字段也冲突 → 仍为 `needs_review`；只有同时满足“`disjoint` 作者”（§3.3）才可升级为 `inconsistent`，且冲突字段同时记录 DOI 与作者。
3. DOI 冲突 + 标题高度相似/一致 + 年份一致 → `needs_review`，页面必须显示“DOI 不一致，可能为引用方笔误或候选为不同文献”，**不得**下“文献不存在/造假”结论。
4. DOI 冲突时**不得**静默覆盖本地 DOI；本地 DOI 只有用户显式编辑才改变。
5. 单侧 DOI 缺失 → 不构成冲突；按无 DOI 路径判定（标题 + 年份 + 作者）。
6. 人工复核前的任何展示都不得把某一侧 DOI 标为“正确值”。

### 5.3 DOI 一致但副标题差异

沿用 12.1-11：`needs_review`，并在 `diff_json` 保留 `title_raw/title_main/title_sub` 与差异；本 Addendum 不扩展该条。

### 5.4 证据保留

- `verification_records.candidates_json` 保存各来源候选（含 `doi`），每源一条记录，**不合并、不删除**；
- `references.diff_json.conflicts` 记录 `{"field":"DOI","local":…,"external":…,"source":…}`；多来源时逐源记录；
- 页面“冲突字段”表同时展示本地值、外部值、来源与查询时间。

### 5.5 与作者规则的关系

DOI 冲突**不得**被作者 strong 抵消（12.1-3 的反向同构：强证据不能抵消其他明确冲突）；作者 `disjoint` 也不因 DOI 相同而忽略（12.1-6：DOI 相同不代表其他字段必然正确）。

---

## 6. R-F：跨来源字段级合并（Q5 / PDR 12.3）

### 6.1 单字段规则

| 字段 | 合并方式 | 冲突 |
| --- | --- | --- |
| `doi` | 规范化后比较；一致则采用；单侧有则采用并标注 | 均存在且不同 → `needs_review`，两侧保留 |
| `title` | 归一化后完全一致才采用；否则保留本地值 | 不同 → 记录差异，不覆盖 |
| `authors` | **不合并列表**，保留 `authors_by_source` | 不同 → 并列展示 |
| `year` | 一致则采用；单侧有则采用 | 不同 → 保留本地 + 冲突 + `needs_review` |
| `venue` | 本地为空且单侧有 → 采用；否则保留本地 | 不同 → 记录 |

### 6.2 三层值与可追溯

- 来源值：`verification_records.candidates_json`（每源一条）；
- 合并建议值：服务层派生 `merged`，不写 `references` 主字段；
- 人工确认值：`references` 六字段，**永远优先展示**；
- 每个 `merged` 字段带 `source` 与 `record_ids`，可回溯到原始记录；`merged_from` 列出全部参与来源。

### 6.3 禁止

- 不设“全局来源赢家”；
- 不静默覆盖冲突字段；
- 不得因合并而删除任一来源的原始核验记录；
- 合并建议不得自动写入人工确认字段（只有用户操作才可改变）。

---

## 7. 待批准参数与待裁决事项

| # | 事项 | 建议值/建议 | 影响 |
| --- | --- | --- | --- |
| P1 | `confirmations` 事件上限 | 200 条 | 超出后拒绝确认并提示归档 |
| P2 | `edited_fields` 总长上限 | 256 KB | 同上 |
| P3 | 自动重跑来源 | 固定 Crossref 单源（OpenAlex 仅在零候选/失败回退时介入，12.3） | Q4 明确“单来源” |
| P4 | `reason_note` 长度 | 200 字符，超长报错 | 避免静默截断 |
| P5 | G2 与“信息不足/中断” | **待负责人裁决**：是否接受“信息不足”为等价完成态 | 报告门禁 |
| P6 | Demo 归档是否本轮实现 | 不实现（规范先行） | 与 14.1 的差距需在报告中说明 |
| P7 | 恢复入口 | 本轮不纳入 | 只保留规范位置 |

---

## 8. 生效与实施边界

1. 本 Addendum 获批前：**禁止**写入 `format_version`、`confirmations`、`confirmations_meta`；禁止实现自动重跑与作者规则替换（只允许修“与 PDR 明确冲突”的 DOI 判定？——见 §5：该项属实现回归 PDR 12.1-7，修复方案见 ADR-019 §8 与修订说明，仍须负责人批准执行）。
2. 本 Addendum 获批后：按 ADR-019 的顺序实施；每步单独回归。
3. 本 Addendum 不改变 D7、不启用 `reference_confirmations`、不新增 Schema。
