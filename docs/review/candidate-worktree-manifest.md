# 工作区完整候选清单（未重新暂存）

> **来源：** `git diff HEAD`（HEAD → 当前工作区）。这是**未重新暂存的完整工作区候选**，不是已暂存候选；暂存区仍为 tree `fc5342ed...`。

- 基线 commit：`de58486`
- schema version：`2302`
- 文件数：44
- 总增删：`+8159 / -231`
- diff 字节数：394155；行数：9011
- `git diff HEAD` sha256：`27d866a60bae38e0d367cc9c380ee4464c5af72156420491153396f739438cca`

## 文件清单

### (根目录)

| 状态 | 文件 | +adds | -dels | 用途 |
|---|---|---|---|---|
| M | `PaperProof_2.3_TEST_PLAN.md` | 77 | 28 | 阶段一/逐条 uncited/supplement 测试状态同步 |
| M | `app.py` | 25 | 16 | 页面入口接入新视图 |
| M | `config.py` | 10 | 1 | 上传、引用区间与路径配置 |

### database

| 状态 | 文件 | +adds | -dels | 用途 |
|---|---|---|---|---|
| M | `database/db.py` | 36 | 2 | 版本 2302、真实库无条件守卫（含备份） |
| A | `database/migrations/0002_2301_to_2302.sql` | 12 | 0 | 2301→2302 迁移 |
| M | `database/schema.sql` | 2 | 0 | 新增引用诊断字段 |

### docs

| 状态 | 文件 | +adds | -dels | 用途 |
|---|---|---|---|---|
| A | `docs/decisions/ADR-013-phase2-p0-docx-and-reference-list-sync.md` | 92 | 0 | P0 覆盖与双状态决策、真实库三层拦截 |
| A | `docs/decisions/ADR-014-phase2-p1-citation-sync.md` | 93 | 0 | P1 引用同步决策与冲突状态 |
| A | `docs/decisions/ADR-015-phase2-semantic-freeze.md` | 76 | 0 | 语义冻结、方案 C、逐条 uncited、supplement 修正 |
| M | `docs/revisions/PaperProof_2.3_PDR_Addendum_01.md` | 194 | 9 | R14–R38 增量规则与待定项 |

### parsers

| 状态 | 文件 | +adds | -dels | 用途 |
|---|---|---|---|---|
| A | `parsers/__init__.py` | 5 | 0 | 解析包初始化 |
| A | `parsers/citation_parser.py` | 460 | 0 | 正文引用提取、编号匹配、逐条 uncited 五维判定 |
| A | `parsers/docx_parser.py` | 564 | 0 | 段落/表格解析、覆盖声明、UTF-8 字节上限、格式信号 |
| A | `parsers/normalization.py` | 156 | 0 | 文献文本归一化 |
| A | `parsers/reference_list_matcher.py` | 273 | 0 | 四类差异匹配与身份开关 |
| A | `parsers/reference_parser.py` | 134 | 0 | 参考文献章节识别与条目抽取 |

### repositories

| 状态 | 文件 | +adds | -dels | 用途 |
|---|---|---|---|---|
| A | `repositories/document_repo.py` | 110 | 0 | 文档读写、当前主文档切换、supplement is_current |
| M | `repositories/project_repo.py` | 20 | 0 | 项目查询 |
| A | `repositories/reference_repo.py` | 141 | 0 | 参考文献读写、软删除与有效编号 |

### scripts

| 状态 | 文件 | +adds | -dels | 用途 |
|---|---|---|---|---|
| M | `scripts/init_db.py` | 13 | 1 | 初始化/迁移、真实库与探测守卫 |

### services

| 状态 | 文件 | +adds | -dels | 用途 |
|---|---|---|---|---|
| A | `services/paper_service.py` | 307 | 0 | 上传解析、版本事务、main/supplement 隔离 |
| M | `services/project_service.py` | 27 | 0 | 项目服务 |
| M | `services/reference_service.py` | 609 | 155 | 19 步重排/追加快路径 |
| A | `services/sync_service.py` | 689 | 0 | 两状态唯一写入口、stale、逐条 uncited |

### tests

| 状态 | 文件 | +adds | -dels | 用途 |
|---|---|---|---|---|
| M | `tests/conftest.py` | 112 | 0 | 临时库隔离、DOCX 构造器（表格/上标） |
| A | `tests/test_app_sync_page.py` | 279 | 0 | AppTest 页面状态/措辞/逐条 uncited |
| A | `tests/test_append_reference.py` | 236 | 0 | 追加快路径 |
| A | `tests/test_citation_parser.py` | 159 | 0 | 引用格式/异常/编号检查 |
| A | `tests/test_citation_sync.py` | 536 | 0 | 匹配/失效/独立性/逐条 uncited |
| A | `tests/test_docx_coverage.py` | 253 | 0 | 覆盖、表格、UTF-8 字节 |
| M | `tests/test_migration_2200.py` | 10 | 4 | 版本期望 2302 |
| M | `tests/test_migrations.py` | 21 | 12 | 2302 迁移链 |
| A | `tests/test_normalization.py` | 71 | 0 | 归一化 |
| A | `tests/test_paper_service.py` | 470 | 0 | 上传/竞态/重传/supplement 生命周期 |
| A | `tests/test_real_db_guard.py` | 97 | 0 | 真实库连接/初始化/探测/备份/CLI 拦截 |
| A | `tests/test_reference_list_matcher.py` | 274 | 0 | 分类/身份开关 |
| A | `tests/test_reference_mutations.py` | 309 | 0 | 19 步变更 |
| A | `tests/test_reference_parser.py` | 112 | 0 | 章节抽取 |
| M | `tests/test_renumber.py` | 9 | 3 | 重排状态期望 |
| M | `tests/test_schema.py` | 12 | 0 | 默认值保护 |
| A | `tests/test_sync_status.py` | 282 | 0 | 状态映射/独立性 |

### ui

| 状态 | 文件 | +adds | -dels | 用途 |
|---|---|---|---|---|
| A | `ui/__init__.py` | 1 | 0 | UI 包初始化 |
| A | `ui/view_models.py` | 283 | 0 | 状态/差异/逐条 uncited 视图模型 |
| A | `ui/views.py` | 508 | 0 | 页面渲染、stale 与 uncited 分档措辞 |

## 明确排除

排除匹配数：`0`（data/paperproof.db、WAL/SHM、备份、上传件、.venv、缓存、临时结果）

## 敏感信息扫描

- 严格密钥/口令/私钥：`0`
- token 类：`14`（需逐条判断是否为内部字段/运行时变量）
- PII：`0`
- 本机绝对路径/用户名：`0`
- `ADR-008-010` 的 3 处本机路径为仓库遗留，未纳入本候选，未修改。

