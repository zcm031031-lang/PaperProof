# PaperProof 2.3 PDR Addendum 04（DRAFT）：G1 门禁口径变更

状态：DRAFT（实现已按本文件落地，待评审）
生效范围：G1（文档解析完成与覆盖声明校验）的判定规则、报告展示义务；对历史快照零溯及力。

## 1. 判定规则

G1 三档，档位与原因码一并写入门禁 detail 与报告内嵌 JSON（`g1_verdict`、`g1_reason_codes`）。

| 档位 | 条件 | 结论 |
|---|---|---|
| A（覆盖充分） | 声明七项合法，且无缺口、无截断、`section_coverage_sufficient=true` | 通过 |
| B（有缺口但已枚举） | 声明七项合法，缺口在 `section_affecting_unsupported` / `global_uncovered` 中逐条列出 | 通过，但必须履行第 2 节五条展示义务，摘要标 `limited_coverage` |
| C（覆盖不足） | 声明不合法、未枚举缺口、未识别参考文献章节、`parse_status` 非 success/partial 等 | 不通过，只能出草稿 |

声明合法性七项：顶层非空对象；`declared` 严格布尔 `true`；`section_coverage_sufficient` /
`content_truncated` / `reference_section_detected` 三键存在且为布尔；`paragraph_count` 为 ≥1
整数且 `scanned_paragraphs` 在 `0..paragraph_count`；`issues` 为 list。

自洽三条：`reference_section_detected=true` 时 `section_coverage_sufficient` 必须与
`section_affecting_unsupported` 是否为空一致；`content_truncated=false` 时
`scanned_paragraphs` 必须等于 `paragraph_count`；计数不得为布尔或浮点。

`declared` 降级为**存在性**标记：任何代码路径都不得由 `declared=true` 推出「覆盖充分」
或「检查完整」。判负必须写出原因码。

第二条路径（“或学生已确认处理解析问题”）当前无持久化事件，未实现；事件存在时只能把
“不通过”改述为“不通过（覆盖不足，已由学生确认处理，系统未验证）”，不改变草稿结论。

## 2. 展示义务（档 B 必须全部履行）

1. 报告首部固定警示 `LIMITED_COVERAGE_BANNER`；
2. 逐条列出 `section_affecting_unsupported` 与 `global_uncovered`；
3. 摘要区标注 `limited_coverage`；
4. 零 Finding 时写明“零条提示不等于已复核，且未覆盖区域的提示可能缺失”；
5. 全文禁止“全文已扫描 / 全文覆盖”类表述（渲染后自检，命中即拒绝发布）。

## 3. 对历史快照零溯及力

- G1 口径变更**不重算**任何既有 `report_snapshots`；历史快照按其生成时的门禁结论展示。
- 快照与当前文档版本无关联时（`document_id` 不是当前文档，或 `document_version` 不等于
  `documents.sha256`），只标注“该快照不属于当前文档版本”，其门禁结论不得当作当前结论。
- 不修改、不删除、不重建任何历史快照文件与记录。
