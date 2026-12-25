# PaperProof 2.3 修订差异清单（CHANGELOG）

> 基线：`PaperProof_2.2_PDR.md`（939 行，13 章）
> 说明：本清单只记录相对 2.2 的**实质变化**。未列出的章节表示保留原意或仅做编号/措辞调整。
> 约束：所有新规则均为设计，尚未实现与运行。

| 章节 | 2.2 原规则 | 2.3 修改内容 | 修改原因 | 影响范围 |
|---|---|---|---|---|
| 版本记录 | 无 2.3 | 新增 2.3 修订条目，保留 2.2 记录 | 受控增量修订可追溯 | 全文 |
| 2.2 非目标 | 未提及身份认证 | 明确"真实认证、RBAC、账户体系"不做 | 防止人工确认被误解为认证 | 11.5、20.2 |
| 4 核心流程 | 线性 8 步 | 增加编号变更分支与两种同步状态环节 | 编号与同步是显式业务事件 | 5.10、9、10 |
| 5.1 上传解析 | 仅要求提示失败 | 增加 `scan_coverage_json` 与 python-docx 七条技术边界 | 不得宣称全文扫描完成 | documents、页面提示 |
| 5.2 确认修正 | 允许增删改 | 明确元数据编辑不触发重排、不改 `reference_id`/`seq_no` | 区分"文本编辑"与"结构变化" | references、编号事务 |
| 5.3 引用提取 | `[1,3-5]` 列为增强项 | 列为支持项；新增五种异常与 `MAX_RANGE_SPAN=20` | 边界必须可配置可测 | citation_parser、解析异常 |
| 5.4 核验状态 | 四态 + 来源标签 | 增加三层语义（query/match/aggregate），失败不得写 not_found | 2.2 未区分查询失败与无结果 | verification_records、references |
| 5.5 缓存兜底 | 文件缓存目录 | 明确复用 `verification_records` 历史成功记录 | 避免双写不一致 | verification_service |
| 5.6 证据提示 | 单一"证据提示" | 落为三类规则 + 五类 reason_code + 季节豁免/降级 | 使规则可独立实现与测试 | finding_service、findings |
| 5.7 附件 | 单附件关联 | 明确 `finding_id` 强关联 + `review_id` 弱关联 | 消除归属歧义 | attachments |
| 5.8 教师复核 | 三种结论 | 结论映射到五态；未提交说明前禁止结论 | 状态机冻结要求 | reviews、findings.status |
| 5.9 报告 | 动态生成 | 改为快照冻结；增加两种同步状态、人工确认三段 | 报告需可复核且不可变 | report_snapshots |
| 6 页面 | 14 个视图 | 增加 8 条界面强制要求（并列状态、四类差异等） | 状态不得被合并显示 | pages |
| 7 技术架构 | 基础分层 | 新增 `sync_service`、`confirmation_service`、`reference_list_matcher`；页面禁算编号 | 职责边界 | services、parsers |
| 8 数据模型 | 7 张表 | 12 张表；新增字段、索引、触发器、不可变规则 | D6/D7 落地 | schema.sql |
| 8.5 references | 无软删除、无人工状态 | 增加 `document_id`、`deleted_at`、`human_review_status`、标题三段 | D6/D7 | references |
| 8.15 时间戳 | 统一 `updated_at` 自动刷新 | 审计表 `updated_at = created_at` 且禁改 | 不可变与统一时间戳冲突 | 四张审计表 |
| 新增 9 章 | 无 | 编号管理详细规范（三件事、两类事务、还原口径、废弃清单） | D6 冻结 | 全文 |
| 新增 10 章 | 无 | 两种同步状态与确定性章节匹配算法 | D4/D6 冻结 | sync、matcher |
| 新增 11 章 | 无 | 人工确认三层分离、理由校验、Demo 身份 | D7 冻结 | confirmations |
| 新增 12 章 | 分散 | 核验判定原则、双源、批次完成、报告快照、报告门禁 | 2.2 仅原则性描述 | verification、report |
| 新增 13 章 | 无状态机 | 五态转移、事件投影、幂等、修复、项目汇总 | 2.2 未定义状态枚举 | reviews、findings |
| 新增 14 章 | 仅"重置演示数据" | 受控重置标记 + 归档 + 原子性说明 | 审计不可删与重置冲突 | reset_guard、scripts |
| 新增 15 章 | 仅"迁移策略" | 14 步迁移、快照转换、表重建、检查清单、回滚 | 2.2 未给可执行步骤 | migrations |
| 16 演示设计 | 3 个预置案例 | 增加 2 个案例与稳定性设计 | 展示两种同步状态与人工确认 | demo 数据 |
| 17 非功能 | 稳定性/可解释/AI/边界/验收 | 增加事务边界、三条新增责任边界、阶段与验收项 | D6/D7 责任边界 | 全流程 |
| 18 优先级 | P0/P1/P2 | P0 增加编号、同步、人工确认、批次、快照、重置 | 新增必需闭环环节 | 开发计划 |
| 19 表述规范 | 禁用词表 | 增加"已同步≠已核实"等三条禁令 | 防止过度表述 | 全部文案 |
| 20 工程交付 | 目录与依赖 | 增加代码依赖清理要求（`next_seq_no`、旧四字段） | 废弃必须彻底 | 代码库 |
| 21 测试 | 分阶段验收 | 强制整合 D6/D7/匹配组；旧测试修改规则 | 防止新旧断言冲突 | tests |
| 23 最终定义 | 2.2 定义 | 增加"章节一致性检查"表述 | 反映新增能力 | 对外表述 |

## 被废弃的旧规则（必须同步清除）

| 旧规则 | 替代规则 | 清除范围 |
|---|---|---|
| `documents.next_seq_no` 单调递增分配 | 末尾追加校验连续后取 `m+1`；结构变化全量重排 | 字段、索引、触发器、查询、文档 |
| "历史编号永不复用"业务约束 | 编号连续 + `operation_id` 可还原 + 快照冻结 | 代码断言、测试预期 |
| 恢复软删除 = `MAX(seq_no)+1` | 恢复触发全量重排 | reference_service |
| "任何结构变化都触发重排"（含末尾追加） | 末尾追加走快路径 | 编号测试 N1/6-1 |
| 追加后无条件置 `citation_sync='not_synced'` | 追加不修改 `citation_sync` | 同步测试 S3 |
| `references.manual_decision` 四字段 | `human_review_status` + `reference_confirmations` | 字段、迁移、报告 |
| 单一同步状态概括两种一致性 | `citation_sync` 与 `reference_list_sync` | 页面、报告、测试 |
| "相似度足够高即视为章节一致" | 确定性归一化 + 精确匹配 + 四类分类 | matcher |
| `projects.report_generated_at / report_snapshot_path / report_content_hash` | `report_snapshots` 表 | 字段、报告服务 |
| 报告按当前数据动态重拼 | 只读快照 | report_service |
