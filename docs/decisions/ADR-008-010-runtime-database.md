# ADR-008 / ADR-009 / ADR-010：Python 运行时基线、数据库路径与事务锁策略

- **状态：** 已确认（用户于阶段一 A 决策确认 D8 / D9 / D10）
- **日期：** 2026-12-13
- **范围：** 运行环境与持久化基础设施，不涉及业务规则、数据模型、状态机、编号机制、核验机制与报告快照机制
- **上位文档：** `PaperProof_2.3_PDR.md`（唯一基线，本 ADR 不覆盖其原文）
- **配套修订：** `docs/revisions/PaperProof_2.3_PDR_Addendum_01.md`
- **后续 ADR：** `docs/decisions/ADR-011-project-status-and-renumber-guard.md`（G1 项目状态聚合、G6 重排 guard、2300→2301）

## 0. 验证状态分级

| 标记 | 含义 |
|---|---|
| 已验证 | 已在当前机器实际执行命令并取得真实输出 |
| 已落地未验证 | 配置/代码已写入，但尚未执行对应测试 |
| 待验证 | 已知需要实测，当前无数据，禁止表述为已通过 |

---

## ADR-008：Python 运行时基线

### 决策

1. 安装 Python 3.11 最新可安装补丁版本，不用系统 3.14.4 创建项目环境。
2. 在 `d:\PaperProof` 以 3.11 解释器创建 `.venv`，所有项目依赖只装在 `.venv` 内。
3. 不修改 3.14 的安装目录与其 site-packages，不使用已失效的 `py -3.12` 启动器条目。
4. 版本判断统一使用 `sqlite3.sqlite_version`（3.14 已移除 `sqlite3.version`，3.11 仍保留，但不得依赖）。

### 原因

- PDR 三处明确规定目标运行环境为 Python 3.11（7.2 技术选型、17.1 依赖与锁定、20.3 依赖与运行环境）。
- Python 3.14 的 `sqlite3` 模块移除了 `sqlite3.version` 属性，且 CPython 3.14 与 Streamlit / python-docx 的兼容性未经本项目验证。
- 项目级 venv 可把依赖锁定与全局解释器隔离，避免污染其他项目。

### 实施记录（已验证）

| 项 | 结果 |
|---|---|
| 安装方式 | `winget install --id Python.Python.3.11 --exact --scope user --silent` |
| 安装版本 | Python 3.11.9（`tags/v3.11.9:de54cf5, Apr 2 2024`，MSC v.1938 64bit） |
| 解释器路径 | `<Python 3.11 安装目录>\python.exe` |
| 该解释器链接的 SQLite | 3.45.1（≥ 3.35.0 门槛） |
| venv | `d:\PaperProof\.venv`，`sys.executable = D:\PaperProof\.venv\Scripts\python.exe` |

### 偏离与已知副作用（需确认，不擅自改决策）

1. **“最新补丁版本”的实际口径偏差。** python.org FTP 上 3.11.10–3.11.18 只有源码发布，目录内不存在 `*-amd64.exe`；最后一个带 Windows 安装程序的是 3.11.9。因此本机“可安装的最新 3.11 补丁版”为 **3.11.9**。若必须使用 3.11.10 以上，需要源码编译或第三方构建（如 python-build-standalone），属于新的决策，未执行。
2. **PATH 被安装器改动并已还原。** 安装后用户 PATH 被前置 `Python311\Scripts\` 与 `Python311\`，会使新终端里的 `python` 从 3.14 变为 3.11。已按安装前逐字记录的基线还原，还原后 `[Environment]::GetEnvironmentVariable('Path','User') -eq $before` 为 `True`；系统 PATH 长度保持 615，未变化。
3. **py 启动器新增 3.11 注册。** 安装器在 `py` 启动器中登记了 3.11；该注册未被回滚（不影响 `python` 解析，且是 `py -3.11` 可用性的来源）。原失效的 `-V:3.12` 条目未清理。

### 影响范围

- 依赖安装、`requirements.txt` 精确版本、后续所有验证命令均以 `.venv\Scripts\python.exe` 为准。
- 任何“用 `python` 直接跑”的脚本在未激活 venv 时会落到 3.14，属于操作风险，需在文档与脚本中写绝对路径。

---

## ADR-009：数据库文件路径与目录结构

### 决策

1. 数据库文件默认路径：`d:\PaperProof\data\paperproof.db`。
2. 路径由 `config.py` 集中管理，基于项目根目录（`Path(__file__).resolve().parent`）解析，不依赖进程 cwd。
3. 目录结构：`database/`（`db.py`、`schema.sql`、`migrations/`）、`data/`（`paperproof.db`、`demo/`、`cache/`）、`storage/`（`uploads`、`attachments`、`reports`、`audit`、`backups`）、`tests/`、`app.py`、`config.py`、`requirements.txt`、`.gitignore`。
4. 运行期目录由 `config.ensure_directories()` 自动创建，幂等。
5. `.gitignore` 必须忽略 `data/paperproof.db`、`-wal`、`-shm`、`data/cache/`、`storage/` 下的运行数据与备份，但保留 `data/demo/`。

### 原因

- 相对项目根的绝对路径可避免 Streamlit 以其他 cwd 启动时把库写到错误位置。
- `data/` 与 `storage/` 分离：结构化状态与文件资产各自独立，便于备份与清理。
- `data/demo/` 是受版本控制的演示夹具（PDR 5.5 固定演示案例），必须与运行时缓存区分。

### 影响范围

- 迁移备份、报告快照、附件存储、审计归档的落点都从此配置派生。
- `storage/backups/` 为 D9 新增目录；PDR 7.3 推荐结构未列该目录，属于结构增补，不改变任何业务规则。

### 验证状态

- 目录创建、路径解析（cwd 无关）、忽略/保留规则：已验证（`git check-ignore -v` 实测）。
- 建库与迁移：已执行。2300 库已创建；2300→2301 已在真实库与构造 fixture 上通过；2200→2300 已实现并通过构造 fixture；真实 2.2 数据库未验证（见 ADR-012）。

---

## ADR-010：事务与锁策略

### 决策

| 项 | 决策 |
|---|---|
| 事务模式 | `isolation_level=None`，事务边界全部显式书写 |
| 写事务 | 显式 `BEGIN IMMEDIATE` |
| 读事务 | 仅在需要一致性快照时显式 `BEGIN`，其余默认自动提交读取 |
| 等待 | `busy_timeout = 5000`，连接参数 `timeout` 与 PRAGMA 保持一致（5.0s） |
| 重试 | 写事务最多 3 次总尝试（含首次），指数退避有上限 |
| 外键 | 每连接 `PRAGMA foreign_keys=ON` 并校验返回值 |
| 日志模式 | 初始化时设置 WAL，并读回 `PRAGMA journal_mode` 校验 |
| 同步级别 | `synchronous=FULL`，作为**测试默认**，性能影响未测，状态为**待验证** |

### 错误分类与处理

| 错误 | 处理 |
|---|---|
| `SQLITE_BUSY` | 回滚后重试**整个事务** |
| `SQLITE_BUSY_SNAPSHOT` | 结束旧事务 → 重读最新数据 → 整体重做；识别优先级高于普通 BUSY |
| `SQLITE_LOCKED` | 先诊断连接/游标/未关闭资源占用，不盲目重试 |
| 唯一约束 / 外键 / CHECK 失败 | 一律不重试，直接失败并返回明确错误 |

### 禁止项

- 只重试事务中的最后一条 SQL。
- 在写事务内调用外部 API、AI 服务或执行文件解析。
- 超过重试上限后继续静默尝试；必须返回明确失败。

### 原因

- PDR 5.10 / 9.2 / 9.3 / 11.2 / 15.4 要求编号重排、人工确认、迁移在单一事务内完成且失败整体回滚。
- OPEN_ISSUES O10 记录：Streamlit 下长事务与并发可能触发 `database is locked`，阶段一必须验证事务策略。
- WAL + `BEGIN IMMEDIATE` 可避免写事务在提交阶段因锁升级失败。

### 影响范围

- `config.py` 已落 `BUSY_TIMEOUT_MS`、`SQLITE_CONNECT_TIMEOUT_S`、`WRITE_TX_MAX_ATTEMPTS`、`RETRY_BACKOFF_BASE_S`、`RETRY_BACKOFF_MAX_S`、`JOURNAL_MODE`、`SYNCHRONOUS`、`FOREIGN_KEYS`。
- 连接工厂与重试包装器已实现于 [db.py](file:///d:/PaperProof/database/db.py)；测试见 `tests/test_transactions.py` 与 `tests/test_environment_and_connection.py`。

### 验证状态

| 项 | 状态 |
|---|---|
| WAL 可设置并读回 | 已验证（3.11.9 / SQLite 3.45.1 环境） |
| `foreign_keys` 默认 OFF、显式开启生效 | 已验证 |
| `busy_timeout` 在真实锁竞争下等待后报 `database is locked` | 已验证（3.11.9 / 3.45.1，共享缓存构造） |
| 上述三项在 3.11.9 / SQLite 3.45.1 下复测 | 已验证（`test_environment_and_connection.py`） |
| `synchronous=FULL` 的性能与写放大 | 台架数据已采（`test_synchronous_full_vs_normal_benchmark`），生产结论仍待验证 |
| `SQLITE_BUSY_SNAPSHOT` 优先级识别 | 已测试通过（注入真实 517 错误） |
| 3 次尝试 + 指数退避 | 已测试通过（整事务重放） |
| 两连接并发写压测（O10） | 未执行（方案见 Addendum，参数待确认） |
