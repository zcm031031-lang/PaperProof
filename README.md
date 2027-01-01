# PaperProof 0.4 — 论文证据核验与审查复核平台

> 版本标识：**PaperProof 0.4**（应用侧栏显示）。
> 本文档为 2026-12-23 提交冲刺阶段新增的最小交付说明；**本阶段未启动应用、未连接任何数据库、未运行测试**，文中"启动/初始化"步骤均标注为尚未在本阶段重新验证。

## 1. 项目简介与产品定位

PaperProof 面向"学生提交论文 — 教师复核引用问题"的场景，把论文中的引用与参考文献问题整理为**可追溯的证据链**：命中原文片段、学生回应、附件证据、教师结论，最终产出一份**固定、自包含的 HTML 证据报告**。

定位与边界：

- **比赛演示版**：无登录、无用户隔离、无权限体系；侧栏"演示身份"仅用于记录操作角色。
- **辅助检查工具**：不判定学术不端、不评价论文质量、不判断引用是否支持观点。
- **不做的事**：不修改用户论文原文，不覆盖历史结论，不删除历史报告快照。

## 2. 核心业务流程

1. 创建项目 → 上传 DOCX（仅 `.docx`，≤20 MB）
2. 解析正文、章节、段落与引用标记，生成**覆盖声明**（文本框/OMML 等覆盖不足会显式披露）
3. 提取参考文献条目 → 人工编辑/确认
4. 外部元数据核验（Crossref / OpenAlex，可选，需网络）
5. 正文引用与参考文献关联检查（方括号数字、上标数字）
6. 生成 Finding（原文片段 + 触发原因 + 位置）
7. 学生提交说明与附件
8. 教师复核并给出结论（逐条指向具体学生回应）
9. 门禁 G1–G7 判定（终版 / 草稿）
10. 生成自包含 HTML 报告快照 → 历史列表 → 打开 → 校验 → 下载

## 3. 技术架构

- UI：Streamlit 单入口（`app.py` + `ui/views.py`）
- 数据：SQLite（WAL，`database/schema.sql` + `database/migrations/`）
- 分层：`repositories/`（SQL）→ `services/`（业务）→ `ui/`（页面）
- 解析：`parsers/`（python-docx，规则基线）
- 核验：`integrations/`（Crossref / OpenAlex，带超时、退避重试、限流与本地缓存）
- 报告：`services/report_service.py` 渲染单文件 HTML（无外部资源、无脚本请求）
- 无前端框架、无服务端 API 网关、无队列、无容器依赖

## 4. 环境要求

- Python **3.11.9**（本地虚拟环境 `pyvenv.cfg` 记录的版本；其它 3.11.x 未验证）
- 依赖见 `requirements.txt`（含 `streamlit==1.68.0`、`python-docx`、`pydantic`、`pytest`）
- 操作系统：Windows（脚本为 PowerShell）；其它平台未提供启动脚本

## 5. 安装

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

> 本阶段未执行安装/升级；干净环境可复现性**尚未验证**。

## 6. 数据库初始化

| 库 | 路径 | 说明 |
|---|---|---|
| 正式库 | `data/paperproof.db` | `user_version=2301`；**本轮不迁移、不改写**（发布阻塞项 O17） |
| 演示/运行库 | `data/runtime/paperproof_0_1.db` | 通过 `PAPERPROOF_DB_PATH` 指向；由初始化脚本创建或迁移 |
| 演示/运行存储根 | `data/runtime/storage/` | 通过 `PAPERPROOF_STORAGE_DIR` 指向；含 uploads/attachments/reports/audit/backups/feedback |

```powershell
# 初始化或迁移运行库（-DbPath 必须显式指定；缺失即拒绝，且不会默认指向正式库）
.\scripts\init_db.ps1 -DbPath data\runtime\paperproof_0_1.db

# 只做完整性检查，不建库、不迁移（--db 必须显式指定；并设置独立存储根）
$env:PAPERPROOF_STORAGE_DIR="d:\PaperProof\data\runtime\storage"
.\.venv\Scripts\python.exe scripts\init_db.py --db data\runtime\paperproof_0_1.db --check-only
```

要点：

- 代码的 `SCHEMA_VERSION` 为 **2304**；`init_db.py` 会把低版本库按 `2302 → 2303 → 2304` 逐级迁移，任一步失败整体回滚、版本位不变，并在迁移前用 `VACUUM INTO` 备份到安全存储根内的 `backups/`。
- `scripts/init_db.py` **不再有默认 `--db`**：缺失即拒绝并提示"这不是常规操作"；`scripts/init_db.ps1` 同理要求显式 `-DbPath`。
- **不要**用默认路径初始化/迁移正式库：正式库 `data/paperproof.db` 与正式 `storage/` 默认被阻断；确需人工操作正式数据时必须在非测试进程显式设置 `PAPERPROOF_ALLOW_REAL_DB=1` 与/或 `PAPERPROOF_ALLOW_REAL_STORAGE=1`（不是常规操作，日志与页面会持续警示）。
- `scripts/init_db.ps1` 文件头注释中出现的"2302 运行库"为**历史文案**，不代表运行库实际版本；实际版本以 `--check-only` 输出为准。
- **运行库的实际版本本阶段未验证**（不允许连库）。若运行库不是 2304，应用启动会被启动探测拦截并提示。

## 7. 启动方式

```powershell
# 演示/开发启动（默认端口 8501；脚本内显式设置独立运行库与独立存储根）
.\scripts\run_app.ps1

# 指定运行库、存储根与端口
.\scripts\run_app.ps1 -DbPath data\runtime\paperproof_0_1.db -StorageDir data\runtime\storage -Port 8502

# 若父 shell 已设置 PAPERPROOF_DB_PATH / PAPERPROOF_STORAGE_DIR，必须显式确认才采用
.\scripts\run_app.ps1 -AcceptEnvironment
```

- `run_app.ps1` 在无参数、无继承环境变量时使用独立运行库 `data\runtime\paperproof_0_1.db` 与独立存储根 `data\runtime\storage`，不会回落正式库或正式 storage。
- 父 shell 中继承来的 `PAPERPROOF_DB_PATH` / `PAPERPROOF_STORAGE_DIR` / 正式数据确认开关不会被静默采用：必须用 `-DbPath` / `-StorageDir` 显式覆盖，或加 `-AcceptEnvironment` 显式确认，否则脚本拒绝启动（退出码 2）。
- 直接 `streamlit run app.py` 且**未设置任何 `PAPERPROOF_*` 环境变量**时，自动进入**自带只读公开演示模式**（见第 16 节），使用随仓库分发的演示库与演示存储根，不创建目录、不连接正式库/正式 storage；显式设置 `PAPERPROOF_DB_PATH` / `PAPERPROOF_STORAGE_DIR` 时保持原有行为（只设置部分变量或指向正式数据仍未显式确认时仍会被启动闸门拒绝）。
- 启动探测只读校验：库存在、`user_version == 2304`、`documents` 必需列齐全；不满足时显示阻断页并停止。
- **启动流程尚未在本阶段重新执行验证**；运行库版本未知时不得认为演示库可直接启动。

## 8. 数据目录说明

| 目录 | 内容 | 是否入库 |
|---|---|---|
| `data/demo/` | 演示数据存放位置（当前仅 `.gitkeep`） | 仅 `.gitkeep` |
| `demo/` | 随仓库分发的只读演示库 `paperproof_demo.db` 与演示存储 `storage/`（报告快照、附件、上传样例） | 是（只读打开，不写回） |
| `data/runtime/` | 运行库（SQLite 及 WAL/SHM） | 否 |
| `data/runtime/storage/` | 独立运行存储根（uploads/attachments/reports/audit/backups/feedback） | 否 |
| `storage/uploads/` | 上传的 DOCX 原件（正式 storage，默认阻断） | 否（用户数据） |
| `storage/attachments/` | 学生回应附件（正式 storage，默认阻断） | 否（用户数据） |
| `storage/reports/` | 报告快照 HTML（正式 storage，默认阻断） | 否（生成物） |
| `storage/backups/` | 迁移前备份（含真实库副本，正式 storage，默认阻断） | 否 |
| `storage/feedback/` | 反馈 JSONL（正式 storage，默认阻断） | 否 |
| `storage/audit/` | 运行期审计输出（正式 storage，默认阻断） | 否 |

## 9. 测试

```powershell
.\scripts\run_tests.ps1
# 或：.\.venv\Scripts\python.exe -m pytest -q
```

- 测试默认使用**每测试独立的临时目录**（`tests/conftest.py` 的 autouse 夹具，fail-closed）：`DB_PATH`、`STORAGE_DIR`、`UPLOADS_DIR`、`ATTACHMENTS_DIR`、`REPORTS_DIR`、`AUDIT_DIR`、`BACKUPS_DIR`、`FEEDBACK_DIR` 全部改指临时根；任一存储子目录未落在隔离存储根内、或临时根与真实 `data/`、`storage/` 双向互为祖先/后代，会直接失败。
- `tests/test_phase5_path_safety.py` 动态证明：临时根与真实 `data/`、`storage/` 双向不包含；数据库与六个 storage 子目录全部位于临时根内；并覆盖缺省拒绝、`non_test + real_database` 显式确认、脚本入口与 `init_db` 显式 `--db`。
- **本阶段未运行 pytest**；最近一次全量结果为 2026-12-22 Phase 3 阶段的历史记录（602 collected / 599 passed / 3 skipped / 0 failed），不代表当前代码状态。
- 已知 3 项 skip：两处符号链接/junction 创建受 Windows 权限限制、一处快照路径符号链接逃逸用例；**路径逃逸的符号链接分支尚未取得实证**。

## 10. 演示流程与证据等级

| 步骤 | 证据等级 |
|---|---|
| 1 启动应用、看到侧栏运行库与 `user_version` | 需现场验证（本阶段未启动） |
| 2 创建项目、上传 DOCX | 历史验收证据（0.4 页面测试）+ 当前代码静态确认 |
| 3 解析结果与覆盖声明 | 同上 |
| 4 参考文献确认 | 同上 |
| 5 元数据核验（Crossref/OpenAlex） | **本次未验证**（未发请求；历史记录显示两库核验记录为 0 行） |
| 6 引用一致性检查与 Finding | 历史验收证据 + 静态确认 |
| 7 学生回应与附件上传 | 历史验收证据 + 静态确认 |
| 8 教师复核 | 历史验收证据 + 静态确认 |
| 9 报告门禁 G1–G7 | 历史验收证据（Phase 3 测试） |
| 10 生成快照、历史列表、打开、下载 | 历史验收证据（Phase 3 自动化测试）；下载一致性未经本次真实浏览器复核 |

## 11. 外部网络依赖

- Crossref / OpenAlex 核验需要外网；`config.VERIFY_ENABLED` 可关闭网络请求（只展示既有记录）。
- **无网或核验未完成时**：门禁 G2 不满足，报告只能生成**草稿（draft）**。演示时应展示草稿并说明原因，不得绕过门禁、不得把草稿说成终版、不得预置虚假核验记录。
- 超时 / 429 / 5xx 属**查询失败**，不等于"未找到记录"；只有成功查询且无匹配才是 `not_found`。

## 12. 已知限制

1. **O16**：PDR G1 第二条路径（"学生已确认处理解析问题"）按 0.4 范围排除，**尚未实现**；当前只按"解析完成 + 覆盖声明"判定，解析失败/缺覆盖一律不通过。
2. **O17**：正式库仍为 2301，代码期望 2304，**未执行迁移**；属独立发布阻塞项，迁移前须单独审批。
3. **G6 无生产写入点**：`verification_batches` 在生产代码中只读不写，G6 实际恒为"无当前批次→通过"，快照 `verification_batch_id` 恒为空。
4. 真实外部核验**尚待验证**（历史记录 0 行）。
5. 3 项符号链接/junction 测试因 Windows 权限 skip，路径逃逸分支未实证。
6. 运行库与 `storage/` **无独立备份**；`storage/backups/` 内存在含真实业务数据的库副本。
7. 报告快照无 `project_id` 索引；超长正文不分页，只告警不截断。
8. 语义边界：`零 Finding ≠ 教师审核通过`；`未找到匹配 ≠ 文献不存在`；`元数据匹配 ≠ 论点被支持`；`SHA-256 ≠ 作者身份或防篡改`。
9. 演示身份无认证，任何打开页面的人都能切换角色。

## 13. 安全与隐私边界

- 报告为自包含 HTML，全部用户内容做 HTML 转义；不内嵌附件正文，只列元数据。
- `report_snapshots.sha256` 是 HTML 字节摘要，仅用于完整性校验，**不构成防篡改、时间戳或作者身份证明**。
- 报告与数据库不采集真实个人信息；演示请使用脱敏或自造论文。
- 提交代码时不得包含：`storage/` 下用户数据、`data/*.db*`、`.venv`、缓存、`.trae/attachments/`、日志与本地绝对路径。

## 14. 比赛材料

工作区**未发现可核对的官方提交规范**（无比赛通知、提交模板、申报书要求、视频规格或平台说明）。相关材料需由参赛方提供后再进行核对；本仓库不臆造任何提交格式或硬性指标。

## 15. 文档索引

- `PaperProof_2.3_PDR.md`：产品需求（冻结基线）
- `PaperProof_2.3_SCHEMA_CHANGES.md`：Schema 变更（含 2301→2304 增量）
- `PaperProof_2.3_OPEN_ISSUES.md`：开放问题与范围偏差（O16/O17 等）
- `PaperProof_2.3_TEST_PLAN.md`：测试计划
- `docs/decisions/`：ADR（含草案与已取代归档）
- `docs/revisions/`：PDR Addendum

## 16. 自带只读演示模式（在线演示）与验证记录

- **触发条件**：未设置任何显式运行配置（`PAPERPROOF_DB_PATH`、`PAPERPROOF_STORAGE_DIR`、`PAPERPROOF_ALLOW_REAL_DB`、`PAPERPROOF_ALLOW_REAL_STORAGE`），运行路径仍为默认值，且仓库内存在 `demo/paperproof_demo.db`；或显式设置 `PAPERPROOF_PUBLIC_DEMO=1` 且未指定其他运行配置。任何显式配置都保持原有行为，正式库与正式 storage 仍默认拒绝连接。
- **实现方式**：`app.py` 启动时由 `config.should_enter_bundled_demo()` 判定并调用 `config.enter_bundled_demo_mode()`，把 `DB_PATH` / `STORAGE_DIR` 指向 `demo/paperproof_demo.db` 与 `demo/storage/`，同时置为公开演示只读模式。演示库始终以 `mode=ro&immutable=1` 只读打开，不产生 `-wal` / `-shm` 侧车文件；`config.ensure_directories()` 在该模式下不创建任何目录；所有写入口由 `PublicDemoReadOnlyError` 拦截。
- **演示数据**：两个演示项目、各自终版报告快照与 G1–G7 门禁结果、学生说明与教师复核、附件样例；随仓库分发的 `demo/paperproof_demo.db` 为只读副本，不修改原始演示库。
- **验证记录（2027-01-01，本机）**：
  1. 干净环境 AppTest（清除全部 `PAPERPROOF_*` 与 `PYTEST_*`，不设 `PAPERPROOF_DB_PATH`）：首页显示公开演示提示；项目选择器列出两个演示项目；两个演示项目的全部 10 个页面均无异常渲染；两个项目的证据报告页均显示终版报告与历史快照「正常（文件与记录一致）」，并提供「下载该历史快照（HTML）」；上传页无文件上传器、反馈页无提交表单、侧栏无「新建项目」；演示库与 `demo/` 文件树在验证前后完全一致（未新增任何文件）。
  2. 干净环境实际启动 `streamlit run app.py --server.headless true`：`/_stcore/health` 返回 200，首页返回 200，启动日志无异常；演示资产保持不变。
  3. 写拦截：演示模式下 `db.write_transaction` 抛出 `PublicDemoReadOnlyError`；报告快照读取校验通过（`demo/paperproof_demo.db` SHA-256 与原始副本一致：`4e9eb75c57d650638985fa8932d304d2d5ffa030595102f480c7fbb2df10273d`）。
  4. 自动化回归：新增 `tests/test_bundled_demo_mode.py` 与 `tests/test_app_report_page.py` 共 14 项全部通过。
