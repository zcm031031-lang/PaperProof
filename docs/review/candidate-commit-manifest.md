# 候选提交审阅清单（candidate commit manifest）

> **对应版本：** 本清单与 `candidate-commit.diff` 对应暂存区 tree `fc5342ed8723fd965815e313ec8eab42936e3464`（44 文件 / +7230 / -230）。
> 2026-12-16 的工作区修正（O10 路径脱敏、真实库守卫、零引用分档、表格覆盖、UTF-8 字节上限等）**尚未重新暂存**，因此不在本清单与 diff 中；差异见当轮报告 D 节。两份审阅文件仍为未跟踪状态。

- **基线 commit：** `de584861e51f7edd0ccba2cca9d66fb8fb2343c3`（短 `de58486`）
- **当前 schema version：** `2302`（`database/db.py: SCHEMA_VERSION`）
- **暂存文件数：** 44
- **总增删行数：** `+7230 / -230`
- **暂存区 tree：** `fc5342ed8723fd965815e313ec8eab42936e3464`
- **状态：** 仅暂存，未提交。本清单与 `candidate-commit.diff` 属于审阅产物，**未加入暂存区**。
- **说明：** 本清单行数取自 `git diff --cached --numstat`，未估算。

## 1. 逐文件清单

### 仓库根目录

| 状态 | 路径 | +adds | -dels | 用途 |
|---|---|---|---|---|
| M | `PaperProof_2.3_TEST_PLAN.md` | 68 | 28 | 同步 P0/P1 测试状态、方案 C、编号异常口径 |
| M | `app.py` | 25 | 16 | 页面入口接入上传/引用同步视图 |
| M | `config.py` | 10 | 1 | 上传限制、引用区间上限、真实库路径常量 |

### database

| 状态 | 路径 | +adds | -dels | 用途 |
|---|---|---|---|---|
| M | `database/db.py` | 35 | 2 | 版本 2302、真实库测试拦截、连接与事务 |
| A | `database/migrations/0002_2301_to_2302.sql` | 12 | 0 | 新增引用诊断字段迁移 |
| M | `database/schema.sql` | 2 | 0 | `citation_sync_detail_json` / `checked_at` 字段 |

### docs

| 状态 | 路径 | +adds | -dels | 用途 |
|---|---|---|---|---|
| A | `docs/decisions/ADR-013-phase2-p0-docx-and-reference-list-sync.md` | 91 | 0 | P0 覆盖边界、双状态独立、真实库事件 |
| A | `docs/decisions/ADR-014-phase2-p1-citation-sync.md` | 93 | 0 | P1 引用提取/匹配/状态/迁移决策 |
| A | `docs/decisions/ADR-015-phase2-semantic-freeze.md` | 63 | 0 | 阶段一语义冻结、D 项变更、方案 C |
| M | `docs/revisions/PaperProof_2.3_PDR_Addendum_01.md` | 183 | 8 | R14–R28 增量规则与冲突/风险记录 |

### parsers

| 状态 | 路径 | +adds | -dels | 用途 |
|---|---|---|---|---|
| A | `parsers/__init__.py` | 5 | 0 | 解析包初始化 |
| A | `parsers/citation_parser.py` | 381 | 0 | 正文引用格式提取、异常诊断、编号匹配 |
| A | `parsers/docx_parser.py` | 519 | 0 | DOCX 段落/表格解析与覆盖声明 |
| A | `parsers/normalization.py` | 156 | 0 | 参考文献文本/DOI 归一化 |
| A | `parsers/reference_list_matcher.py` | 273 | 0 | 四类差异匹配与身份依据开关 |
| A | `parsers/reference_parser.py` | 134 | 0 | 参考文献章节识别与条目抽取 |

### repositories

| 状态 | 路径 | +adds | -dels | 用途 |
|---|---|---|---|---|
| A | `repositories/document_repo.py` | 109 | 0 | 文档版本读写 |
| M | `repositories/project_repo.py` | 20 | 0 | 项目查询补充 |
| A | `repositories/reference_repo.py` | 141 | 0 | 参考文献读写、软删除、有效列表 |

### scripts

| 状态 | 路径 | +adds | -dels | 用途 |
|---|---|---|---|---|
| M | `scripts/init_db.py` | 13 | 1 | 迁移链、备份/回滚、真实库 CLI 守卫 |

### services

| 状态 | 路径 | +adds | -dels | 用途 |
|---|---|---|---|---|
| A | `services/paper_service.py` | 305 | 0 | 上传解析、版本重读、原子写入 |
| M | `services/project_service.py` | 27 | 0 | 项目创建/查询 |
| M | `services/reference_service.py` | 609 | 155 | 19 步变更、追加快路径、重排守卫 |
| A | `services/sync_service.py` | 584 | 0 | 两状态唯一写入口与诊断 |

### tests

| 状态 | 路径 | +adds | -dels | 用途 |
|---|---|---|---|---|
| M | `tests/conftest.py` | 83 | 0 | 临时库隔离、DOCX 构造器 |
| A | `tests/test_app_sync_page.py` | 213 | 0 | AppTest 页面/双状态/引用诊断 |
| A | `tests/test_append_reference.py` | 236 | 0 | 追加快路径与回滚 |
| A | `tests/test_citation_parser.py` | 159 | 0 | 引用格式、区间、异常、位置 |
| A | `tests/test_citation_sync.py` | 378 | 0 | 引用匹配、缺失、未引用、失效、独立性 |
| A | `tests/test_docx_coverage.py` | 124 | 0 | 覆盖判定 10 项 |
| M | `tests/test_migration_2200.py` | 10 | 4 | 2200→2302 全链路期望 |
| M | `tests/test_migrations.py` | 21 | 12 | 2302 迁移链、备份、失败回滚 |
| A | `tests/test_normalization.py` | 71 | 0 | 归一化纯函数 |
| A | `tests/test_paper_service.py` | 304 | 0 | 上传、竞态、重传、缺失章节 |
| A | `tests/test_real_db_guard.py` | 49 | 0 | 真实库三层拦截 |
| A | `tests/test_reference_list_matcher.py` | 274 | 0 | 八类分类、身份开关、重复 |
| A | `tests/test_reference_mutations.py` | 309 | 0 | 19 步变更与审计 |
| A | `tests/test_reference_parser.py` | 112 | 0 | 章节识别与条目抽取 |
| M | `tests/test_renumber.py` | 9 | 3 | 状态与编号期望 |
| M | `tests/test_schema.py` | 12 | 0 | 引用状态默认值保护 |
| A | `tests/test_sync_status.py` | 282 | 0 | 状态映射、独立性、文案 |

### ui

| 状态 | 路径 | +adds | -dels | 用途 |
|---|---|---|---|---|
| A | `ui/__init__.py` | 1 | 0 | UI 包初始化 |
| A | `ui/view_models.py` | 269 | 0 | 状态/差异/引用诊断视图模型 |
| A | `ui/views.py` | 456 | 0 | 上传页、同步页、引用诊断与边界文案 |

## 2. 明确排除（实际核验）

核验命令：

```powershell
$files = git diff --cached --name-only
$bad = $files | Where-Object { $_ -match '(^|/)data/paperproof\.db(-wal|-shm)?$|(^|/)(data|storage)/backups/|(^|/)backups/|(^|/)uploads?/|(^|/)\.venv/|__pycache__|\.pytest_cache|(^|/)\.trae/|\.log$|\.tmp$|\.db(-wal|-shm)$' }
"EXCLUDED_MATCH_COUNT=$($bad.Count)"
$bad
```

实际输出：

```text
EXCLUDED_MATCH_COUNT=0
```

另核验真实库未被触碰：

```powershell
Get-ChildItem data\paperproof.db* | Select-Object Name,Length,LastWriteTime
```

```text
Name          Length LastWriteTime
----          ------ -------------
paperproof.db 188416 2026/12/13 21:39:36
```

**明确排除类别：** `data/paperproof.db` 及 `-wal/-shm`、`data/backups/` 与 `storage/backups/`、上传件、`.venv/`、`__pycache__/`、`.pytest_cache/`、`.trae/` 附件、日志/临时结果、O10 冻结副本。核验结果均为 0 命中。

## 3. 敏感信息扫描（实际命令与结果）

### 3.1 密钥/口令类严格模式

```powershell
git diff --cached | Select-String -Pattern '(api[_-]?key|secret|password|passwd)\s*[:=]|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|BEGIN [A-Z ]*PRIVATE KEY' -CaseSensitive:$false
```

```text
STRICT_SECRET_HITS=0
```

结论：无硬编码密钥、token 值、口令或私钥。

### 3.2 token / 凭证样式标识

```powershell
git diff --cached | Select-String -Pattern 'token\s*[:=]|authorization|bearer|credential|cookie' -CaseSensitive:$false
```

```text
CREDENTIAL_LIKE_HITS=14
```

命中逐条说明：

| 命中类型 | 次数 | 说明 |
|---|---|---|
| `raw_token=match.group(0)` / `raw_token: str` | 2 | 正文引用“原始片段”字段，非凭证 |
| `secrets.token_hex(TOKEN_BYTES)` | 1 | 运行时随机生成重排守卫 token，非硬编码凭证 |
| `_close_guard(..., token)`、`guard[0] != token`、`DELETE FROM renumber_guard ... token = ?` | 9 | 重排守卫内部 token 变量/SQL 参数 |
| `_open_guard` 返回值解包 `operation_id, token` | 2 | 同上 |

另：裸词 `token` 共 62 处，绝大多数为 `raw_token` 标识符；未发现 `token = "..."`、Bearer、Authorization、Cookie 等凭证值。

### 3.3 绝对本机路径

```powershell
git diff --cached | Select-String -Pattern '[A-Za-z]:[\\/]|/Users/|/home/'
```

```text
ABSOLUTE_PATH_HITS=4
```

命中项：

| # | 内容 | 说明 |
|---|---|---|
| 1 | `C:\Users\Lenovo\AppData\Local\Temp\o10\results\`（`docs/revisions/PaperProof_2.3_PDR_Addendum_01.md:288`） | **唯一真实本机绝对路径**，记录 O10 临时结果位置，含本机用户名；不是凭证。**建议入库前由用户决定是否脱敏为 `<TEMP>/o10/results/`**。本轮按“不改动暂存区”要求未修改。 |
| 2–4 | `https://doi.org/...`、`http://dx.doi.org/...` | 测试用 DOI/URL 字符串，不是本机路径。 |

### 3.4 真实姓名 / 学号 / 联系方式

```powershell
git diff --cached | Select-String -Pattern '学号|student_id|student_no|身份证|手机号|\b20\d{8}\b|@[A-Za-z0-9.-]+\.(com|cn|edu)' -CaseSensitive:$false
```

```text
PII_HITS=0
```

测试数据中 `张三/李四/王五/赵六` 共 136 处，均为虚构示例姓名，不是真实个人信息；未发现真实姓名、学号、身份证、手机号或邮箱。

## 4. 审阅产物处理

- 本文件与 `candidate-commit.diff` 位于 `docs/review/`，**未加入暂存区**。
- 暂存集合保持 44 个文件不变；如需确认，可对比暂存区 tree `fc5342ed8723fd965815e313ec8eab42936e3464`。
