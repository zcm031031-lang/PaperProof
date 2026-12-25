# PaperProof 2.3 — Product Requirements Document (PDR)

> **文档状态：** 已冻结，作为后续开发的唯一依据
> **版本：** 2.3（在 2.2 基础上受控增量修订）
> **基线：** PaperProof 2.2 PDR（939 行，13 章），本版本保留其全部有效内容
> **用途：** 2026 TRAE AI 全国大学生创造力大赛项目开发依据
> **产品形态：** 纯软件 Web 应用
> **当前开发策略：** Python 分层单体架构，优先完成可稳定演示的端到端业务闭环
>
> **本版本不改变：** 产品定位、目标用户、MVP 范围、技术架构原则、责任边界、免责声明。
> **本版本冻结：** D1–D7 共七项决策（编号语义、副标题、区间跨度、同步三态、标题相似度、重排触发范围、人工确认审计）。
> **文档完整性不代表工程已验证：** 本文所有测试均为设计，尚未实现、尚未运行。

---

## 版本修订记录

### 2.3（受控增量修订）

在不改变产品定位、MVP 边界与业务闭环的前提下，修订并新增以下内容：

- **D1/ D6 编号语义**：`reference_id` 为稳定身份，`seq_no` 为可重新分配的显示编号；**彻底废弃 `documents.next_seq_no` 单调递增分配器**；末尾追加不触发全量重排（须先校验编号连续），中间插入、删除、恢复、手动排序必须全量重排。
- **两种同步状态分离**：新增 `reference_list_sync`，与 `citation_sync` 各自三态、分别计算存储展示，**禁止互相推导**。
- **参考文献章节确定性匹配算法**：章节定位 → 确定性归一化 → 按位置精确比对 → 剩余集合级唯一配对 → 四类差异分类，禁止模糊相似度。
- **D7 人工确认分层**：机器结果 / 当前人工投影 / 追加式历史三层分离；新增 `reference_confirmations`，两个外键均为 `ON DELETE RESTRICT`，UPDATE/DELETE 由触发器拒绝。
- **引用快照结构化**：`findings` 使用数组快照（reference_id、seq_no、title、document_id、location），无法可靠建立时标 `snapshot_incomplete`。
- **查询状态与匹配状态分离**：`query_status` 五值；单源 `match_status`；聚合 `references.match_status` 三层语义。
- **核验批次**：新增 `verification_batches`，明确中断批次、当前与历史失败批次、当前未解决失败项。
- **报告快照**：新增 `report_snapshots`，每次生成新增、不覆盖、draft/final、内嵌结构化引用与事件水位、文件 SHA-256。
- **Demo 重置与审计归档**：受控重置标记 + 单一事务 + 事务结束清除；归档失败禁止删除；明确文件写入与数据库事务不具原子性。
- **状态机冻结**：五态（`open`/`student_submitted`/`awaiting_supplement`/`closed_cleared`/`closed_confirmed`），`reviews` 追加式、`findings.status` 为投影。
- **迁移与回滚**：迁移前检查、旧人工确认仅还原一条并明示"完整历史无法还原"、低版本 SQLite 表重建可执行步骤、失败保留原库。
- **时间戳与不可变表**：追加式审计表 `updated_at` 插入时等于 `created_at`，此后 UPDATE/DELETE 由触发器拒绝。

### 2.2（工程规范修订）

在保持 PaperProof 2.1 产品定位、功能边界和业务闭环不变的前提下，补充：附件独立表、核验历史表、统一时间戳、`source_type`/`source_name`/`query_time`、`st.session_state` 边界、AI JSON + Pydantic 严格校验、AI 候选识别范围、Python 3.11 与依赖锁定、演示项目与角色切换、分阶段验收与回归测试。详见 2.2 原文。

---

## 目录

1. 产品概述
2. 产品目标与非目标
3. 目标用户与使用场景
4. 核心业务流程
5. 功能需求
6. 页面与交互要求
7. 技术架构
8. 数据模型与持久化
9. 参考文献编号管理（D1/D6）
10. 两种同步状态与章节匹配（D4/D6）
11. 人工确认与机器核验分离（D7）
12. 文献核验、批次记录与报告快照
13. 状态机与审计事件
14. Demo 重置与审计归档
15. 迁移与回滚
16. 比赛演示设计
17. 非功能需求与验收标准
18. 开发优先级与执行原则
19. 产品表述规范
20. 工程交付与开发约束
21. 测试要求
22. 未解决事项
23. 最终产品定义

---

## 1. 产品概述

### 1.1 产品名称

**PaperProof**

### 1.2 产品定位

**论文证据核验与学术审查复核平台。**

### 1.3 一句话介绍

面向高校毕业论文审查场景，通过文献元数据核验、引用检查和有限范围的论文证据提示，帮助学生解释和补充研究依据，帮助教师开展透明、可解释、可复核的论文审查。

### 1.4 核心主张

让论文审查从单一检测结果，走向**有依据、可解释、可举证、可复核**的证据审查流程。

PaperProof 不以替代知网为当前目标，也不定位为查重系统或 AI 生成率检测器。它补充传统检测流程中"问题如何解释、学生如何举证、教师如何复核"这一环节。

---

## 2. 产品目标与非目标

### 2.1 MVP 目标

在比赛演示中稳定呈现以下完整流程：

1. 学生上传 DOCX 论文。
2. 系统解析论文内容并提取参考文献候选条目。
3. 学生确认、修正参考文献（含编号管理）。
4. 系统提取有限范围内的正文引用标记，并核验文献元数据。
5. 系统生成有原文位置和提示依据的待核验问题。
6. 学生针对问题填写说明并上传补充材料。
7. 教师查看论文、核验结果、学生说明和附件，独立复核。
8. 系统生成包含完整处理记录和免责声明的审查报告。

### 2.2 当前不做的事情

MVP 不实现以下能力：

- 全文相似度查重或自建论文全文库。
- AI 生成率检测或判断论文是否由 AI 撰写。
- 自动认定学术不端、抄袭、造假或作弊。
- 证明论文作者身份、原创性或写作过程真实性。
- 自动证明某篇文献全文支持论文中的某个具体论点。
- 自动验证实验数据真实性或全面解析实验表格。
- 通用全文语义支持关系验证。
- 多版本写作轨迹分析。
- Word/WPS 插件。
- 复杂的高校组织、权限和管理系统。
- 全学科知识图谱。
- 面向生产环境的多租户、高并发企业级部署。
- 真实用户身份认证、RBAC 或账户体系（2.3 明确：Demo 角色切换不是认证）。

---

## 3. 目标用户与使用场景

### 3.1 学生

学生使用 PaperProof 检查论文中的参考文献信息和引用对应情况，查看系统提示，并针对待核验问题提交情况说明和补充材料。

### 3.2 教师

教师使用 PaperProof 查看系统核验依据、论文原文位置、学生说明和补充材料，对每条待核验问题作出独立复核并填写意见。

### 3.3 MVP 用户模式

比赛 MVP 可使用演示账号或角色切换实现学生端和教师端，不要求第一版实现完整高校账号体系、统一身份认证或复杂权限管理。

**2.3 补充**：角色切换仅为演示，不构成真实身份认证；具体身份记录规则见第 11.5 节。

---

## 4. 核心业务流程

```text
学生上传 DOCX
      |
      v
论文解析与参考文献候选提取
      |
      v
学生确认与修正参考文献
      |
      +--> 编号变更（末尾追加 / 全量重排）
      |         |
      |         v
      |    更新 citation_sync / reference_list_sync
      |    学生重新上传 DOCX 并通过机械检查后，方可将对应状态置为 synced
      |
      v
正文引用提取 + 文献元数据核验
      |
      v
有限范围的论文证据提示
      |
      v
生成待核验问题清单
      |
      v
学生填写说明、上传补充材料
      |
      v
教师查看依据并独立复核
      |
      v
生成审查报告（报告快照，不覆盖历史）
```

所有步骤应能在同一个演示项目中连续完成，不能只展示彼此独立的静态页面。

**2.3 补充**：

1. 编号变更与两种同步状态是流程中的显式环节，不得隐式发生。
2. 系统不自动修改原始 DOCX；正文修改只能由学生重新上传后触发复检。
3. 学生查看或确认同步提示，仅记录"已知悉"，不改变同步状态。

---

## 5. 功能需求

### 5.1 论文上传与解析

**优先级：P0**

#### 功能要求

- 支持上传 DOCX 作为论文主输入格式。
- 提取论文标题、摘要、章节标题和正文文本。
- 尝试识别常见参考文献章节标题：`参考文献`、`参考书目`、`References`、`Bibliography`。
- 从识别出的候选区域提取参考文献条目。
- 识别失败时明确提示用户，不得静默失败。
- 展示解析结果，供学生检查和修正。
- **2.3 新增**：记录解析覆盖情况（`scan_coverage_json`），声明已扫描与未覆盖区域。

#### 边界与容错

`python-docx` 主要用于读取 DOCX 文档结构和文本，不保证能够正确识别所有学校模板、分栏、尾注、复杂排版或手动换行格式。

自动提取结果视为候选结果，不是最终事实。无法可靠提取时，允许用户手动录入参考文献。PDF 可作为补充材料上传，不作为 MVP 论文主输入格式。

#### python-docx 技术边界（2.3 冻结，必须写入文档与界面提示）

| # | 边界 | 后果 |
|---|---|---|
| 1 | 复杂文本框可能无法可靠提取 | 该区域内容可能缺失 |
| 2 | OMML 公式对象可能不在普通文本流中 | 公式段落可能识别为空 |
| 3 | 跨栏文本与特殊排版可能丢失顺序 | 段落顺序可能错乱 |
| 4 | 图表标题识别依赖文档结构 | 可能漏识或误识 |
| 5 | 表格内容与普通段落提取方式不同 | 单元格顺序不可靠 |
| 6 | 代码块可能被误识别为普通文本 | 可能产生误判候选 |
| 7 | 脚注、尾注与特殊引用格式不保证支持 | 引用可能漏提 |

**规则**：无法识别时必须产生解析提示或明确标记"不支持"，**不得静默跳过后宣称全文扫描完成**。

### 5.2 参考文献确认与修正

**优先级：P0**

这是论文解析后的必经确认环节。

#### 学生可以

- 修改参考文献文本。
- 修改标题、作者、年份等字段（如已拆分）。
- 删除错误提取的条目（软删除，见第 9 章）。
- 手动添加遗漏条目。
- 补充或修正 DOI。
- 调整参考文献顺序。
- 确认条目后启动自动核验。

#### 数据要求

- 保留原始提取文本（`raw_text`）。
- 保留学生确认或修正后的内容（`confirmed_text`）。
- 能区分自动提取内容与学生手动修改内容（`origin`、`edited_fields`）。
- 核验应基于学生确认后的参考文献数据。
- **2.3 新增**：元数据编辑（标题/作者/年份/DOI/出版社）不触发重排、不改变 `reference_id` 与 `seq_no`，但须重跑相应元数据核验。

#### 验收标准

无论自动提取是否成功，学生都能够通过人工修正或手动录入完成参考文献提交。

### 5.3 正文引用标记提取

**优先级：P0**

#### 第一版支持范围

- `[1]`
- `[1,2]`
- `[1, 2, 3]`
- `[1-3]`
- `[1,3-5]`（2.3 起列为支持项，必须有测试覆盖）
- 约定范围内的中文逗号分隔，例如 `[1，2]`

#### 第一版暂不支持

- 作者—年份制，例如 `(Zhang, 2024)`。
- 上标数字引用。
- 脚注和尾注引用。
- 无法稳定识别的特殊排版或非标准引用格式。

#### 解析边界（2.3 冻结）

| 写法 | 处理 | 记录位置 |
|---|---|---|
| `[2024]` | 可能是年份，**不得直接认定为编号引用**，列入解析提示 | `citation_parse_issues_json`，reason=`ambiguous_year_like` |
| `[5-3]` | 反向区间，不得静默展开 | reason=`invalid_range` |
| `[1,` | 不完整引用，不得静默忽略 | reason=`incomplete_token` |
| `[1-50]` | 超过最大跨度上限，作为解析异常 | reason=`range_too_large` |
| `[0]` | 非法编号 | reason=`illegal_number` |

- **最大引用区间跨度**为可配置参数 `MAX_RANGE_SPAN`，默认 20，定义为区间**包含的编号数量**（`end - start + 1`）。`[1-20]` 允许，`[1-21]` 记 `range_too_large`。该参数是**工程保护值，不是行业标准**。
- 所有解析异常必须记录原文位置与原始片段（段落序号、字符区间、原始文本），**不得只返回一个不可定位的计数**。

#### 页面提示文案

> 正文引用标记为系统自动提取结果，仅供参考。受论文排版、引用格式等因素影响，可能存在遗漏或识别错误，请人工确认。

#### 重要边界

正文引用标记与参考文献条目成功匹配，不代表引用内容真实，也不代表该文献支持正文中的具体论点。系统不得混淆"引用格式对应关系"和"论点证据支持关系"。

### 5.4 文献元数据核验

**优先级：P0**

#### 数据来源

- Crossref：主要文献元数据查询来源。
- OpenAlex：辅助检索来源。

#### 核验内容

在数据源能够提供相应字段的前提下，核对 DOI、文献标题、作者、发表年份、出版信息等可用元数据。

#### 三层状态语义（2.3 冻结）

| 层 | 字段 | 含义 | 取值 |
|---|---|---|---|
| 查询层 | `verification_records.query_status` | 本次数据源调用是否成功 | `success` / `error` / `timeout` / `rate_limited` / `invalid_response` |
| 来源层 | `verification_records.match_status` | 该次**成功**查询的单源匹配结果 | `matched` / `inconsistent` / `not_found` / `needs_review`；失败时为 NULL |
| 聚合层 | `references.match_status` | 跨来源规则处理后的当前综合结果 | `matched` / `inconsistent` / `not_found` / `needs_review` / `unverified` |

#### 核验状态（统一使用，中文显示固定）

1. **已匹配**：检索结果与提交的文献信息基本匹配，且有足够字段证据。
2. **信息不一致**：检索到候选记录，但关键字段存在差异。
3. **未找到匹配**：**成功查询后**当前数据源没有检索到足够匹配的记录。
4. **待人工确认**：字段不足、候选歧义、跨源冲突或无法解释的差异。

不得将"未找到匹配"表述为"文献不存在"或"虚假文献"。不得使用"造假""作弊"等结论性标签。

**2.3 明确**：查询失败（`query_status ≠ success`）**不得**写入 `not_found`；失败时 `references.match_status` 不更新。

#### 结果展示

每条核验结果应尽可能展示：用户提交的参考文献信息、检索到的候选记录、字段差异、数据来源、查询时间、查询结果来源类型（实时 API、本地缓存或预置演示数据）。**2.3 新增**：最近一次成功核验时间与本次失败原因并列展示。

### 5.5 API 缓存与演示兜底

**优先级：P0**

#### 目标

网络异常、API 超时、限流或比赛现场网络不稳定时，演示流程仍可继续。

#### 查询策略

1. 优先请求实时 API。
2. 实时 API 失败时，读取此前保存的真实查询缓存。
3. 缓存也没有时，可使用预置演示数据，但必须明确标注。

#### 数据来源标签

- 实时 API 查询。
- 本地缓存（显示原始查询时间）。
- 预置演示数据。

不得把缓存或模拟结果伪装成实时 API 查询结果。

#### 实现建议

- 固定演示案例使用 JSON 文件保存（`data/demo/`）。
- 动态查询缓存复用 `verification_records` 中的历史成功记录（按 DOI 或规范化标题 + `query_hash` 检索）。
- API 请求设置超时（建议连接 5 s、读取 10 s）。
- 对限流和临时错误设置有限次数重试（建议 3 次，指数退避）。
- 做基本请求节流（建议全局最小间隔 0.2 s）。
- 对错误进行可读提示，避免异常直接导致整个页面崩溃。

建议目录：

```text
data/
├── cache/
│   ├── crossref/
│   └── openalex/
└── demo/
    ├── matched.json
    ├── inconsistent.json
    └── not_found.json
```

### 5.6 论文证据问题识别

**优先级：P0，但严格限制范围**

#### 分析范围

- 重点分析"实验结果与分析""结果与讨论""结论与展望"等章节。
- 从中提取研究结果、性能比较和结论性主张的候选句。
- 不把文献综述、相关工作章节中的普通观点直接当作待核验问题。
- 对候选段落检查系统是否识别到明确的引用标记或实验数据标注。

#### 三类规则 finding（2.3 冻结）

| 类型 | 判定依据 | 扫描范围 | 明确不生成 |
|---|---|---|---|
| `dangling_citation` | 正文编号不属于当前文档**有效编号集合 V** | 全文，排除参考文献章节 | 目录、页码、`ambiguous_year_like` |
| `uncited_reference` | 有效且非空条目未出现在支持范围内的正文引用集合 | 正文、图表标题、表格单元格（尽力）；排除参考文献章节、目录、页码、页眉页脚 | 学生已说明用途的条目 |
| `no_citation_marker` | 见下 | 仅结果/讨论/结论类章节（含学生手动指定） | 摘要、文献综述、致谢 |

`dangling_citation` 必须区分 `out_of_range`（超范围）、`internal_gap`（内部缺号）、`soft_deleted`（对应软删除）、`empty_text`（条目内容为空）、`illegal_number`（非法编号）；**不得仅用 `n > max_seq` 判断**。

#### `no_citation_marker` 判定（冻结）

```text
范围: {结果, 实验结果, 结果与分析, 实验结果与分析, 讨论, 结论, 结论与展望, 结语,
       results, discussion, conclusion} ∪ 学生手动指定章节
段落准入: 中文 ≥ 80 字符 / 英文 ≥ 40 词
排除: 标题行、图表标题行、公式段、纯数字段、致谢
必须命中结论性表达候选词:
  (表明|结果表明|说明|证明了?|验证了|优于|显著提升|显著改善|显著降低|
   提高了?|达到|实现了|outperform|demonstrate|significant)
明确豁免（不生成）: 段内含引用编号且该编号 ∈ V
候选降级（不生成正式提示，仅入"已识别依据候选"）:
  含 图\d+/表\d+/Figure/Table/见附录/实验数据/本研究数据
仅当既无有效引用、也无图表/数据/附录线索时，才允许生成正式提示
每段每种规则 ≤ 1 条；全文 no_citation_marker 上限 20 条，超限须向用户说明
```

- 关键词只能触发**候选筛选**，不能证明该句是研究结论，也不能证明该段缺乏依据。
- 候选降级条目可被学生和教师查看，但**不得表述为"已有依据"**。
- 同一编号多处出现可合并为一条 finding，但必须保留全部原文位置（`locations_json`）。

#### 推荐提示文案

> 系统在该段落未检测到明确的引用标记或实验数据标注，建议您补充相关研究依据。

#### 每条提示应展示

所在章节和原文位置、对应原文段落、系统检测到的情况、提示原因、建议学生采取的操作、学生确认或标记误报的入口。

#### 必须展示的边界说明

> 本提示仅反映系统当前识别情况，不代表该段落实际缺乏研究依据。

#### 技术边界

- AI 仅负责有限范围的候选识别和证据缺口提示。
- 必须保留原文依据，不能只输出模型结论。
- 不自动证明文献支持某个论点。
- 不自动判断实验数据真实性。
- 不将系统提示直接转换为学术不端结论。
- 不将该模块作为比赛演示中唯一或最重要的技术支柱。

### 5.7 学生举证与补充材料

**优先级：P0**

#### 学生端功能

- 查看每条待核验问题。
- 填写情况说明。
- 上传补充材料。
- 查看教师复核结果和意见。

#### 支持的补充附件格式

PDF、DOCX、XLSX、CSV、PNG、JPG / JPEG。

#### 附件处理边界

- 保存文件，并为每个附件生成不可冲突的内部存储名称；原始文件名仅作为展示元数据保存。
- 在独立 `attachments` 表中记录文件名、存储路径或存储键、MIME 类型、扩展名、大小、上传时间、关联问题、上传人或当前演示角色及 SHA-256 摘要。
- 一个待核验问题可以关联多个附件；附件记录不得只存放在 `reviews` 的 JSON 字段中。
- 计算 SHA-256 文件摘要作为文件完整性辅助信息。
- PDF 可提供预览或下载；其他格式提供下载，图片可预览。
- 不要求全面解析附件内容。
- 上传时校验扩展名、实际文件类型（可用时）、文件大小和文件名；拒绝不在允许列表中的文件。
- 文件存储路径不得直接使用未经处理的用户输入；下载和预览必须通过应用内受控路径读取，避免路径穿越。
- 单文件大小上限由开发阶段确定并在界面明确告知；不得只依赖前端限制。

附件及其 SHA-256 摘要不能证明文件内容真实，也不能单独证明作者身份或研究过程真实性。

### 5.8 教师复核

**优先级：P0**

#### 教师端查看内容

论文及相关原文位置、系统核验结果、待核验问题及其提示依据、学生情况说明、学生上传的补充材料、数据来源和核验时间、**两种同步状态**、**机器核验结果与人工确认历史**。

#### 教师复核结论

1. **问题成立** → 对应 `findings.status = closed_confirmed`
2. **需补充材料** → 对应 `awaiting_supplement`
3. **予以通过** → 对应 `closed_cleared`

#### 复核意见

教师应填写复核意见。对于"问题成立"和"予以通过"，应要求填写理由，保证复核结论有可追溯的解释。

#### 重要边界

"予以通过"仅表示当前这一条审查提示已得到解释，不代表整篇论文通过毕业论文审核。教师复核是辅助审查流程，不代替学校正式学术评价程序。

**2.3 补充**：教师**不得**在学生提交正式说明之前提交正式复核结论（见第 13 章）。

### 5.9 审查报告

**优先级：P0**

#### 报告至少包含

- 论文基本信息。
- 文档解析情况与解析覆盖声明。
- **两种同步状态**（`citation_sync`、`reference_list_sync`）。
- 参考文献核验汇总。
- 各条文献核验详情（机器结果、来源、查询时间）。
- **当前人工确认状态与历史确认记录**。
- 正文引用提取结果及其局限说明。
- 证据提示及原文位置。
- 学生情况说明。
- 学生补充材料清单。
- 教师复核结论和意见。
- 数据来源和核验时间。
- 报告生成时间与快照标识。

#### 固定免责声明

报告首页或页脚必须包含：

> 本报告仅为文献元数据核验、引用检查与论文证据提示的辅助参考，不构成对论文真实性、原创性或学术不端行为的最终认定。系统提示和核验结果可能存在遗漏或误差，最终学术评价与处理应由有权教师或院校依据相关规定独立作出。

#### 2.3 新增强制展示规则

1. 任一同步状态不是 `synced` 时，报告**首部必须出现明确警示**。
2. 必须并列显示：`citation_sync`、`reference_list_sync`、当前人工确认、历史确认、机器结果、来源与查询时间。
3. 必须写明"同步成功仅表示规定范围内的机械一致性检查通过"，不表示引用内容真实或学术规范已证明。
4. 报告应呈现具体依据和处理过程，不得只展示异常数量或单一风险分数。

### 5.10 参考文献编号管理（D6）

**优先级：P0**

#### 身份与编号

- `reference_id`：参考文献的**稳定身份**，终身不变，禁止复用。
- `seq_no`：当前文档版本中的**显示编号**，可在明确的重排操作中重新分配。
- 当前有效编号必须从 1 开始且连续（`1..m`）。
- **不得**把"历史编号永不复用"作为业务约束；历史一致性由 `reference_id` 与结构化快照保证。

#### 末尾追加（不触发全量重排）

在 `BEGIN IMMEDIATE` 写事务内：

1. 读取当前有效参考文献。
2. 校验现有编号从 1 开始且连续。
3. 校验 `reference_id`/`seq_no` 映射无重复或异常。
4. 校验通过后，才允许分配 `m+1`。
5. 现有编号不连续或映射异常 → **回滚并转人工修复**，不得继续分配。
6. 插入后重新验证唯一性与连续性。
7. 仍执行新文献对应的引用检查。
8. 重新计算 `reference_list_sync`。
9. **不得**因末尾追加而无条件修改 `citation_sync`。

#### 必须触发全量重排的操作

- 中间位置插入；
- 删除参考文献（软删除）；
- 恢复已删除参考文献；
- 手动调整参考文献顺序。

单事务内依次完成：读取有效文献 → 校验操作目标与当前映射 → 生成连续编号映射 `1..m` → 记录 `operation_id` → 写编号变更审计 → 更新 `seq_no` → 执行相关引用检查 → 置 `citation_sync = not_synced` → 重算 `reference_list_sync` → 校验事务结果 → 全部成功才提交，否则整体回滚。

**禁止**：在页面层计算编号；分多次提交暴露中间状态；使用固定偏移量；出现"编号已更新但日志或同步状态未更新"。

#### 编号变更日志

`reference_number_changes` 为追加式审计记录，`reason` 区分：

| reason | 语义 | 是否参与重排还原 |
|---|---|---|
| `initial` | 初次编号创建留痕 | 否 |
| `append` | 末尾追加创建留痕 | 否 |
| `insert` | 中间插入导致的编号变化 | 是 |
| `delete` | 删除导致的编号变化 | 是 |
| `restore` | 恢复导致的编号变化 | 是 |
| `manual_reorder` | 手动排序导致的编号变化 | 是 |

每次批量操作使用一个 `operation_id`。重排还原必须同时满足：`old_seq IS NOT NULL`、`reason` 属于白名单、按 `operation_id` 分组。

取值规则：创建留痕（`initial`/`append`）`old_seq` 为 NULL，`new_seq` 为分配到的编号；编号变化记录 `old_seq` 与 `new_seq` 均为实际编号。

### 5.11 引用快照

`findings` 中的引用快照必须采用**结构化数组**，每个条目至少包含：

- `reference_id`
- `seq_no`
- `title`
- `document_id`
- `location`（段落序号、字符区间）

规则：

- 报告历史内容必须读取快照，**不能**根据当前参考文献编号反推历史状态。
- 快照无法可靠建立时必须记录 `snapshot_incomplete`，**禁止**伪造 `reference_id` 或映射。
- 一条 finding 涉及多个引用时，数组保存全部条目。

---

## 6. 页面与交互要求

MVP 至少包含以下页面或等效视图。页面可通过 Streamlit 单入口 + 侧边栏角色切换实现；**第一版不要求复杂视觉设计**，但流程、状态和数据来源必须清晰。

### 6.1 学生端

1. 项目/论文入口。
2. DOCX 上传与解析结果页（含解析覆盖声明）。
3. 参考文献确认与修正页（含编号变更提示、受影响引用清单）。
4. 文献核验结果页（含三层状态与来源标签）。
5. 待核验问题清单页（含"已识别依据候选"折叠区）。
6. 问题详情、情况说明和补充材料页。
7. 复核结果查看页。
8. 审查报告页。

### 6.2 教师端

1. 待复核论文列表。
2. 论文审查详情页。
3. 问题依据与原文位置查看。
4. 学生说明和附件查看。
5. 教师复核结论与意见填写。
6. 审查报告查看或生成。

### 6.3 2.3 新增的界面强制要求

| # | 要求 |
|---|---|
| 1 | 两种同步状态**并列显示**，各自独立配色与文案，不得合并为一个"同步状态" |
| 2 | 任一状态非 `synced` 时，页面顶部常驻提示"正文引用与当前参考文献列表可能不一致"或"参考文献章节与系统列表可能不一致" |
| 3 | 学生查看/确认提示后，只显示"已知悉（时间）"，**不得**显示"已同步" |
| 4 | 编号变更后展示受影响正文引用位置清单，可跳转原文 |
| 5 | 参考文献章节差异按四类分别展示：DOCX 多出、系统多出、文本不一致、无法唯一确定 |
| 6 | 人工确认区并列显示机器结果、当前人工状态、历史确认记录 |
| 7 | 演示模式常驻横幅："比赛演示模式，身份未经真实认证" |
| 8 | 项目状态混合时并列显示各类数量，不得只显示一个总状态 |

---

## 7. 技术架构

### 7.1 架构原则

采用 **Python 分层单体架构**，不做前后端分离。

目的：控制工程复杂度，缩短开发周期，优先保证比赛版本的功能闭环和稳定性，同时保留未来升级空间。开发者具备基础编程语言知识，可以采用清晰的模块化设计、数据库关系建模、API 封装、异常处理和自动化测试；不应为了降低门槛而牺牲必要的工程质量。

### 7.2 技术选型

| 层次 | 技术 |
|---|---|
| 页面与交互 | Streamlit |
| 主要业务语言 | Python 3.11 |
| DOCX 解析 | python-docx |
| 数据库 | SQLite（≥3.35 优先，低版本需表重建策略） |
| 文件存储 | 本地文件系统 |
| 文献元数据 | Crossref API |
| 辅助文献检索 | OpenAlex API |
| 候选论点识别 | 大模型 API（有限范围） |
| 文件摘要 | Python hashlib / SHA-256 |
| 报告 | 自包含 HTML（第一版不引入 PDF 引擎） |

### 7.3 推荐代码目录

```text
PaperProof/
├── app.py
├── config.py
├── pages/
│   ├── student_home.py
│   ├── student_upload.py
│   ├── student_references.py
│   ├── student_verification.py
│   ├── student_findings.py
│   ├── student_results.py
│   ├── teacher_list.py
│   ├── teacher_review.py
│   └── report_view.py
├── services/
│   ├── paper_service.py
│   ├── reference_service.py        # 含编号分配/重排/引用映射
│   ├── sync_service.py             # 两种同步状态计算（2.3 新增）
│   ├── verification_service.py     # 核验编排、三层状态、批次
│   ├── finding_service.py
│   ├── review_service.py           # 状态机与事件
│   ├── confirmation_service.py     # 人工确认（2.3 新增）
│   └── report_service.py
├── parsers/
│   ├── docx_parser.py
│   ├── reference_parser.py
│   ├── reference_list_matcher.py   # 章节匹配（2.3 新增）
│   └── citation_parser.py
├── repositories/
│   ├── project_repo.py
│   ├── document_repo.py
│   ├── reference_repo.py
│   ├── finding_repo.py
│   ├── review_repo.py
│   ├── attachment_repo.py
│   ├── verification_repo.py
│   ├── batch_repo.py
│   ├── confirmation_repo.py
│   └── report_repo.py
├── integrations/
│   ├── http_client.py
│   ├── crossref.py
│   ├── openalex.py
│   └── llm_client.py
├── models/
│   ├── entities.py
│   ├── dto.py
│   ├── enums.py
│   └── llm_schema.py
├── database/
│   ├── db.py
│   ├── schema.sql
│   └── migrations/
├── storage/
│   ├── uploads/{project_id}/
│   ├── attachments/{project_id}/
│   ├── reports/{project_id}/
│   └── audit/
├── data/
│   ├── demo/
│   └── cache/
├── scripts/
│   ├── init_db.py
│   ├── seed_demo.py
│   └── reset_demo.py
├── tests/
├── utils/
└── requirements.txt
```

### 7.4 分层约束

1. 页面层不得直接编写数据库 SQL。
2. 页面通过业务服务层完成操作。
3. 业务逻辑不得依赖 Streamlit API 或 `st.session_state`。
4. 数据库访问集中在 repositories 或统一的数据访问模块。
5. Crossref、OpenAlex 和大模型接口分别封装在 integrations 中。
6. 业务服务使用明确、稳定的输入输出结构。
7. 配置、密钥和环境变量集中管理，不得硬编码 API 密钥。
8. 文件上传需限制允许的扩展名和大小，并对文件名进行安全处理。
9. **2.3 新增**：编号分配与重排只能在服务层事务中完成，页面层不得计算编号。
10. **2.3 新增**：两种同步状态只能由 `sync_service` 计算，任何其他模块不得直接写入其值。

### 7.5 未来扩展原则

比赛 MVP 不提前开发 FastAPI 或 React/Vue。未来可替换为前后端分离、迁移 PostgreSQL、迁移对象存储；为此当前必须保持业务逻辑与 Streamlit 页面解耦。

---

## 8. 数据模型与持久化

### 8.1 通用规则

- MVP 使用 SQLite。数据库结构必须通过集中维护的 `database/schema.sql` 创建或迁移，不得在页面代码中散落建表语句或 SQL。
- **`references` 是 SQL 保留字相关标识，所有 SQL 中必须写作 `"references"`。** 漏加双引号会导致语法错误。
- 外键必须启用：每次连接执行 `PRAGMA foreign_keys = ON`。
- 建议启用 WAL：`PRAGMA journal_mode = WAL`。
- 时间统一以 UTC 保存，格式 `YYYY-MM-DDTHH:MM:SS.SSSZ`，由 `strftime('%Y-%m-%dT%H:%M:%fZ','now')` 生成，展示时转换为本地时区。
- 所有核心表包含 `created_at`、`updated_at`。
- 第三方数据查询时间另存为 `query_time`，不得用记录更新时间代替。

### 8.2 表清单（9 张核心表 + 4 张 2.3 新增表）

| # | 表名 | 类别 | 用途 |
|---|---|---|---|
| 1 | `projects` | 核心（2.2） | 论文项目基本信息、流程状态、演示标记 |
| 2 | `documents` | 核心（2.2） | 论文文件元数据、解析状态、两种同步状态、覆盖声明 |
| 3 | `"references"` | 核心（2.2） | 参考文献原始/确认内容、显示编号、机器核验与人工状态 |
| 4 | `findings` | 核心（2.2） | 待核验问题、原文位置、引用快照、处理状态 |
| 5 | `reviews` | 核心（2.2） | 学生说明与教师复核的追加式事件 |
| 6 | `attachments` | 核心（2.2） | 补充材料元数据与存储信息 |
| 7 | `verification_records` | 核心（2.2） | 每次数据源查询尝试与单源匹配结果 |
| 8 | `verification_batches` | 核心 + 2.3 新增 | 核验批次、中断与失败状态 |
| 9 | `report_snapshots` | 核心 + 2.3 新增 | 报告快照、文件摘要、事件水位 |
| 10 | `reference_number_changes` | 2.3 新增 | 编号变更追加式审计日志 |
| 11 | `reference_confirmations` | 2.3 新增 | 人工确认追加式历史 |
| 12 | `projection_repairs` | 2.3 新增（辅助） | 状态投影修复留痕 |

> 说明：`verification_batches` 与 `report_snapshots` 既是 2.3 新增表，也计入 9 张核心表；合计 12 张物理表。

### 8.3 `projects`

| 字段 | 类型 | 可空/默认 | 约束与索引 | 用途 |
|---|---|---|---|---|
| id | INTEGER | 否 | PK AUTOINCREMENT | 主键 |
| title | TEXT | 否 | — | 论文标题 |
| student_label | TEXT | 是 | — | 演示学生标识（非账号） |
| teacher_label | TEXT | 是 | — | 演示教师标识（非账号） |
| status | TEXT | 否 | CHECK 见 13.6 | 项目流程状态 |
| is_demo | INTEGER | 否 / 0 | CHECK(0,1)，索引 `idx_projects_demo(is_demo, status)` | 演示隔离根标记 |
| demo_key | TEXT | 是 | UNIQUE | 幂等 seed 键 |
| analysis_sections | TEXT | 是 | — | JSON：学生指定的分析章节 |
| created_at / updated_at | TEXT | 否 | 触发器维护 | 时间戳 |

删除策略：删除 project 级联删除其下全部业务数据（Demo 重置走第 14 章受控路径）。

### 8.4 `documents`

| 字段 | 类型 | 可空/默认 | 约束与索引 | 用途 |
|---|---|---|---|---|
| id | INTEGER | 否 | PK | 主键；**即为文档版本标识** |
| project_id | INTEGER | 否 | FK projects ON DELETE CASCADE | 归属项目 |
| role | TEXT | 否 / 'main' | CHECK('main','supplement') | 主文档/补充 |
| original_filename | TEXT | 否 | — | 仅展示，渲染需转义 |
| stored_key | TEXT | 否 | UNIQUE | 内部存储键（uuid） |
| mime_type / file_ext | TEXT | 否 | — | 类型 |
| file_size | INTEGER | 否 | CHECK > 0 | 字节数 |
| sha256 | TEXT | 否 | 索引 `idx_documents_sha256` | 文件摘要；**创建后不可变** |
| parse_status | TEXT | 否 | CHECK('pending','success','partial','failed') | 解析状态 |
| parse_message | TEXT | 是 | — | 失败原因 |
| content_text | TEXT | 是 | **创建后不可变** | 归一化全文（上限 2 MB，超限截断并标记） |
| outline_json | TEXT | 是 | — | 章节树 |
| para_map_json | TEXT | 是 | — | 段落与字符区间映射 |
| title_extracted / abstract_extracted | TEXT | 是 | — | 抽取结果 |
| scan_coverage_json | TEXT | 是 | — | 已扫描/未覆盖区域声明 |
| citation_parse_issues_json | TEXT | 是 | — | 引用解析异常（含原文位置） |
| citation_sync | TEXT | 否 / 'unknown' | CHECK('unknown','not_synced','synced') | 正文映射一致性 |
| citation_sync_acked_at | TEXT | 是 | — | 学生阅知时间（不代表同步） |
| citation_sync_operation_id | TEXT | 是 | — | 关联重排批次 |
| reference_list_sync | TEXT | 否 / 'unknown' | CHECK 三态 | 参考文献章节一致性 |
| reference_list_sync_checked_at | TEXT | 是 | — | 最近检查时间 |
| reference_list_sync_detail_json | TEXT | 是 | — | 四类差异清单 |
| is_current | INTEGER | 否 / 1 | 部分唯一索引 `ux_documents_current_main` | 当前主文档 |
| created_at / updated_at | TEXT | 否 | 触发器维护 | 时间戳 |

索引：

```sql
CREATE UNIQUE INDEX ux_documents_current_main
  ON documents(project_id) WHERE role='main' AND is_current=1;
CREATE INDEX idx_documents_project ON documents(project_id);
CREATE INDEX idx_documents_sha256 ON documents(sha256);
```

不可变约束（触发器）：

```sql
CREATE TRIGGER trg_documents_immutable
BEFORE UPDATE OF sha256, content_text ON documents
WHEN OLD.sha256 IS NOT NEW.sha256 OR OLD.content_text IS NOT NEW.content_text
BEGIN SELECT RAISE(ABORT,'immutable document content'); END;
```

规则：新版本必须新建 `documents` 行，`citation_sync` 与 `reference_list_sync` 均初始化为 `unknown`，**不得继承**旧版本状态。重传后必须基于新版本重新解析与检查。

### 8.5 `"references"`

| 字段 | 类型 | 可空/默认 | 约束与索引 | 用途 |
|---|---|---|---|---|
| id | INTEGER | 否 | PK AUTOINCREMENT | **稳定身份 `reference_id`，禁止复用** |
| project_id | INTEGER | 否 | FK projects ON DELETE CASCADE | 归属项目 |
| document_id | INTEGER | 迁移后否 | FK documents；索引 `idx_refs_doc_active` | 版本归属 |
| seq_no | INTEGER | 是（软删可为空值恒为原值） | 部分唯一索引 | 当前显示编号 |
| deleted_at | TEXT | 是 / NULL | 参与部分索引 | 软删除标记 |
| raw_text | TEXT | 否 | — | 自动提取原文 |
| confirmed_text | TEXT | 是 | — | 学生确认后全文 |
| origin | TEXT | 否 | CHECK('auto','manual') | 自动/手工 |
| edited_fields | TEXT | 是 | — | JSON：被修改字段名 |
| title_raw / title_main / title_sub | TEXT | 是 | — | 标题原文/主标题/副标题 |
| title / authors / venue | TEXT | 是 | — | 拆分字段 |
| year | INTEGER | 是 | — | 年份 |
| doi | TEXT | 是 | 索引 `idx_refs_doi` | 规范化 DOI |
| match_status | TEXT | 否 / 'unverified' | CHECK('unverified','matched','inconsistent','not_found','needs_review') | **机器**综合结果 |
| human_review_status | TEXT | 否 / 'none' | CHECK('none','matched','inconsistent','needs_review') | **人工**当前投影 |
| confidence | REAL | 是 | CHECK 0..1 | 仅内部参考，不展示为风险概率 |
| diff_json | TEXT | 是 | — | 字段差异 |
| source_type | TEXT | 是 | CHECK('live_api','local_cache','demo_data') | 来源类型 |
| source_name | TEXT | 是 | CHECK('Crossref','OpenAlex') | 来源名称 |
| query_time | TEXT | 是 | — | 本次结果对应查询时间 |
| created_at / updated_at | TEXT | 否 | 触发器维护 | 时间戳 |

索引与约束：

```sql
CREATE UNIQUE INDEX ux_refs_seq_active
  ON "references"(document_id, seq_no)
  WHERE deleted_at IS NULL AND seq_no IS NOT NULL;
CREATE INDEX ix_refs_doc_active ON "references"(document_id, seq_no)
  WHERE deleted_at IS NULL;
```

触发器（有效记录必须同时具备 `document_id` 与 `seq_no`）：

```sql
CREATE TRIGGER trg_refs_valid_required BEFORE INSERT ON "references"
WHEN NEW.deleted_at IS NULL AND (NEW.document_id IS NULL OR NEW.seq_no IS NULL)
BEGIN SELECT RAISE(ABORT,'active reference requires document_id and seq_no'); END;
-- 同形 BEFORE UPDATE 触发器
```

删除策略：只允许软删除（写 `deleted_at`），保留原编号与身份；物理删除仅在 Demo 受控重置中允许。

### 8.6 `findings`

| 字段 | 类型 | 可空/默认 | 约束与索引 | 用途 |
|---|---|---|---|---|
| id | INTEGER | 否 | PK | 主键 |
| project_id | INTEGER | 否 | FK projects ON DELETE CASCADE | 归属项目 |
| document_id | INTEGER | 否 | FK documents；索引 | 版本归属 |
| finding_type | TEXT | 否 | CHECK('citation_structure','evidence_gap') | 问题大类 |
| signal_type | TEXT | 否 | CHECK('dangling_citation','uncited_reference','no_citation_marker') | 规则类型 |
| reason_code | TEXT | 是 | — | 细分原因（如 `internal_gap`） |
| section_title | TEXT | 是 | — | 章节 |
| paragraph_index | INTEGER | 否 | — | 段落序号 |
| char_start / char_end | INTEGER | 是 | — | 精确区间 |
| quote | TEXT | 否 | — | 原文片段（必须可回查） |
| locations_json | TEXT | 是 | — | 合并后全部位置数组 |
| ref_snapshots_json | TEXT | 否 / '[]' | — | **结构化引用快照数组** |
| snapshot_incomplete | INTEGER | 否 / 0 | CHECK(0,1) | 快照不完整标记 |
| trigger_reason | TEXT | 否 | — | 触发依据的可读说明 |
| detection_source | TEXT | 否 | CHECK('rule_baseline','llm','manual') | 识别来源 |
| llm_confidence | REAL | 是 | — | 不对外展示为概率 |
| status | TEXT | 否 / 'open' | CHECK 五态，索引 `idx_findings_project_status` | 当前状态投影 |
| student_flag | TEXT | 是 | CHECK('misreport') | 学生主张误报 |
| quote_hash | TEXT | 否 | 唯一约束见下 | 去重键 |
| created_at / updated_at | TEXT | 否 | 触发器维护 | 时间戳 |

约束：

```sql
CREATE UNIQUE INDEX ux_findings_dedup
  ON findings(project_id, paragraph_index, signal_type, quote_hash);
```

快照数组元素结构（JSON）：

```json
{
  "reference_id": 12,
  "seq_no": 3,
  "title": "…",
  "document_id": 5,
  "location": {"paragraph_index": 42, "char_start": 120, "char_end": 138}
}
```

### 8.7 `reviews`

| 字段 | 类型 | 可空/默认 | 约束与索引 | 用途 |
|---|---|---|---|---|
| id | INTEGER | 否 | PK | 主键 |
| project_id | INTEGER | 否 | FK projects ON DELETE CASCADE | 归属项目 |
| finding_id | INTEGER | 否 | FK findings ON DELETE CASCADE | 关联问题 |
| role | TEXT | 否 | CHECK('student','teacher') | 角色 |
| action_type | TEXT | 否 | CHECK('student_submission','teacher_decision') | 正式事件类型 |
| round_no | INTEGER | 否 | 参与唯一索引 | 轮次 |
| statement | TEXT | 是 | — | 学生说明 |
| conclusion | TEXT | 是 | CHECK('cleared','confirmed','need_more') | 教师结论 |
| reason | TEXT | 是 | — | 教师理由（cleared/confirmed 必填） |
| operator_label | TEXT | 是 | — | 展示用标识 |
| idempotency_key | TEXT | 是 | 部分唯一索引 | 幂等 |
| payload_hash | TEXT | 是 | — | 幂等键组成 |
| created_at / updated_at | TEXT | 否 | `updated_at = created_at`，触发器禁改 | 时间戳 |

约束：

```sql
CREATE UNIQUE INDEX ux_reviews_round_action
  ON reviews(finding_id, role, action_type, round_no)
  WHERE action_type IN ('student_submission','teacher_decision');

CREATE UNIQUE INDEX ux_reviews_idem
  ON reviews(idempotency_key) WHERE idempotency_key IS NOT NULL;
```

规则：追加式，只 INSERT；`role='student'` 时 `conclusion` 必须为 NULL；`role='teacher'` 时 `conclusion` 必须非空。

### 8.8 `attachments`

| 字段 | 类型 | 可空/默认 | 约束与索引 | 用途 |
|---|---|---|---|---|
| id | INTEGER | 否 | PK | 主键 |
| project_id | INTEGER | 否 | FK projects ON DELETE CASCADE | 归属项目 |
| finding_id | INTEGER | 否 | FK findings ON DELETE CASCADE | 强关联问题 |
| review_id | INTEGER | 是 | FK reviews ON DELETE SET NULL | 弱关联上传事件 |
| original_filename | TEXT | 否 | — | 仅展示，需转义 |
| stored_key | TEXT | 否 | UNIQUE | 内部存储键 |
| mime_type / file_ext | TEXT | 否 | — | 类型 |
| file_size | INTEGER | 否 | CHECK > 0 | 大小 |
| sha256 | TEXT | 否 | 索引 | 完整性辅助 |
| uploaded_by_role | TEXT | 否 | CHECK('student','teacher') | 上传角色 |
| created_at / updated_at | TEXT | 否 | 触发器维护 | 时间戳 |

### 8.9 `verification_records`

| 字段 | 类型 | 可空/默认 | 约束与索引 | 用途 |
|---|---|---|---|---|
| id | INTEGER | 否 | PK | 主键 |
| reference_id | INTEGER | 否 | FK `"references"` ON DELETE CASCADE | 关联文献 |
| batch_id | INTEGER | 是 | FK verification_batches；索引 | 所属批次 |
| source_type | TEXT | 否 | CHECK('live_api','local_cache','demo_data') | 来源类型 |
| source_name | TEXT | 否 | CHECK('Crossref','OpenAlex') | 来源名称 |
| query_kind | TEXT | 否 | CHECK('doi_lookup','bibliographic_search','title_search') | 查询方式 |
| query_status | TEXT | 否 / 'success' | CHECK 五值 | **查询是否成功** |
| match_status | TEXT | 是 | CHECK 四值；失败时必须 NULL | **单源**匹配结果 |
| query_hash | TEXT | 否 | 索引 `idx_vr_cache` | 缓存检索键 |
| query_value | TEXT | 是 | 截断 512 字符 | 查询串 |
| query_time | TEXT | 否 | — | 查询时间（独立于记录时间） |
| http_status | INTEGER | 是 | — | HTTP 状态码 |
| latency_ms | INTEGER | 是 | — | 耗时 |
| candidates_json | TEXT | 是 | Top3 摘要 | 候选 |
| best_candidate_json | TEXT | 是 | — | 最佳候选 |
| diff_json | TEXT | 是 | — | 字段差异 |
| error_code / error_message | TEXT | 是 | — | 可读错误 |
| created_at / updated_at | TEXT | 否 | 触发器维护 | 时间戳 |

索引：`idx_vr_ref_time(reference_id, query_time DESC)`、`idx_vr_cache(source_name, query_kind, query_hash, query_time DESC)`、`idx_vr_batch(batch_id)`。

规则：每次数据源查询尝试**各记一条**，不得把多来源压缩为一条。失败记录 `match_status` 必须为 NULL。

### 8.10 `verification_batches`

| 字段 | 类型 | 可空/默认 | 约束与索引 | 用途 |
|---|---|---|---|---|
| id | INTEGER | 否 | PK | 主键 |
| project_id | INTEGER | 否 | FK projects ON DELETE CASCADE | 归属项目 |
| document_id | INTEGER | 否 | FK documents | 版本级批次 |
| batch_status | TEXT | 否 / 'pending' | CHECK('pending','running','completed','partial','failed','interrupted') | 批次状态 |
| total_refs / done_refs / failed_refs | INTEGER | 否 / 0 | — | 进度计数 |
| unresolved_failures | INTEGER | 否 / 0 | — | 当前未解决失败数 |
| error_summary_json | TEXT | 是 | — | 可读失败摘要 |
| is_current | INTEGER | 否 / 0 | CHECK(0,1) | 是否当前批次 |
| started_at / completed_at | TEXT | 是 | — | 起止时间 |
| created_at / updated_at | TEXT | 否 | 触发器维护 | 时间戳 |

规则：

- 一个批次含多条文献；一条文献在一个批次内可产生多次来源查询。
- **不得**用"`verification_records` 中是否有记录"判断批次完成，必须以 `batch_status` 与每文献综合状态共同判定。
- 应用启动时把遗留 `running` 批次归一化为 `interrupted`；恢复只处理仍为 `unverified` 的文献。
- 只有"回退策略仍未完成 **且** 文献仍为 `unverified`"才计入未解决失败。

### 8.11 `report_snapshots`

| 字段 | 类型 | 可空/默认 | 约束与索引 | 用途 |
|---|---|---|---|---|
| id | INTEGER | 否 | PK | 主键 |
| project_id | INTEGER | 否 | FK projects ON DELETE RESTRICT | 归属项目 |
| document_id | INTEGER | 否 | FK documents ON DELETE RESTRICT | 生成时文档版本 |
| verification_batch_id | INTEGER | 是 | FK verification_batches ON DELETE RESTRICT | 依据批次 |
| report_status | TEXT | 否 | CHECK('draft','final') | 草稿/终版 |
| generated_at | TEXT | 否 | — | 生成时间 |
| snapshot_path | TEXT | 否 | UNIQUE | 快照文件路径 |
| sha256 | TEXT | 否 | — | **整个 HTML 文件字节**摘要 |
| document_version | TEXT | 否 | — | 版本标识（document_id + 文件摘要） |
| review_event_watermark | INTEGER | 否 | — | 纳入的最大 `reviews.id` |
| ref_state_json | TEXT | 否 | — | 生成时结构化引用与两种同步状态 |
| citation_sync_snapshot | TEXT | 否 | — | 生成时正文映射状态 |
| reference_list_sync_snapshot | TEXT | 否 | — | 生成时章节一致性状态 |
| created_at / updated_at | TEXT | 否 | `updated_at = created_at`，触发器禁改 | 时间戳 |

规则：

- 每次生成**新增**快照，**不得覆盖**既有快照。
- 草稿与终版均持久化为独立快照。
- HTML 内必须内嵌 `ref_state_json`、`review_event_watermark`、`generated_at`、`batch_id`，使文件单独存在时可解释纳入范围。
- 历史报告必须读取原快照；**不得**按当前 `references`/`findings`/`reviews` 重新拼装。
- 文件丢失或 SHA-256 不符 → 明确提示"快照异常，非原报告"，**不得静默重新生成冒充原报告**。
- SHA-256 仅为完整性辅助校验，不声称防篡改或可信时间戳。

### 8.12 `reference_number_changes`

| 字段 | 类型 | 可空/默认 | 约束与索引 | 用途 |
|---|---|---|---|---|
| id | INTEGER | 否 | PK | 主键 |
| operation_id | TEXT | 否 | 索引 `idx_rnc_op` | 同批操作分组 |
| document_id | INTEGER | 否 | FK documents ON DELETE CASCADE | 版本 |
| reference_id | INTEGER | 否 | FK `"references"` ON DELETE CASCADE | 文献身份 |
| old_seq | INTEGER | 是 | — | 变更前编号（创建留痕为 NULL） |
| new_seq | INTEGER | 是 | — | 变更后编号 |
| reason | TEXT | 否 | CHECK 六值 | 变更原因 |
| actor_role | TEXT | 否 | CHECK('student','teacher','system') | 操作主体 |
| detail_json | TEXT | 是 | — | 受影响引用位置 |
| changed_at | TEXT | 否 | — | 变更时间 |
| created_at / updated_at | TEXT | 否 | `updated_at = created_at`，触发器禁改 | 时间戳 |

`reason` 白名单：`initial`、`append`、`insert`、`delete`、`restore`、`manual_reorder`。

### 8.13 `reference_confirmations`

| 字段 | 类型 | 可空/默认 | 约束与索引 | 用途 |
|---|---|---|---|---|
| id | INTEGER | 否 | PK AUTOINCREMENT | 主键 |
| reference_id | INTEGER | 否 | FK `"references"` **ON DELETE RESTRICT** | 文献身份 |
| document_id | INTEGER | 否 | FK documents **ON DELETE RESTRICT** | 文档版本 |
| previous_status | TEXT | 是 | CHECK('matched','inconsistent','needs_review') 或 NULL | 人工前状态 |
| confirmed_status | TEXT | 否 | CHECK('matched','inconsistent','needs_review') | 本次人工结论 |
| confirmed_by_role | TEXT | 否 | CHECK('student','teacher') | 角色 |
| confirmed_by_user_id | TEXT | 是（仅 authenticated 填写） | — | 真实用户标识 |
| confirmed_by_label | TEXT | 否 | — | 展示标识 |
| actor_mode | TEXT | 否 / 'demo' | CHECK('demo','authenticated') | 身份模式 |
| confirmed_at | TEXT | 否 | — | 确认时间 |
| reason | TEXT | 否 | 应用校验：去首尾空白后 ≥10 字符 | 依据 |
| created_at / updated_at | TEXT | 否 | `updated_at = created_at`，触发器禁改 | 时间戳 |

索引：`idx_rc_ref_time(reference_id, confirmed_at DESC)`、`idx_rc_doc(document_id)`。

追加式保护：

```sql
CREATE TRIGGER trg_rc_no_update BEFORE UPDATE ON reference_confirmations
BEGIN SELECT RAISE(ABORT,'reference_confirmations is append-only'); END;
CREATE TRIGGER trg_rc_no_delete BEFORE DELETE ON reference_confirmations
WHEN (SELECT is_resetting FROM reset_guard WHERE id=1) = 0
BEGIN SELECT RAISE(ABORT,'reference_confirmations is append-only'); END;
```

### 8.14 `projection_repairs`

| 字段 | 类型 | 可空/默认 | 约束与索引 | 用途 |
|---|---|---|---|---|
| id | INTEGER | 否 | PK | 主键 |
| finding_id | INTEGER | 否 | FK findings ON DELETE CASCADE | 目标问题 |
| before_status / after_status | TEXT | 否 | CHECK 五态 | 修复前后 |
| repaired_at | TEXT | 否 | — | 修复时间 |
| reason | TEXT | 否 | — | 修复原因 |
| created_at / updated_at | TEXT | 否 | `updated_at = created_at`，触发器禁改 | 时间戳 |

用途说明：`verify_projection()` 默认只报告不一致；修复必须显式触发、单事务、留痕。修复事件**不是**审查事件，不得写入 `reviews`（会污染 `round_no` 计算）。

### 8.15 时间戳与不可变表

| 表类型 | `created_at` | `updated_at` | UPDATE | DELETE |
|---|---|---|---|---|
| 普通可更新表（`projects`、`documents`、`"references"`、`findings`、`attachments`、`verification_records`、`verification_batches`） | 创建时写入 | 由 `AFTER UPDATE` 触发器刷新 | 允许（受字段级触发器约束） | 按外键策略 |
| 追加式审计表（`reviews`、`reference_number_changes`、`reference_confirmations`、`report_snapshots`） | 创建时写入 | **插入时等于 `created_at`**，此后不变 | **拒绝** | **拒绝**（Demo 受控重置为唯一例外） |
| 修复留痕（`projection_repairs`） | 创建时写入 | 等于 `created_at` | 拒绝 | 拒绝 |

**冲突消解**：2.2 要求核心表都有 `updated_at`，2.3 要求审计表不可变。做法是保留列但不允许更新——`updated_at` 在 INSERT 时与 `created_at` 同值，`BEFORE UPDATE` 触发器直接 `RAISE(ABORT)`。**不得**部署自动刷新 `updated_at` 的通用触发器到这些表。

### 8.16 演示数据隔离与删除策略

- 所有项目级表通过 `projects.is_demo` 隔离；`demo_key` 唯一，用于幂等 seed。
- 查询层必须显式传入 `is_demo` 过滤，不允许默认混查。
- 非 demo 项目**不得**进入 Demo 重置流程。
- 重置只作用于 `is_demo=1` 的项目，执行前返回受影响清单并二次确认。
- 物理删除仅允许在受控重置事务中发生（见第 14 章）。

---

## 9. 参考文献编号管理（D6 详细规范）

### 9.1 三件事严格区分

| 事实 | 承载 | 含义 |
|---|---|---|
| 编号被重新分配 | `reference_number_changes` + `operation_id` | 系统已改变显示编号 |
| 学生查看/确认变更清单 | `documents.citation_sync_acked_at` | 学生已知悉，**正文未改** |
| 正文引用实际完成同步 | `documents.citation_sync='synced'` | 重传 DOCX 并通过机械检查 |

三者互不推出。确认清单**不得**置 `synced`。

### 9.2 末尾追加事务

```text
append_reference(document_id, payload, actor):
  BEGIN IMMEDIATE
    S = SELECT id, seq_no FROM "references"
        WHERE document_id=:d AND deleted_at IS NULL ORDER BY seq_no
    m = len(S)
    if S 非空 且 存在 S[i].seq_no != i+1:
        ROLLBACK; return require_repair            # 不连续→转人工，不得分配
    if 存在重复 seq_no 或 空 seq_no:
        ROLLBACK; return require_repair
    new_seq = m + 1
    INSERT INTO "references"(document_id, seq_no=:new_seq, ...)
    INSERT INTO reference_number_changes(operation_id=uuid4(), document_id=:d,
        reference_id=:new_id, old_seq=NULL, new_seq=:new_seq,
        reason='append', actor_role=:role, changed_at=now())
    执行新文献相关引用检查
    重算 reference_list_sync
    # 不修改 citation_sync
    ASSERT COUNT(有效)=m+1 AND MAX(seq_no)=m+1 AND COUNT(DISTINCT seq_no)=m+1
  COMMIT
  except: ROLLBACK; 编号/日志/同步状态均回到操作前
```

### 9.3 全量重排事务

```text
renumber(document_id, trigger, actor):
  # trigger ∈ {insert, delete, restore, manual_reorder}
  BEGIN IMMEDIATE
    S = SELECT id, seq_no FROM "references"
        WHERE document_id=:d AND deleted_at IS NULL ORDER BY seq_no, id
    new_map = { S[i].id: i+1 }
    op = uuid4()
    UPDATE "references" SET seq_no=NULL WHERE document_id=:d AND deleted_at IS NULL
    逐条回填 seq_no
    对 old ≠ new 的每条写 reference_number_changes(
        operation_id=op, reason=:trigger, old_seq, new_seq, reference_id,
        document_id, actor_role, changed_at)
    执行受影响正文引用检查，记录受影响位置
    UPDATE documents SET citation_sync='not_synced',
        citation_sync_operation_id=:op WHERE id=:d
    重算 reference_list_sync
    ASSERT MIN(seq_no)=1 AND MAX=m AND COUNT(DISTINCT)=m AND 无 NULL
    ASSERT EXISTS(reference_number_changes WHERE operation_id=:op)
  COMMIT
  except: ROLLBACK; 编号/日志/两同步状态一起复原
```

**禁止**：固定偏移量；分多次提交；页面层计算；编号已提交而日志或同步状态未提交。

### 9.4 还原一次完整重排

```sql
SELECT reference_id, old_seq, new_seq
FROM reference_number_changes
WHERE operation_id = :op
  AND old_seq IS NOT NULL
  AND reason IN ('insert','delete','restore','manual_reorder')
ORDER BY reference_id;
```

`initial` 与 `append` **不参与**还原。必须保留测试：同一事务中 1 条 `append` + 3 条 `manual_reorder`，按 `operation_id` 还原只得 3 条。

### 9.5 废弃清单

| 对象 | 处理 |
|---|---|
| `documents.next_seq_no` 字段 | 迁移中删除；`PRAGMA table_info(documents)` 验证不存在 |
| 该字段相关索引/触发器/查询 | 全部移除；全库检索 `next_seq_no` 必须为 0 命中 |
| "历史编号永不复用"业务断言 | 废止；改为"编号连续 + 日志可还原 + 快照冻结" |
| 恢复 = `MAX(seq_no)+1` | 废止；恢复触发全量重排 |

---

## 10. 两种同步状态与章节匹配（D4/D6）

### 10.1 定义与独立性

| 状态 | 定义 | 存储 | 禁止推导 |
|---|---|---|---|
| `citation_sync` | 正文引用编号 ↔ 当前系统参考文献编号映射 | `documents.citation_sync` | 不得由 `reference_list_sync` 推导 |
| `reference_list_sync` | DOCX 参考文献章节 ↔ 当前系统参考文献列表 | `documents.reference_list_sync` | 不得由 `citation_sync` 推导 |

两者各自三态：`unknown` / `not_synced` / `synced`。

### 10.2 `citation_sync` 转换

| 当前 | 事件 | 触发者 | 新状态 |
|---|---|---|---|
| unknown | 解析完成且正文映射机械检查通过 | 系统 | synced |
| unknown | 检查发现编号不可解析/不存在/映射异常 | 系统 | not_synced |
| unknown | 无法可靠建立映射 | 系统 | **unknown**（保持） |
| synced | 中间插入 / 删除 / 恢复 / 手动排序 | 系统 | not_synced |
| synced | 末尾追加且编号连续 | 系统 | **保持**（仍执行新文献引用检查） |
| synced | 重传新 DOCX | 系统 | 新行 unknown（不继承） |
| not_synced | 学生查看/确认清单 | 学生 | 不变（仅写 `acked_at`） |
| not_synced | 重传 + 机械检查通过 | 系统 | synced |
| not_synced | 检查失败 / 位置无法对应 | 系统 | not_synced |

机械检查覆盖：引用标记是否可解析、编号是否存在于当前有效集合、编号映射是否连续、已知编号变更是否在重传文档中按预期应用、文档版本是否一致。

### 10.3 `reference_list_sync` 转换

| 当前 | 事件 | 触发者 | 新状态 |
|---|---|---|---|
| unknown | 章节识别成功且全部条目唯一配对、无差异 | 系统 | synced |
| unknown | 存在任一差异 | 系统 | not_synced |
| unknown | 章节无法识别 / 解析覆盖不足 | 系统 | **unknown** |
| synced | 系统列表新增/删除/编辑/追加 | 系统 | 重算：全配 → synced；否则 not_synced |
| synced | 重传新 DOCX | 系统 | 新行 unknown |
| not_synced | 修正列表或重传后重算 | 学生/系统 | 全配 → synced；仍差异 → not_synced |
| not_synced | 章节无法解析 | 系统 | unknown |

### 10.4 独立性测试（必须五条全部存在）

1. 手动排序后，`citation_sync` 变为 `not_synced`。
2. 手动排序不改变集合，重算后 `reference_list_sync` 可仍为 `synced`。
3. 末尾追加后，`citation_sync` 保持原值。
4. 末尾追加但 DOCX 章节无新条目，`reference_list_sync` 必须为 `not_synced`。
5. 章节无法识别时，`reference_list_sync` 必须为 `unknown`。
6. 任一状态变化不得隐式修改另一个状态。

### 10.5 章节匹配确定性算法

**第一步：章节定位**
使用现有 DOCX 解析器定位参考文献章节，支持 2.2 列出的常见标题；记录识别结果与解析覆盖。无法识别 → `unknown`。

**第二步：确定性归一化**（每步必须配样例，不得删除有意义的文献信息）

| 步骤 | 规则 | 样例 |
|---|---|---|
| 1 | Unicode NFC 归一化 | 全角括号 → 半角 |
| 2 | 去除首尾空白，连续空白折叠为单空格 | `"  张三   2020 "` → `"张三 2020"` |
| 3 | 换行替换为单空格 | 悬挂缩进断行被接合 |
| 4 | 分离文献编号与正文：去除行首 `[n]`、`n.`、`(n)` 前缀，**编号单独记录** | `[3] 张三. …` → 编号 3，正文 `张三. …` |
| 5 | 标点处理：统一中文/英文标点映射，去除句末终止标点；**保留**作者分隔符、年份括号等语义标点 | `张三，2020。` → `张三,2020` |
| 6 | DOI 规范化：小写、去 `https://doi.org/`、`http://dx.doi.org/`、`doi:` 前缀、去尾部标点 | `DOI: 10.1000/ABC` → `10.1000/abc` |
| 7 | 字段比较边界：整条比较以归一化全文为准；字段级比较仅用于展示差异，不用于判定配对 | — |

**第三步：按位置逐条精确比对**
按两侧顺序比较归一化文本。相等 → 建立配对。**文本不同时，不得仅因位置相同就认定同一文献。**

**第四步：剩余条目集合级唯一配对**
对剩余项，若某归一化文本在两侧剩余集合中各出现**恰好一次** → 配对。出现重复或多候选 → 不配对。

**第五步：四类差异分类**

| 类别 | 触发条件 |
|---|---|
| DOCX 多出 | DOCX 剩余，且系统侧无任何可用配对 |
| 系统多出 | 系统剩余，且 DOCX 侧无任何可用配对 |
| 文本不一致 | 同位置两侧均存在，归一化文本不同，且**不存在**任何可靠同一身份依据（如相同 DOI） |
| 无法唯一确定 | 归一化文本重复出现、多候选可配对、或身份依据不足 |

**分类限制（必须写入界面与文档）**：当一条记录同时可能属于"文本不一致"与"无法唯一确定"时，一律归入"无法唯一确定"，不得强行判为文本不一致。若设置"无法唯一确定比例"阈值，必须标为**待校准参数**，说明用途与验证方式，不得称为标准。

**第六步：状态判定**

| 条件 | 状态 |
|---|---|
| 章节无法识别 | unknown |
| 解析覆盖不足 | unknown |
| 全部唯一配对且无差异 | synced |
| 存在 DOCX 多出 / 系统多出 / 文本不一致 | not_synced |
| 存在无法唯一确定 | 按可靠性规则判 not_synced 或 unknown，**不得**判 synced |

**不得把"未发现差异"与"没有能力发现差异"混为一谈。**

### 10.6 差异展示要求

每条差异至少含：DOCX 原文片段、DOCX 编号或位置、系统参考文献原文、系统编号、差异类型、自动配对依据、建议人工处理方式。MVP 可简化为计数 + 文本清单，但不得丢失依据。

---

## 11. 人工确认与机器核验分离（D7）

### 11.1 三层结构

| 层 | 承载 | 写入者 | 可被人工覆盖 |
|---|---|---|---|
| 机器核验结果 | `"references".match_status`、`verification_records`、Crossref/OpenAlex 原始记录 | `verification_service` | **否** |
| 当前人工投影 | `"references".human_review_status` | `confirmation_service`（投影） | 仅由人工事件更新 |
| 历史确认事实 | `reference_confirmations` | 仅 INSERT | **否** |

`previous_status` 与 `confirmed_status` 属于**人工确认状态域**（`matched`/`inconsistent`/`needs_review`），不得与机器 `match_status`（含 `not_found`/`unverified`）混用。

### 11.2 确认事务

```text
confirm_reference(reference_id, confirmed_status, reason, actor):
  BEGIN IMMEDIATE
    r = SELECT * FROM "references" WHERE id=:id AND deleted_at IS NULL
    断言 r 存在
    断言 confirmed_status ∈ {matched, inconsistent, needs_review}
    reason_norm = strip(reason)
    断言 char_count(reason_norm) >= 10        # 按字符计，不按 UTF-8 字节
    断言 actor.actor_mode ∈ {demo, authenticated}
    若 actor_mode='demo':
        断言 confirmed_by_user_id IS NULL
        断言 confirmed_by_label 包含"演示"
    INSERT INTO reference_confirmations(
        reference_id, document_id=r.document_id,
        previous_status = NULL if r.human_review_status = 'none' else r.human_review_status, confirmed_status,
        confirmed_by_role, confirmed_by_user_id, confirmed_by_label,
        actor_mode, confirmed_at=now(), reason=reason_norm)
    UPDATE "references" SET human_review_status=:confirmed_status WHERE id=:id
  COMMIT
  # 不触碰 match_status；不触碰 verification_records
```

### 11.3 历史保护

- 两个外键均为 `ON DELETE RESTRICT`：删除被确认的 reference 或关联 document 会被阻止。
- `UPDATE` / `DELETE` 由触发器拒绝（Demo 受控重置除外，见第 14 章）。
- 普通业务代码不得修改或删除既有确认记录。
- `human_review_status` 必须能由历史确认事件一致推导；出现不一致时必须显式修复并留痕。

### 11.4 理由长度校验

- 作用对象：`confirm_reference` 的 `reason` 字段。
- 先去除首尾空白，再按**字符数**计算（Python `len(str)`），**不按 UTF-8 字节数**。
- < 10 字符 → 不写入任何记录，返回可读错误，学生/教师可重新提交。
- **10 字是本产品的输入校验规则，不是学术规范或学术判断标准。**

### 11.5 Demo 身份规则

| 项 | 规则 |
|---|---|
| `actor_mode` | 必填，`demo` / `authenticated` |
| `demo` 下 `user_id` | 必须为 NULL |
| `demo` 下 `label` | 必须包含"演示" |
| 页面 | 常驻"身份未经真实认证" |
| 报告 | 确认记录旁标注 `demo` |
| 禁止 | 虚构教师姓名、学校、学号、真实用户 ID |
| `authenticated` | 仅在真正接入认证系统后启用；本轮不引入 RBAC |

---

## 12. 文献核验、批次记录与报告快照

### 12.1 判定原则（冻结）

1. `score` 只用于候选排序与界面展示，**不参与**任何 `matched/inconsistent` 判定。
2. 未经真实标注校准的标题相似度阈值不得单独决定状态。
3. 作者明确冲突不能被标题相似度抵消。
4. 作者缺失不能判 `matched`。
5. 年份缺失不能判 `matched`。
6. DOI 相同不代表其他字段必然正确。
7. DOI 不同但标题、作者高度相似 → `needs_review`。
8. 多候选无法用字段规则区分 → `needs_review`。
9. Crossref 与 OpenAlex 结论冲突 → `needs_review`。
10. 字段不足时不得为提高自动匹配率而放宽规则。
11. **2.3 新增**：DOI 一致、主标题相符但副标题有差异 → `needs_review`，保留 `title_raw/title_main/title_sub` 与差异，由人确认。

### 12.2 失败与历史成功

- 单次失败只写 `verification_records`（`query_status` 非 success，`match_status` 为 NULL）。
- `references.match_status` **不更新**；历史成功结果与时间保留。
- 页面并列展示"最近成功核验时间 + 本次失败原因 + 来源"。
- 不得因一次失败把历史 `matched` 改成 `not_found`。

### 12.3 双源策略

| 场景 | 规则 |
|---|---|
| OpenAlex 介入 | Crossref 零候选；Crossref 候选全部不足；Crossref 超时/5xx/429 重试耗尽 |
| 合并 | 以 DOI 为强键去重；无 DOI 用（归一化标题 + 年份）软键 |
| 同 DOI 不同字段 | 视为同一文献，取字段更完整者，差异记 `diff_json`，不重复计候选 |
| 来源冲突 | `needs_review` |
| 单源失败、另一源成功 | 以成功源形成综合结果；失败记录保留但不阻断 |
| 两源均失败 | `references.match_status` 保持 `unverified` |
| 禁止 | 将任一源失败表述为"文献不存在" |

### 12.4 批次完成判定

| # | 情况 | 判定 |
|---|---|---|
| 1 | Crossref 成功、无需 OpenAlex | 该文献完成 |
| 2 | Crossref 零候选、OpenAlex 成功 | 完成 |
| 3 | Crossref 失败、OpenAlex 按回退成功 | **完成**；失败记录保留但不计未解决 |
| 4 | 两源成功但冲突 | `needs_review`，批次 `partial`，不计失败 |
| 5 | 两源均失败 | 计入 `failed_refs`，该文献 `unverified` |
| 6 | 部分成功 | `batch_status='partial'` |
| 7 | 应用中途关闭后重启 | 启动归一化为 `interrupted`，续跑仅处理 `unverified` |

**未解决失败**：仅"回退未完成 **且** 仍 `unverified`"才计入。

### 12.5 报告快照规则

- 每次生成新增快照，不覆盖。
- `draft` 与 `final` 均持久化。
- 快照内嵌结构化参考文献信息、两种同步状态、事件水位、生成时间。
- 历史报告只读原快照；文件丢失或哈希不符必须提示异常。
- `report_snapshots.project_id / document_id / verification_batch_id` 均 `ON DELETE RESTRICT`，防止删数据抹掉历史报告关联。

### 12.6 报告门禁

终版报告需同时满足：

| # | 条件 | 判定 |
|---|---|---|
| G1 | 文档解析完成 | `parse_status ∈ {success, partial}` 且已生成覆盖声明；或学生已确认处理解析问题（G1 判定以 `docs/revisions/PaperProof_2.3_PDR_Addendum_04.DRAFT.md` 为准：A/B/C 三档 + 原因码） |
| G2 | 有效文献完成既定查询策略 | 与 G6 共用证据资格谓词（Addendum 05 第 2.3 节）与当前批次作用域：当前批次存在、唯一、归属正确且 `batch_status='completed'`；每条有效 reference 在当前批次内至少有一条有效成功事件（`source_type='live_api'`、`evidence_version=1`、内容指纹与当前内容一致）；不得以历史成功、缓存或演示数据替代；零有效文献不得空集通过；G2 与 G6 证据资格口径一致，G6 另含未解决失败与来源冲突检查 |
| G3 | 无未处理 `unverified` | 存在且回退未完成 → 不通过 |
| G4 | Finding 全关闭 | 零条亦满足，但必须标 `zero_findings`；有则须全为 `closed_*` |
| G5 | 无 `awaiting_supplement` | 存在即不通过 |
| G6 | 当前批次无未解决失败 | 只判当前 `batch_id`；历史批次失败不阻断 |
| G7 | 事件水位明确 | `review_event_watermark` 已写入快照 |

特别处理：`not_found` 是成功结果，可出终版；`needs_review` 必须如实列出，不得显示为 `matched`；当前批次仍有失败 → 仅草稿并列出条数；零条 finding 可满足 G4 但**不得**呈现为"教师已逐项复核"。

---

## 13. 状态机与审计事件

### 13.1 五种状态

仅允许：`open`、`student_submitted`、`awaiting_supplement`、`closed_cleared`、`closed_confirmed`。

### 13.2 转移表

| 当前 | 主体 | 正式操作 | 下一状态 |
|---|---|---|---|
| open | 学生 | 提交说明 | student_submitted |
| open | 教师 | 提交正式结论 | **拒绝** |
| student_submitted | 教师 | 需补充材料 | awaiting_supplement |
| student_submitted | 教师 | 予以通过 | closed_cleared |
| student_submitted | 教师 | 问题成立 | closed_confirmed |
| awaiting_supplement | 学生 | 再次提交说明 | student_submitted |
| closed_cleared / closed_confirmed | 任意 | 正式事件 | **拒绝** |

### 13.3 事件与投影

- `reviews` 是事实来源，`findings.status` 是投影。
- 事件写入与投影更新必须在**同一事务**。
- `reviews` 只追加；`updated_at = created_at`；触发器拒绝 UPDATE/DELETE。
- 页面浏览、查看附件、下载报告**不产生**正式事件。

### 13.4 轮次与幂等

```text
round_no(学生说明) = 已完成教师正式结论数 + 1
幂等键 = sha256(finding_id | role | action_type | round_no | payload_hash)
唯一约束：ux_reviews_round_action、ux_reviews_idem
同一幂等键重复提交 → 返回既有事件
同轮不同 payload → 明确冲突，不覆盖
并发 → 由数据库唯一约束兜底
```

### 13.5 投影校验与修复

- `verify_projection()` 默认**只报告**不一致，不改数据。
- 修复须显式维护入口触发：单事务重算 → 更新 `findings.status` → 写 `projection_repairs`（前后状态、时间、原因）。
- 修复不得静默，不得写入 `reviews`。

### 13.6 项目级汇总

必须区分（不得用 `all()` 在空列表上推导已复核）：

| 汇总项 | 条件 |
|---|---|
| `awaiting_student` | 存在 `open` 或 `awaiting_supplement` |
| `awaiting_teacher` | 存在 `student_submitted` |
| `teacher_review_completed` | 有 finding 且全部 `closed_*` |
| `zero_findings` | 零条 finding，**不等于**已复核 |
| `report_generated` | 存在终版快照 |

混合时页面必须并列显示各类数量。

---

## 14. Demo 重置与审计归档

### 14.1 流程

1. 确认目标项目 `is_demo=true`（否则直接拒绝）。
2. 读取需归档的审计记录（`reference_confirmations`、`reference_number_changes`、`reviews`、`projection_repairs`）。
3. 生成完整 JSON 归档。
4. 写入安全且唯一的路径 `storage/audit/{project_id}-{ts}.json`。
5. 校验文件可读并计算 SHA-256。
6. 归档验证通过后，开启数据库重置事务。
7. 在受控路径中按固定顺序删除：`reference_confirmations → reference_number_changes → projection_repairs → attachments → reviews → findings → "references" → verification_records → verification_batches → report_snapshots → documents → project`。
8. 删除成功后提交；失败则回滚。
9. 重置后执行完整性检查（无孤儿行、`PRAGMA foreign_key_check` 为空）。

### 14.2 受控删除机制

- 数据库内维护 `reset_guard(id=1, is_resetting INTEGER, project_id INTEGER, token TEXT)`。
- 仅在单一 Demo 重置事务内将 `is_resetting` 置 1，事务结束（提交或回滚）置 0。
- 审计表 `BEFORE DELETE` 触发器仅在 `is_resetting=1` **且** 目标行 `project_id` 与 `reset_guard.project_id` 一致时放行。
- 普通业务连接无法启用该路径（需显式维护入口 + token 校验）。
- **禁止**通过删除触发器完成重置。

### 14.3 原子性说明

文件写入与 SQLite 事务**不具天然原子性**：允许出现"归档成功但删除回滚"的多余归档文件（可接受），**不允许**"删除成功但归档不可用"。归档失败时禁止执行删除。

---

## 15. 迁移与回滚

### 15.1 迁移前检查

备份数据库（`VACUUM INTO 'paperproof.2.2.bak'`）；识别 SQLite 版本；检查现有表结构、外键、索引、触发器、视图；检查旧人工确认四字段；检查文档与参考文献关联；检查历史报告。

### 15.2 迁移步骤

| 步 | 操作 | 要点 |
|---|---|---|
| 1 | 备份 | 复制或 `VACUUM INTO` |
| 2 | 盘点 | 统计各 project 的 documents 数量与主文档唯一性 |
| 3 | 加列 | 全部可空或带默认；先加列后回填 |
| 4 | 停写旧字段 | `manual_decision*` 四字段只读 |
| 5 | 建新表 | `reference_confirmations`、`reference_number_changes`、`verification_batches`、`report_snapshots`、`projection_repairs`、`reset_guard` |
| 6 | 回填 `references.document_id` | 仅主文档唯一（`COUNT(main & is_current)=1`）的 project 自动回填 |
| 7 | 回填 `findings.document_id` | 同条件；歧义进入人工清单并**停止自动迁移** |
| 8 | 转换 `ref_seq_snapshot` → `ref_snapshots_json` | 规则见 15.3 |
| 9 | 迁移旧人工确认 | 必须核对 2.2 实际字段名与语义；本设计假设为 `manual_decision`、`manual_decision_by`、`manual_decision_at`、`manual_decision_basis`，**若与实现不符必须先核对再迁移，不得臆造** |
| 10 | 建索引与触发器 | 顺序：回填 → 建索引 → 建触发器（先建触发器会阻断回填） |
| 11 | 删除 `next_seq_no` | 见 15.4 |
| 12 | 删除旧人工确认四字段 | 见 15.4 |
| 13 | 一致性检查 | 见 15.5 |
| 14 | 切换 | 写 `schema_version=2.3` |

### 15.3 快照数组转换规则

- 有 `ref_seq_snapshot`：在当前 `findings.document_id` 下按 `seq_no` 匹配有效 reference → 构造一条数组元素。
- 匹配到多条 → 置 `[]` 并标 `snapshot_incomplete=1`。
- reference 已不存在 → `reference_id=NULL` 并标不完整。
- 无引用类 finding（如 `uncited_reference`）允许空数组。
- **绝不编造 reference_id 或映射。**

### 15.4 表重建（低版本 SQLite 删列）

1. 关闭应用，备份数据库。
2. `PRAGMA foreign_keys=OFF`（仅迁移会话）。
3. `BEGIN IMMEDIATE`。
4. 建 `documents_new` / `"references"_new`，字段为目标结构。
5. `INSERT INTO ..._new SELECT`（显式列名，不含待删列）。
6. `DROP TABLE 原表`；`ALTER TABLE ..._new RENAME TO 原名`。
7. 重建全部索引、触发器、视图。
8. `PRAGMA foreign_key_check` 必须为空。
9. 校验行数与抽样数据。
10. `COMMIT`；恢复 `PRAGMA foreign_keys=ON`。
11. 失败 → `ROLLBACK` 并还原备份，**不得留下半迁移状态**。

### 15.5 迁移后检查

表结构检查；关键字段检查；`PRAGMA foreign_key_check`；唯一性与连续编号检查（有效编号从 1 连续、无重复）；历史记录数量核对；关键数据抽样；`next_seq_no` 与 `manual_decision*` 全库 0 命中。

### 15.6 历史人工确认迁移限制

旧四字段只存最新一次。迁移**只能还原一条**记录，且必须在报告与迁移记录中写明：

> 迁移前仅保存最新一次人工确认状态，完整历史无法还原。

严禁：补造多条历史、编造时间、推测操作人、把旧机器核验状态伪装成人工确认。

---

## 16. 比赛演示设计

### 16.1 演示目标

重点演示：**文献核验 → 学生举证 → 教师复核 → 审查报告**。证据提示模块作为辅助展示，不应让不稳定的 AI 输出主导整个演示。

### 16.2 预置案例

1. **信息不一致案例**：DOI 对应记录与论文中填写的标题或其他关键字段不一致。
2. **未找到匹配案例**：当前数据源未找到足够匹配的记录，界面明确说明这不等于文献不存在。
3. **证据提示案例**：某个结论候选段落未检测到明确引用标记或数据标注，系统给出建议补充依据的提示。
4. **2.3 新增案例**：末尾追加一条系统文献但 DOCX 章节无对应条目 → `reference_list_sync` 为 `not_synced`，页面并列显示两种状态差异。
5. **2.3 新增案例**：人工确认一条副标题差异文献，展示机器结果、当前人工状态与历史确认三段。

### 16.3 演示要求

- 预置案例必须标注为演示数据。
- 真实 API、历史真实缓存、模拟数据必须清楚区分。
- 演示过程中必须完成学生说明、附件上传、教师复核和报告生成。
- 准备无网络或 API 不可用时的备用演示路径。
- 提供一个预置完整演示项目，含演示论文、参考文献、3 条预设待核验问题、学生说明、补充材料和教师复核记录，可一键进入完整审查报告。
- 演示项目及全部关联记录必须显著标记为演示数据，不得伪装成真实用户、真实教师或真实 API 查询记录。
- 提供侧边栏角色切换，界面必须明确标注这是比赛演示模式，不构成正式身份认证或权限安全系统。
- 演示数据初始化、重置只能作用于明确标记的演示项目，不得覆盖、修改或删除真实项目数据。
- 不使用"系统认定造假""AI 判定作弊"等展示文案。

### 16.4 演示稳定性设计（2.3 强调）

1. 演示前 24 小时用预置论文跑一次真实查询，让缓存落地；现场断网时"本地缓存"标签仍是真实结果。
2. 把需要网络的环节交给缓存，把现场真实操作集中在举证、复核、报告。
3. 备 3 / 5 / 8 分钟三套讲法，任一步卡住可跳到已完成的演示报告。
4. 演示前执行一次 Demo 重置，确保两种同步状态与人工确认处于预期演示值。

---

## 17. 非功能需求与验收标准

### 17.1 稳定性

- API 超时或限流时，应用不应整体崩溃。
- 能够按实时 API、缓存、演示数据的顺序兜底。
- 解析失败必须显示原因或明确提示。
- 文件上传失败应给出可理解的错误提示。
- 关键操作完成后数据应持久保存，页面刷新后可恢复。
- 所有外部 API 调用均应设置超时、有限重试和可读错误处理；不得因单条文献查询失败导致整篇论文流程崩溃。
- 文件上传、解析、AI 识别和报告生成等关键步骤应记录必要的结构化日志；日志不得包含 API 密钥或不必要的论文全文。
- 所有直接依赖必须在 `requirements.txt` 中锁定精确版本号；目标 Python 版本 3.11；版本必须经实际安装运行验证后写入。
- 必须提供 `.gitignore`，至少忽略 `.env`、`*.db`、`__pycache__/`、虚拟环境目录、测试缓存、`storage/`、`data/cache/` 及本地临时文件。
- API 密钥通过环境变量或本地 `.env` 配置，提供 `.env.example`，不得提交真实密钥。
- **2.3 新增**：编号重排、核验批次、报告生成、Demo 重置必须各自在单一事务边界内完成，失败整体回滚。

### 17.2 可解释性

每条待核验问题都必须能回答：系统发现了什么、原文在哪里、依据是什么、数据来自哪里、学生如何解释、教师如何复核。**2.3 新增**：每条编号变更必须能回答"何时、因何、由谁、影响了哪些引用位置"。

### 17.3 AI 输出约束与校验

- 大模型仅用于已限定的候选论点识别和证据缺口提示。
- AI 输出必须使用约定的标准 JSON 结构，由 Pydantic 严格校验字段、类型、必填项、枚举值、字符串长度及置信度范围。
- 只有通过结构校验且满足业务规则的输出才能进入业务层或写入数据库。
- JSON 解析或校验失败时允许有限次数重试；仍失败则降级为规则基线或明确不生成该条提示，并向用户展示可理解信息。
- AI 输出必须保留原文片段、章节/位置、触发依据和提示原因。置信度不得展示为学术风险概率。
- 对"结果表明""提升了""优于""验证了"等表达可作为候选线索，但关键词不能单独决定是否生成问题。

### 17.4 责任边界

- "未找到匹配"不等于文献不存在。
- 没有识别到引用标记不等于没有研究依据。
- 文献元数据匹配不等于文献支持论文论点。
- 系统提示不等于学术不端认定。
- 文件哈希不等于作者身份或原创性证明。
- 教师对单条提示的"予以通过"不等于整篇论文通过学校审核。
- **2.3 新增**：`citation_sync = synced` 仅表示正文引用编号机械一致性检查通过。
- **2.3 新增**：`reference_list_sync = synced` 仅表示 DOCX 参考文献章节与系统列表在归一化精确匹配下一致。
- **2.3 新增**：人工确认只表示人工审核结论，不表示文献真实、论点成立或学术规范已证明。

### 17.5 分阶段验收与回归测试

每个阶段都必须提供可操作验收说明：交付文件与范围、可复制执行的测试步骤、测试数据、每步预期页面表现与状态变化、预期数据库记录变化、明确的通过/失败标准。

每阶段完成后必须重跑本阶段测试及所有前序阶段回归测试。不得仅凭"页面能打开"或"代码无报错"判定通过。

建议阶段划分：

| 阶段 | 范围 |
|---|---|
| 一 | 项目骨架、配置、数据库初始化、基础页面 |
| 二 | DOCX 解析、参考文献提取、人工修正、引用提取、**编号管理与两种同步状态骨架** |
| 三 | Crossref/OpenAlex 查询、三层状态、批次、缓存与演示兜底 |
| 四 | 有限范围 AI 候选识别、JSON/Pydantic 校验与降级 |
| 五 | 学生说明、附件、教师复核、状态机、**人工确认与追加式历史** |
| 六 | 报告快照、完整端到端、异常测试、**Demo 重置与归档**、彩排 |

### 17.6 端到端验收

- [ ] 上传一份 DOCX 论文。
- [ ] 成功展示解析结果，或在失败时提供明确提示。
- [ ] 能够人工添加、删除和修改参考文献。
- [ ] 能够补充或修改 DOI。
- [ ] 能够提取支持范围内的方括号数字引用（含 `[1,3-5]`）。
- [ ] 末尾追加得到 `m+1` 且不改动已有编号；中间插入/删除/恢复/排序触发连续重排。
- [ ] 任一编号变更可通过 `operation_id` 还原完整新旧映射。
- [ ] 两种同步状态可分别展示，且互不推导。
- [ ] 能够完成至少一条文献元数据核验。
- [ ] 能够清楚区分实时 API、缓存和演示数据。
- [ ] 能够展示"已匹配""信息不一致""未找到匹配""待人工确认"。
- [ ] 查询失败不显示为"未找到匹配"。
- [ ] 能够生成至少一条带原文位置和解释的证据提示。
- [ ] 学生能够填写说明并上传补充材料。
- [ ] 教师能够在学生提交后选择三种复核结论并填写意见。
- [ ] 人工确认新增历史记录且不覆盖机器结果。
- [ ] 能够生成包含核验记录、举证记录、复核意见和免责声明的报告快照。
- [ ] 修改数据后打开历史报告，内容不变。
- [ ] 断网或 API 失败时，能够通过缓存或演示数据完成预设演示流程。

---

## 18. 开发优先级与执行原则

### P0：比赛 MVP 必须完成

- DOCX 上传与解析（含覆盖声明）。
- 参考文献章节识别与人工修正。
- 方括号数字引用提取（含区间与中文逗号）。
- **编号管理：末尾追加快路径 + 四类全量重排 + 追加式变更日志**。
- **两种同步状态（`citation_sync`、`reference_list_sync`）与确定性匹配算法**。
- Crossref 文献核验 + OpenAlex 辅助检索。
- 三层核验状态与来源展示。
- 实时 API、缓存和演示数据兜底。
- 有限范围的证据提示（三类规则）。
- 学生说明和补充材料上传。
- 教师复核与三种结论（五态状态机）。
- **人工确认追加式历史与身份规则**。
- 审查报告、报告快照与免责声明。
- **核验批次与报告门禁**。
- 端到端演示与异常处理。
- 数据库结构与全部约束、索引、触发器。
- AI JSON 输出和 Pydantic 严格校验。
- 完整预置演示项目、角色切换及演示数据隔离。
- **Demo 重置与审计归档**。
- Python 3.11 环境验证、精确依赖锁定、`.gitignore` 和密钥配置。
- 分阶段验收和全量回归测试。

### P1：P0 稳定后考虑

- 作者—年份制引用识别。
- 摘要主题初步匹配。
- 更完善的结论候选识别。
- PDF 附件在线预览。
- 更多文献字段和格式支持。

### P2：当前比赛版本不做

- 全文语义支持关系验证。
- 自动实验数据验证。
- 全文查重。
- AI 生成率判定。
- 自动学术不端判定。
- 多版本写作轨迹分析。
- Word/WPS 插件。
- 复杂高校管理系统。
- 全学科知识图谱。
- 真实身份认证与 RBAC。

### 开发顺序

1. 论文上传、解析、参考文献人工修正。
2. 编号管理与两种同步状态。
3. 文献核验、批次、引用提取与缓存兜底。
4. 学生举证、教师复核、人工确认、报告快照。
5. 增强有限范围的 AI 证据提示。
6. 完整流程测试、异常测试与演示彩排。

---

## 19. 产品表述规范

### 推荐使用

文献元数据核验、引用标记自动提取、待核验问题、证据提示、建议人工确认、学生情况说明、补充材料、教师复核、可解释、可举证、可复核、机械一致性检查、参考文献章节一致性。

### 禁止或避免使用

- 系统判定学术造假。
- 自动认定抄袭或作弊。
- 证明论文原创。
- 证明论文没有使用 AI。
- 保证文献真实或保证引用一定正确。
- 保证某文献支持某个论点。
- 把"已同步"表述为"引用已核实"或"论文已通过审查"。
- 把人工确认表述为"系统认定"。

---

## 20. 工程交付与开发约束

### 20.1 项目结构

沿用分层单体结构，允许在不改变分层原则的前提下增设 `tests/`、数据库迁移脚本和演示数据初始化模块。页面、业务服务、数据访问、解析器和外部集成必须保持职责分离。

### 20.2 演示模式边界

- 角色切换只用于比赛演示，不得宣称具备真实身份认证或生产级权限控制。
- 演示数据使用 `is_demo` 与 `demo_key` 管理。
- "重置演示项目"只能重置演示数据；批量删除必须明确展示影响范围。
- 审计记录在重置前必须归档；归档失败禁止删除。

### 20.3 依赖与运行环境

- 统一以 Python 3.11 为目标运行环境。
- 依赖版本必须实际安装、启动和测试后再精确锁定。
- 提供本地启动说明、环境变量说明、数据库初始化说明和演示数据恢复说明。
- 不在 MVP 中引入 FastAPI、React/Vue、PostgreSQL 或复杂任务队列。

### 20.4 代码依赖清理（2.3 强制）

- 移除 `next_seq_no` 的字段、索引、触发器、查询与文档引用；全库检索必须为 0 命中。
- 移除 `manual_decision`、`manual_decision_by`、`manual_decision_at`、`manual_decision_basis` 四个旧字段的读写代码。
- 移除"恢复编号 = MAX+1"与"追加即触发重排"的相关逻辑。
- 所有 SQL 中的 `references` 必须加双引号。

---

## 21. 测试要求

测试设计详见 `PaperProof_2.3_TEST_PLAN.md`。本 PDR 只规定强制要求：

1. 必须保留 2.2 已有验收条款，并整合 D6 组 12 条、D7 组 12 条、章节匹配 5 条与边界用例。
2. 每条测试必须同时断言数据库变化与页面显示，不得只测函数返回值。
3. 四类差异分类必须可单独验证，不能只验证最终同步状态。
4. 旧测试必须同步修改：N1 并入 6-1；N4/N5 增加排除 `append` 的断言；S3 收窄为仅对中间插入、删除、恢复、手动排序生效。
5. **所有测试标记"待实现、待运行"。不得声称已通过、不得编造日志或覆盖率、不得声称迁移成功。**

---

## 22. 未解决事项

详见 `PaperProof_2.3_OPEN_ISSUES.md`。本文不得把其中任何一项描述为已验证或已冻结。

---

## 23. 最终产品定义

PaperProof 2.3 是一个面向高校毕业论文审查场景的**论文证据核验与学术审查复核平台**。

它通过有限范围的文献元数据核验、正文引用检查、参考文献章节一致性检查与论文证据提示，帮助学生解释和补充研究依据，并帮助教师查看审查依据、学生材料和复核记录。

它不替代查重系统，不自动认定学术不端，也不替代教师和院校的最终学术评价。

**MVP 的成功标准不是功能数量，而是稳定完成一条真实、完整、可解释、可复核的论文审查流程。**

---

## 附录 A：全篇一致性审查记录（2.3 落盘前自检）

| # | 检查项 | 结论 |
|---|---|---|
| 1 | 产品定位与 2.2 一致 | 是 |
| 2 | MVP 业务闭环未被改变 | 是，仅新增编号与同步环节，未删环节 |
| 3 | D6 全章一致 | 是（5.10、5.11、9、10、16 相互引用一致） |
| 4 | D7 全章一致 | 是（8.13、11、12、16 一致） |
| 5 | 两种同步状态完全独立 | 是，10.1/10.4 明确禁止推导 |
| 6 | 是否存在用 `citation_sync` 推导 `reference_list_sync` | 无 |
| 7 | 是否存在用 `reference_list_sync` 推导 `citation_sync` | 无 |
| 8 | `append` 是否被错误描述为触发重排 | 无，5.10/9.2 明确快路径 |
| 9 | `append` 是否遗漏 `reference_list_sync` 重算 | 无，9.2 第 8 步 |
| 10 | `append` 是否错误改变 `citation_sync` | 无，已明确禁止 |
| 11 | `reference_number_changes` 是否把 append 当编号变更 | 否，9.4 还原条件排除 |
| 12 | `reference_confirmations` 是否存在 CASCADE | 无，两外键均 RESTRICT |
| 13 | 审计表不可变触发器与 Demo 重置是否冲突 | 已消解，14.2 受控标记 |
| 14 | Demo 身份是否被描述成真实认证 | 否，11.5 明确禁止 |
| 15 | 机器核验结果是否可能被人工覆盖 | 否，11.1/11.2 明确禁止 |
| 16 | `next_seq_no` 是否彻底废弃 | 是，9.5/15.2/20.4 三处要求清理 |
| 17 | 历史报告是否依赖当前数据反推 | 否，8.11/12.5 明确禁止 |
| 18 | 报告快照是否可能被覆盖 | 否，每次新增 |
| 19 | 迁移是否可能编造历史确认 | 否，15.6 明确禁止 |
| 20 | 时间戳触发器是否会破坏审计表 | 否，8.15 明确禁止通用刷新触发器 |
| 21 | 2.2 原有验收条款是否遗漏 | 未遗漏，17.6 已合并 |
| 22 | 字段命名、枚举、外键、状态转换是否冲突 | 未发现冲突 |
| 23 | 是否有未决事项被伪装成已冻结 | 无，第 22 章与 OPEN_ISSUES 明确列出 |

**文档完成不等于工程已验证。** 本文所有测试、迁移步骤、阈值与匹配算法均为设计，尚未实现与运行。
