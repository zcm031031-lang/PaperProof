# PaperProof 0.1 封闭试用风险清单（2026-12-19）

- **状态：** 只读盘点。本轮**未**改代码、配置、上传实现、Schema、迁移；**未**启动服务；**未**打开真实库；**未**执行任何压测、演练、归档或 Git 写操作。
- **判定对象：** 当前工作区代码（HEAD `de58486` + 已暂存候选改动）与其在"0.1 封闭试用"场景下的暴露面。
- **证据口径（贯穿全文）：** 只区分四类——
  1. 【代码事实】本轮回读源码确认；
  2. 【本轮实测】命令/文件系统观察；
  3. 【推断】由代码事实推出、未运行验证；
  4. 【未验证】无证据，**不得**标记为"已通过"。
- **总原则：** 本文件**不是**放行结论；所有"阻断"列均为**建议判定**（【待决策】由用户裁决），且任何"未实现/未验证"项都不得写成"已处理"。
- **配套文档：** [2301 备份状态与未完成事项](file:///d:/PaperProof/docs/2301-backup-status-2026-12-19.md)（本文 §5 的 R-09、R-13 与其中 §3.2、§8 直接相关）。

---

## 1. E1 身份与隔离

### 1.1 结论先行

【代码事实】**当前版本没有任何身份认证，也没有共享口令闸门，也没有用户隔离。** 角色（学生/教师）只是页面上的一个单选按钮；只要服务端口可达，任何访客都可浏览全部项目、上传文档、以"教师"身份读写参考文献与同步状态。因此代码层面的口径必须是"**无认证、无隔离**"，不得在任何对外材料中使用"登录""认证""用户隔离""权限"等表述。

### 1.2 逐项核对

| # | 检查项 | 结论 | 证据 | 状态 |
|---|---|---|---|---|
| E1-1 | 共享口令闸门是否已实现 | **未实现** | 入口 [app.py](file:///d:/PaperProof/app.py#L1-L37) 全文 37 行：无口令输入、无 `st.session_state`、无校验分支；全仓库检索 `password / 口令 / login / authenticate / secrets` 在业务代码中**零命中**（命中的 `token` 均为 `renumber_guard` 与引用解析术语） | 【代码事实】 |
| E1-2 | 未配置口令时是否拒绝对外开放 | **不适用（当前无口令机制）**；等价结论：**默认开放** | 同上；`app.py` 无任何"未配置即拒绝"的分支 | 【代码事实】 |
| E1-3 | 是否存在硬编码默认口令 | **不存在**（因无口令机制） | 同上 | 【代码事实】 |
| E1-4 | 口令是否会进日志 | **不适用**；附带事实：项目**没有配置日志**，全局仅 [db.py](file:///d:/PaperProof/database/db.py#L29-L29) 一处 `logger = logging.getLogger(__name__)`，且只记录真实库路径告警（`:247-248`）；页面错误通过 `st.error(f"...{exc}")` 直接显示，可能把异常文本（含文件名/路径）呈现给访客 | 【代码事实】 |
| E1-5 | 教师入口是否仍暴露 | **暴露且无门槛** | 角色来自侧栏单选：[app.py](file:///d:/PaperProof/app.py#L19-L20)；`role` 仅作为 `actor_role` 写入审计字段（[views.py](file:///d:/PaperProof/ui/views.py#L91-L100)、[paper_service.py](file:///d:/PaperProof/services/paper_service.py#L51-L65)），**不参与任何授权判断** | 【代码事实】 |
| E1-6 | 项目查询是否存在跨项目访问风险 | **存在（无隔离）** | 项目选择器把**全部**项目列为可选项：[views.py](file:///d:/PaperProof/ui/views.py#L19-L26) → [project_service.py](file:///d:/PaperProof/services/project_service.py#L18-L23) → `SELECT ... FROM projects ORDER BY id`（[project_repo.py](file:///d:/PaperProof/repositories/project_repo.py#L74-L89)）；无 `owner/tenant` 概念，`projects` 无归属列 | 【代码事实】 |
| E1-7 | 服务层是否存在跨项目访问风险 | **存在（缺归属校验）** | 服务层以 `document_id` 为唯一定位：`_require_document` 只按 id 取文档（[reference_service.py](file:///d:/PaperProof/services/reference_service.py#L71-L75)），`append/delete/restore/reorder` 全部只带 `document_id`（`:355`、`:542`、`:604`、`:677`）；**没有** `project_id` 归属断言。经 UI 仍只能访问已选项目，但服务层本身不阻止任意 `document_id` | 【代码事实】 |
| E1-8 | 是否存在会话/租户隔离 | **不存在** | 单进程单库、全局常量 `config.DB_PATH`（[config.py](file:///d:/PaperProof/config.py#L26-L28)）；Streamlit 会话仅保存控件状态 | 【代码事实】 |
| E1-9 | 是否可描述为"身份认证/用户隔离" | **不可以** | 见 E1-1～E1-8 | 【代码事实】 |

### 1.3 影响的准确表述

- **可以说的：** "当前为单机演示形态，无身份认证与用户隔离；角色切换仅为界面演示开关。"
- **不可以说：** "已通过共享口令保护""口令即身份隔离""教师/学生权限已区分"。
- 【推断】若在无口令状态下把端口暴露给非受信网络，等同**匿名可读写全部试用数据**（含论文正文、参考文献、上传文件）；本条未做网络暴露测试 → 暴露范围属【未验证】。

---

## 2. E2 上传安全

### 2.1 结论先行

【代码事实】上传路径**只做两件事**：扩展名白名单与小后置大小检查；**没有** MIME/魔数校验、**没有** ZIP 结构校验、**没有**解压后大小/压缩比限制、**没有**对原始文件名做清洗（只保证不用它拼磁盘路径）。因此**不得宣称"上传入口已安全"**；准确表述是"扩展名与大小受限，其余防护缺失"。

### 2.2 逐项核对

| # | 检查项 | 结论 | 证据 | 状态 |
|---|---|---|---|---|
| E2-1 | 扩展名检查 | **已实现（弱）** | [paper_service.py](file:///d:/PaperProof/services/paper_service.py#L67-L72)：`Path(filename).suffix.lower() not in config.ALLOWED_UPLOAD_EXTENSIONS`；白名单仅 `.docx`（[config.py](file:///d:/PaperProof/config.py#L72-L73)）；前端另有 `type=["docx"]`（[views.py](file:///d:/PaperProof/ui/views.py#L91-L91)），但该过滤只作用于浏览器文件选择框 | 【代码事实】 |
| E2-2 | MIME / 魔数检查 | **未实现** | 代码中无 `PK\x03\x04` 签名判断、无 `python-magic`、无 `Content-Type` 校验；写入库的 `mime_type` 是**常量** `DOCX_MIME`（[paper_service.py](file:///d:/PaperProof/services/paper_service.py#L28-L28)、`:115-116`），即"声明值"而非"检测值" | 【代码事实】 |
| E2-3 | ZIP 结构检查 | **未显式实现** | 仅由 `python-docx` 隐式打开（`Document(io.BytesIO(data))`，[docx_parser.py](file:///d:/PaperProof/parsers/docx_parser.py#L53-L59)）；非 ZIP/非 DOCX 会抛异常并被转成 `parse_status='failed'`，但**文件仍已落盘**。未校验 `[Content_Types].xml`、未限制条目数、未检查条目名 | 【代码事实】 |
| E2-4 | 解压大小限制 | **未实现** | 无任何解压后字节上限；`CONTENT_LIMIT_BYTES`（2 MB，`docx_parser.py:24-25`）只截断**提取出的正文文本**，不约束解压过程本身 | 【代码事实】 |
| E2-5 | 压缩比限制 | **未实现** | 代码中无压缩比计算；`MAX_UPLOAD_BYTES = 20 MB`（`config.py:72`）只作用于**压缩后**的上传字节 | 【代码事实】 |
| E2-6 | 文件名处理 | **部分实现** | 磁盘名由服务端生成 `uuid4().hex + 扩展名`，**不拼接用户文件名**（[paper_service.py](file:///d:/PaperProof/services/paper_service.py#L87-L88)、`:244-L249`）→ 路径穿越不可达；但 `original_filename` 仅 `strip()` 后原样入库并展示（`:67`），**无长度/字符/控制字符清洗**，与 PDR `L461`"对文件名进行安全处理"的要求不完全一致 | 【代码事实】 |
| E2-7 | 临时文件处理 | **无临时文件** | 全程内存 `bytes` + `BytesIO`；解析、哈希、落盘均在写事务之外（`paper_service.py:80-88`）。Streamlit 自身上传缓存机制本轮未检查 → 【未验证】 | 【代码事实】+【未验证】 |
| E2-8 | 解析失败后的文件清理策略 | **默认保留；仅 DB 失败时清理** | 解析失败仍生成 `documents` 行（`parse_status='failed'`，`docx_parser.py:55-59` → `paper_service.py:252-264`），文件保留（属设计）；写事务抛错时 `stored_path.unlink(missing_ok=True)`（`paper_service.py:181-185`）；**进程在"落盘后、提交前"崩溃**则文件永久残留，且**无孤儿清理任务**（`scripts/` 只有 `init_db.py`、`run_tests.ps1`） | 【代码事实】+【本轮实测（§2.3）】 |
| E2-9 | 上传目录是否可能被 Web 直接访问 | **未发现直接映射；外部可达性未验证** | `storage/uploads/` 不在任何静态配置中；Streamlit `enableStaticServing` 默认 `False`（安装源码 `streamlit/config.py:1313-1320`，本轮读取），静态目录为应用目录下 `static/`（不存在）；项目内无 `.streamlit/config.toml`、无反向代理配置。**"不可达"未经验证** | 【代码事实】+【未验证】 |
| E2-10 | 上传大小限制的时序（补充） | **后置校验，前置通道更宽** | Streamlit 默认 `server.maxUploadSize = 200 MB`（安装源码 `config.py:1255-1263`），项目未覆盖；`uploaded.getvalue()` 会把文件整体读入内存后才执行 20 MB 判断（`views.py:95-99` → `paper_service.py:75-78`）。即 **200 MB 级上传会先被完整读入内存再被拒绝** | 【代码事实】 |
| E2-11 | XML 实体/XXE（补充） | **依赖第三方库默认行为，未专项验证** | `python-docx 1.2.0` 的 oxml 解析器为 `etree.XMLParser(remove_blank_text=True, resolve_entities=False)`（安装源码 `docx/oxml/parser.py:19`）→ 外部实体不展开；**本项目未做任何自研校验，也未写测试**，故整体【未验证】 | 【未验证】 |

### 2.3 孤儿文件作为"清理缺口"的物理证据

【本轮实测】`storage/uploads/1/` 下存在 2 个无主 DOCX（36,704 字节，2026-12-13），路由与哈希见配套文档 §5.4。它们是"落盘后未形成有效记录"这一路径**曾经发生**的证据；由于无法查询数据库（不打开真实库），"无对应 `documents` 行"仍属【历史执行记录】+【未验证】。

### 2.4 准确口径

- **可以说的：** "上传入口校验扩展名（`.docx`）与压缩后大小（20 MB），磁盘文件名由服务端生成，不使用用户文件名拼路径。"
- **不可以说：** "上传入口已安全""已防恶意文件""已限制解压炸弹""上传目录不可公开访问"。

---

## 3. E3 启动与身份保护

### 3.1 结论先行

【代码事实】`app.py` 的启动路径**没有**只读预检：它先执行 `config.ensure_directories()`（副作用），再只判断"数据库文件是否存在"，**不检查**实际路径身份、`user_version`、Schema 指纹，也**不会**因版本不匹配拒绝启动。配合配套文档 §8 的真实库 2301/代码 2302 落差，当前形态下应用会**启动成功但在页面读取时失败**。ADR-017（持久化身份基准）仍是**草案、未实施**。

### 3.2 逐项核对

| # | 检查项 | 结论 | 证据 | 状态 |
|---|---|---|---|---|
| E3-1 | `DB_PATH` 是否支持环境变量 | **不支持** | [config.py](file:///d:/PaperProof/config.py#L26-L28)：`DB_PATH: Path = REAL_DB_PATH` 为纯常量；`grep` 全部业务代码，无 `os.environ` 读取 `DB_PATH`（`db.py` 只读测试标记类变量，`:62-L64`） | 【代码事实】 |
| E3-2 | 默认路径是否保持原行为 | **保持** | 默认仍为 `data/paperproof.db`（`config.py:26`）；`db.connect()` 未传路径时用 `config.DB_PATH`（[db.py](file:///d:/PaperProof/database/db.py#L300-L304)） | 【代码事实】 |
| E3-3 | 启动前是否执行只读预检 | **未执行** | [app.py](file:///d:/PaperProof/app.py#L15-L17) 仅 `if not config.DB_PATH.exists(): st.warning(...); st.stop()`；无只读连接、无 `PRAGMA user_version` 读取、无结构比对 | 【代码事实】 |
| E3-4 | 预检是否早于 `ensure_directories()` 等副作用 | **否（顺序相反）** | [app.py](file:///d:/PaperProof/app.py#L8-L8)：模块导入即 `config.ensure_directories()`，早于任何数据库判断；只有 CLI 路径正确（[init_db.py](file:///d:/PaperProof/scripts/init_db.py#L374-L381)：先 `assert_path_allowed`，后 `ensure_directories`） | 【代码事实】 |
| E3-5 | 是否检查实际路径 | **仅粗粒度** | 只有 `db.assert_path_allowed`/`identify_database`（进程三态 + 规范化路径 + `st_dev/st_ino`）；`app.py` 层面完全未调用 | 【代码事实】 |
| E3-6 | 是否检查 `user_version` | **应用启动不检查** | 仅 `init_db.py` 的 `initialize/_existing_version` 读取（`init_db.py:101-L107`、`:268-L283`），且需人工执行；应用侧无 | 【代码事实】 |
| E3-7 | 是否检查 Schema 指纹 | **未实现（代码中不存在任何指纹函数）** | 全仓库无 `schema_fingerprint`/`sqlite_master` 哈希；`sqlite_master` 仅用于"表/触发器是否存在"校验（`init_db.py:226-L247`） | 【代码事实】 |
| E3-8 | 不匹配是否拒绝启动 | **否** | `app.py` 无版本比较；若库为 2301 而代码为 2302（`db.py:47`），应用照常渲染，直到 `document_repo` 查询缺列才抛错（`document_repo.py:7-17` 含 2302 才有的两列） | 【代码事实】+【推断，强】 |
| E3-9 | 是否存在自动建库 | **CLI 会自动建**；应用不会 | [init_db.py](file:///d:/PaperProof/scripts/init_db.py#L338-L356)：目标不存在即新建、写 `user_version=2302`，**无需** `--first-init` 之类显式确认；应用侧只提示"请先运行 init_db"（`app.py:16`） | 【代码事实】 |
| E3-10 | 是否存在自动迁移 | **CLI 会；应用不会** | `init_db.py:303-L335`：先 `VACUUM INTO` 备份再整链迁移；需人工执行。应用启动不迁移 | 【代码事实】 |
| E3-11 | 是否存在自动修复 / 静默切换 | **未见修复或切换**；但有"静默接受任意库"窗口 | 无修复逻辑；`db.connect` 对非测试进程只要路径"不是真实库"即放行（`db.py:233-L246`），同一路径被替换成另一个合法库**不会被检出**（ADR-017 R-02/R-03） | 【代码事实】 |
| E3-12 | 是否遵守 ADR-017 | **未实施，遵循程度 = 仅保留 v4 的路径/进程守卫** | [ADR-017 持久化身份基准](file:///d:/PaperProof/docs/decisions/ADR-017-persistent-identity-baseline.DRAFT.md#L1-L9) 状态为"草案，整体待批准；本轮只做设计评审，未实施"；sidecar（`data/paperproof.db.identity.json`）、ledger（`storage/audit/db_identity_ledger.jsonl`）、库内 `db_identity` 表**均不存在**（§4.1–4.3 为设计；本轮字节扫描 `db_identity` 计数为 0，且 `storage/audit/` 为空目录） | 【代码事实】+【本轮实测】 |

### 3.3 准确口径

- **可以说的：** "已有数据库层的进程/路径守卫（测试进程拒绝真实库），以及 CLI 侧的版本检查与迁移前备份。"
- **不可以说：** "具备启动前预检""版本不匹配会拒绝启动""符合 ADR-017""已防误删重建"。

---

## 4. E4 反馈机制

### 4.1 结论先行

【本轮实测 + 代码事实】**反馈机制完全不存在**：`storage/feedback/` 目录不存在、`feedback.jsonl` 不存在、全仓库检索 `feedback / 反馈` **零命中**（含测试与文档）。因此 E4 列出的 12 项要求全部为"未实现"，而不是"部分满足"。

### 4.2 逐项核对

| # | 要求 | 现状 | 状态 |
|---|---|---|---|
| E4-1 | `storage/feedback/feedback.jsonl` 是否存在 | **不存在**（`storage/` 下仅 `attachments/audit/backups/reports/uploads`） | 【本轮实测】 |
| E4-2 | 唯一 `feedback_id` | 未实现（无写入方） | 【代码事实】 |
| E4-3 | 提交时间 / 类别 / 模块 / 内容 | 未实现 | 【代码事实】 |
| E4-4 | 不收集不必要身份信息 | 未实现；风险方向：当前**没有任何身份**，若未来随手记录 IP/UA/session 即构成越界收集 | 【代码事实】 |
| E4-5 | 不要求上传正文 | 未实现；注意上传页本身会保存全文（`documents.content_text`），反馈通道若与上传复用需明确区分 | 【代码事实】 |
| E4-6 | 不在 Web 静态目录 | 未实现；**落点建议**：`storage/feedback/` 位于 `storage/` 下，默认无静态映射（同 E2-9 的限制），但 `.gitignore` 目前**未**忽略该路径 → 一旦实现需同步补忽略规则 | 【代码事实】 |
| E4-7 | 仅维护者读取 | 未实现（无读取方、无权限模型） | 【代码事实】 |
| E4-8 | 写入失败提示 | 未实现 | 【代码事实】 |
| E4-9 | 并发追加 | 未实现；(设计提示) JSONL 追加需 `O_APPEND` 单行原子写，否则并发可能交错 | 【代码事实】 |
| E4-10 | 损坏行检测 | 未实现 | 【代码事实】 |
| E4-11 | `new / read / resolved` 状态事件 | 未实现；状态事件应写**事件行**而非改历史行（append-only） | 【代码事实】 |
| E4-12 | 备份恢复要求 | 未实现；需明确"反馈文件不在 SQLite 备份范围内"，须单独复制 | 【代码事实】 |
| E4-13 | 不得新增数据库表或迁移 | **当前无表、无迁移**（符合"不得新增"的现状）；未来若用库表实现即违约 | 【代码事实】 |

### 4.3 准确口径

- **可以说的：** "0.1 试用目前没有反馈收集通道，需另行实现（建议 JSONL 文件，不新增表、不新增迁移）。"
- **不可以说：** "已有反馈收集与状态流转"。

---

## 5. E5 风险清单

> "是否阻断 0.1 封闭试用"列为**建议判定**；最终取舍【待决策】。判定标准：该项会使"受信小范围试用"出现**数据不可解释的丢失/篡改、不可恢复、或试用对象可越权访问他人数据**。

| 编号 | 风险描述 | 影响范围 | 发生条件 | 当前控制措施 | 尚缺控制 | 是否阻断（建议） | 验证方法 | 当前验证状态 |
|---|---|---|---|---|---|---|---|---|
| R-01 | 无任何访问控制（共享口令未实现） | 全部项目数据、上传文件、读写操作 | 服务端口对非受信网络可达 | 无（仅靠"本机演示"约定） | 共享口令闸门 + "未配置即拒绝对外" + 口令不进日志 | **是** | 启动服务后从另一台机器访问，确认无需口令即可读写 | 【未验证】（本轮未启动服务） |
| R-02 | 真实库 `user_version=2301` 落后代码 `2302`，且应用无启动预检 | 上传页/同步页读取即报错；试用无法进行 | 直接用当前 `data/paperproof.db` 启动 0.1 | 无（`app.py` 只判文件存在） | 启动前只读预检（`user_version` + Schema）+ 不匹配拒绝启动 | **是** | 只读读取文件头 `user_version`（已做）+ 对副本执行 `--check-only` 与页面读取 | 【推断，强】（字节级证据 + 代码路径；未在库上实跑） |
| R-03 | 恢复能力未演练 | 一旦数据损坏，无法确认可恢复 | 任何误删/损坏/迁移失败 | 4 份 `.bak` + 单事务迁移 + 回滚 | 恢复演练（至少 3 个场景）+ 恢复流程文档 | **是** | 在临时副本上执行恢复并比对 14 表与业务读取 | 【未执行】 |
| R-04 | 上传无 MIME/魔数/ZIP 结构校验 | 非 DOCX 文件可进入存储与解析流程 | 恶意/误传文件 | 扩展名白名单 + 解析失败显式标记 | 文件签名校验 + ZIP 结构校验（条目数/路径/必需部件） | **是** | 构造扩展名为 `.docx` 的非 ZIP 文件上传，观察是否被拒 | 【未验证】（代码显示会被接收并以 `failed` 落盘） |
| R-05 | 无解压大小/压缩比限制（ZIP 炸弹） | 单进程内存/CPU（试用机可能整体不可用） | 上传高压缩比 DOCX | 20 MB 压缩后上限 | 解压上限 + 压缩比上限 + 解析超时/内存上限 | **是** | 构造高压缩比 DOCX 在隔离环境上传并观察资源 | 【未验证】 |
| R-06 | 前置通道比应用限制宽（200 MB 默认上限） | 内存被大文件占满，页面卡死 | 上传 20–200 MB 文件 | 应用侧 20 MB 后置检查 | 服务端 `maxUploadSize` 与业务上限对齐 + 流式读取 | **是**（建议与 R-05 合并处置） | 设 `server.maxUploadSize=20` 后重测；观察内存峰值 | 【未验证】 |
| R-07 | 孤儿上传文件无回收机制 | 磁盘增长；隐私文件长期滞留 | 落盘后事务失败/进程崩溃 | DB 失败时 `unlink` 新文件 | 孤儿扫描与清理策略（含"目标存在即停"规则） | 否 | 对比 `uploads/` 与 `documents.stored_key` | 【已观察 2 个孤儿；本轮回填性核验未执行】 |
| R-08 | 无用户/项目隔离；服务层无 `project_id` 归属校验 | 任何访客可读写任一项目 | 多人同时试用 | 无 | 至少"项目-口令/邀请码"级隔离，或明确"单用户独占"并在部署上锁 | **是** | 以两个浏览器会话对同一项目交叉读写 | 【未验证】（代码显示无隔离） |
| R-09 | `storage/backups/` 与 `storage/uploads/` 外部可达性未验证 | 历史库、论文原文、备份泄露 | 部署到共享网络且无网络层限制 | 无静态映射（代码层）+ `.gitignore` 排除 | 网络层访问控制 + 部署清单中的暴露面核查 | 【待决策】 | 从另一网络位置探测 8501 端口与 `/static/*`、`/media/*`、`/app/static/*` | 【未验证】 |
| R-10 | ADR-017 身份基准未实施：误删重建/整库替换不可检出 | 静默使用错误库；历史数据丢失无提示 | 误删后重建、覆盖安装、恢复错文件 | 路径 + `st_dev/st_ino` 判定；非测试进程仅告警 | sidecar + ledger + 库内令牌（ADR-017 R1，需迁移 2303） | 否（但对数据安全高） | 按 ADR-017 §7 V-01～V-10 执行 | 【未实施】（草案） |
| R-11 | 备份为 rollback 格式，与 `db.connect` 的 WAL 强校验冲突 | 恢复后无法用项目代码只读验证 | 直接对 `.bak` 调用 `db.connect(read_only=True)` | 无 | 恢复流程明确"先 WAL 化或用原始 sqlite3" | 否（阻断"恢复验证"，不阻断试用） | 对副本执行 `db.connect(read_only=True)` 观察异常 | 【推断】（依据文件头 + `db.py:330-334`） |
| R-12 | 无结构化日志与审计（仅 1 处告警） | 试用期问题无法回溯 | 出现数据异常/用户投诉 | SQLite 内 `reference_number_changes` 等业务审计 | 操作级结构化日志（不含正文/口令） | 否 | 检索日志文件与 `storage/audit/` | 【本轮实测】：`storage/audit/` 为空 |
| R-13 | 反馈通道缺失 | 试用结论无结构化来源 | 试用开始 | 无 | JSONL 反馈（唯一 id、时间、类别、模块、内容、状态事件）+ 写入失败提示 + 备份说明 | 否（但 0.1 的"试用"目标不完整） | 按 E4 清单逐项验收 | 【未实现】 |
| R-14 | `DB_PATH` 不可配置，部署耦合代码 | 换库/换机需改代码，易误指真实库 | 部署到试用机 | 常量 + 路径守卫 | 环境变量或配置文件 + 启动参数 | 否 | 设置环境变量后确认不生效（当前） | 【代码事实】（不支持） |
| R-15 | 原始文件名未清洗即入库展示 | 展示层注入/异常字符；不构成路径穿越 | 恶意文件名 | 磁盘名用 UUID；Streamlit 文本渲染转义 | 长度/字符白名单 + 控制字符剥离 | 否 | 上传超长/含控制字符文件名并观察 | 【未验证】 |

### 5.1 阻断项汇总（建议）

- **必须处置后才建议开放 0.1 封闭试用：** R-01（访问控制）、R-02（版本不匹配 + 无预检）、R-03（恢复演练）、R-04/R-05/R-06（上传防护桶）、R-08（项目隔离）。
- **可带风险开放但需书面记录：** R-07、R-09、R-10、R-11、R-12、R-13、R-14、R-15。
- 【待决策】若用户选择"仅本机、单人、受信数据"的极小范围试用，R-01/R-08 可降级为"已知限制"，但**不得**在对外材料中描述为"已隔离"。

---

## 6. 本轮实际检查记录

| # | 对象 | 方法 | 时间（+08:00） | 原始输出（摘要） | 退出码 | 结果 |
|---|---|---|---|---|---|---|
| E-1 | `app.py`、`config.py` | 全文读取 | 18:45 | `app.py` 37 行：L8 `ensure_directories()`、L15 仅判存在、L19-20 角色单选；`config.py`：`DB_PATH` 常量、`MAX_UPLOAD_BYTES=20MB`、`ALLOWED_UPLOAD_EXTENSIONS=(.docx,)` | 0 | §1、§3 的代码事实 |
| E-2 | `ui/views.py`、`ui/view_models.py` | 全文读取 | 18:45 | 项目选择器列全部项目；无口令/无授权分支；上传后直接调用 `paper_service.ingest_docx` | 0 | §1、§2 |
| E-3 | `services/paper_service.py`、`project_service.py`、`reference_service.py` | 全文/片段读取 | 18:46 | 扩展名+大小校验、`_store_upload` UUID 命名、失败回滚 unlink；服务层只接收 `document_id` | 0 | §2、§1 |
| E-4 | `parsers/docx_parser.py`、`repositories/document_repo.py` | 全文读取 | 18:47 | 无 MIME/ZIP 校验；`_DOCUMENT_COLUMNS` 含 2302 新增两列 | 0 | §2、§3 |
| E-5 | `database/db.py`、`scripts/init_db.py` | 全文读取 | 18:46 | `connect` 顺序 `assert_path_allowed → mkdir → connect`；`read_only` 时校验 `journal_mode == wal`；`initialize` 对不存在路径直接建库 | 0 | §3、R-11 |
| E-6 | `tests/conftest.py`、`tests/test_real_db_guard.py`、`tests/test_backup_and_synchronous.py` | 全文读取 | 18:48 | 测试夹具把默认路径改临时目录；7 项真实库拒绝测试；备份测试覆盖 `backup_api`/`vacuum_into` 的"恢复后读取"（**测试库**，非真实备份） | 0 | §3、R-03 |
| E-7 | `storage/` 全量列举 | `Get-ChildItem -Recurse -Force` | 18:44 | 仅 5 个子目录 + 4 `.bak` + 2 DOCX；**无 `feedback/`**；`audit/` 空 | 0 | §4、R-12 |
| E-8 | 全仓库检索 `feedback|反馈` | Grep（排除 `.diff`） | 18:45 | **0 个匹配文件** | 0 | §4 |
| E-9 | 全仓库检索 `password|口令|login|authenticate|secrets|session_state` | Grep（`*.py`） | 18:45 | 命中项均为 `renumber_guard.token`、引用解析 `raw_token` → 无认证代码 | 0 | §1 |
| E-10 | Streamlit 默认值 | 读取安装源码 `streamlit/config.py` | 18:53 | `server.address` 默认未设；`server.maxUploadSize=200`；`server.enableStaticServing=False` | 0 | §2、§3 |
| E-11 | `python-docx` 解析器配置 | 读取安装源码 `docx/oxml/parser.py:19` | 18:55 | `resolve_entities=False` | 0 | §2（E2-11） |
| E-12 | 真实库与备份文件头 / 字节扫描 | 只读 100 字节 + ASCII 扫描 | 18:49 / 18:50 | 两库 `user_version=2301`；`citation_sync_detail_json=0`、`citation_sync_checked_at=0`；`db_identity=0` | 0 | R-02、R-10 |
| E-13 | 配置/部署文件检索 | 递归检索 `Dockerfile*`、`*.conf`、`nginx*`、`*.service`、`*.toml`、`*.yml`、`Procfile` | 18:53 | 项目内**0 命中**（排除 `.venv`/`.git`） | 0 | §2（E2-9）、R-09 |
| E-14 | 依赖清单 | 读取 `requirements.txt` | 18:44 | `streamlit==1.68.0`、`python-docx==1.2.0`、`pydantic==2.14.4`、`pytest==9.2.0` | 0 | 环境口径 |

**未执行（明示）：** 启动 Streamlit 服务、真实上传、网络可达性探测、真实库 SQL 查询（含 `PRAGMA table_info`）、任何迁移/初始化/备份/恢复、任何 Git 写操作。

---

## 7. 待决策清单

1. 0.1 试用范围：仅本机单人，还是受信网络多人？（决定 R-01/R-08 是否硬阻断，以及"共享口令"是必要控制还是可选控制。）
2. 共享口令的实现形态：环境变量/`.streamlit/secrets.toml`（已在 `.gitignore`）/启动参数；**未配置时必须拒绝启动**还是仅在非 localhost 绑定时拒绝？
3. 真实库处置：先迁移到 2302（需备份 + 演练）还是新建一个试用库？（禁止直接在生产库上试。）
4. 上传防护的最小集：是否本轮只做"签名 + 解压上限 + 压缩比 + `maxUploadSize` 对齐"四项？
5. 反馈机制落点与验收：JSONL 文件方案是否批准；是否需要同步补 `.gitignore` 与备份说明。
6. 是否把 R-03（恢复演练）作为开放前置，还是以"已知风险 + 备份在手"接受。
7. 是否引入 ADR-017 的身份基准（涉及迁移 2303 与"未登记即拒绝"），或 0.1 阶段明确不做。

---

## 8. Git 前后对照（只读观察）

| 项 | 开始 | 结束 | 变化 |
|---|---|---|---|
| HEAD | `de584861e51f7edd0ccba2cca9d66fb8fb2343c3` | 同 | 无 |
| index tree | `fc5342ed8723fd965815e313ec8eab42936e3464` | 同 | 无 |
| staged | 44 | 44 | 无 |
| unstaged | 20 | 20 | 无 |
| untracked | 21 | 23 | +2（本文件与配套备份报告） |

命令：`git rev-parse HEAD`、`git write-tree`、`git --no-optional-locks status --porcelain=v1`、`git --no-optional-locks diff --cached --name-only`、`git --no-optional-locks diff --name-only`、`git --no-optional-locks ls-files --others --exclude-standard`。未执行 `add/commit/reset/restore/stash`。
