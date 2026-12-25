# PaperProof 2.3 PDR 受控增量修订 · Addendum 01

- **修订编号：** Addendum-01
- **关联决策：** D8（Python 运行时基线）、D9（数据库路径与目录）、D10（事务与锁策略）、G1（项目级状态聚合）、G6（重排 guard）
- **关联 ADR：** `docs/decisions/ADR-008-010-runtime-database.md`、`docs/decisions/ADR-011-project-status-and-renumber-guard.md`、`docs/decisions/ADR-012-migration-2.2-to-2.3.md`
- **日期：** 2026-12-13
- **性质：** 受控增量修订。**原始 `PaperProof_2.3_PDR.md` 全文未被修改、未被覆盖**；本附录只在运行环境、持久化基础设施与 G1/G6 两个已确认缺口上增补可执行条款。
- **不变更范围：** 产品定位、MVP 边界、状态机语义、核验机制、报告快照机制、责任边界与免责声明不变。R10/R11 仅落实 PDR 8.3/13.6 与 9.3 的既定语义，不新增业务规则；R12 只改变版本编码与迁移执行方式。

## 1. 修订条目

| 编号 | 影响 PDR 位置 | 原始要点 | 增量要求 | 原因 | 影响范围 | 验证状态 |
|---|---|---|---|---|---|---|
| R1 | 7.2 技术选型（L647）、17.1（L1659）、20.3（L1822） | 目标 Python 3.11 | 以 **Python 3.11.9** 为本机基线，项目环境为 `<PROJECT_ROOT>/.venv`，依赖只装 venv | 3.14 与 Streamlit/python-docx 兼容性未验证；3.14 移除 `sqlite3.version` | 依赖锁定、所有验证命令、启动说明 | 已验证 |
| R2 | 17.1（L1659）、20.3（L1822–L1824） | 依赖必须实际安装后再精确锁定 | `requirements.txt` 只写实际安装并导入验证过的精确版本 | 避免写入未安装版本号 | 依赖清单 | 见 A3 结果 |
| R3 | 8.1 通用规则（L750–L756） | 未规定数据库文件具体路径 | 默认 `data/paperproof.db`，由 `config.py` 基于项目根解析，不依赖 cwd | 避免 cwd 变化导致库文件落到别处 | 建库、备份、报告快照、审计归档 | 已验证（目录与路径解析） |
| R4 | 7.3 推荐代码目录（L657–L727） | 无 `storage/backups/`、`docs/`，无 `data/paperproof.db` 落点 | 增补 `storage/backups/`、`docs/decisions/`、`docs/revisions/`、`database/migrations/`、`data/paperproof.db` | 备份与决策留痕需要固定落点 | 目录结构 | 已验证（目录已建） |
| R5 | 17.1 `.gitignore` 要求（L1660） | 至少忽略 `.env`、`*.db`、`__pycache__/`、虚拟环境、测试缓存、`storage/`、`data/cache/` | 明确忽略 `data/paperproof.db` 及 `-wal`/`-shm`、`data/cache/`、`storage/` 各运行子目录，保留 `data/demo/` | 演示夹具要进版本库，运行数据不能进 | 版本库内容 | 已验证（`git check-ignore -v`） |
| R6 | 8.1（L755） | “**建议**启用 WAL” | 初始化时**必须**设置 WAL，并读回 `PRAGMA journal_mode` 校验 | 并发读写下 WAL 是 O10 的前置条件 | 连接初始化、迁移脚本 | 已验证（3.45.1，`test_environment_and_connection.py` 读回校验） |
| R7 | 8.1（L754） | 每次连接执行 `PRAGMA foreign_keys = ON` | 增补“必须校验返回值”；默认值为 OFF 属预期 | 开启失败会静默丢失外键保护 | 连接工厂、全部写路径 | 已验证（3.45.1：裸连接 0 → `db.connect` 置 1 并校验） |
| R8 | 8.1（新增） | 无锁等待与重试条款 | `busy_timeout=5000`，连接 `timeout` 与 PRAGMA 一致；写事务 3 次总尝试、指数退避有上限；`SQLITE_BUSY` 整事务重试、`SQLITE_BUSY_SNAPSHOT` 优先识别并重读重做；`SQLITE_LOCKED` 先诊断、约束类错误不重试 | O10：Streamlit 并发写入可能 `database is locked` | 事务边界、连接工厂 | 已实现 / 已测试通过（`database/db.py`、`tests/test_transactions.py`）；O10 已执行（见 §6.H），压测中未触发重试 |
| R9 | 8.1（新增） | 无同步级别条款 | 测试默认 `synchronous=FULL` | 演示数据量小，优先落盘可靠性 | 写入性能、WAL 写放大 | 台架数据已采（`test_synchronous_full_vs_normal_benchmark`）；**生产结论待验证** |
| R10 | 8.3（L779–L793）、13.6（L1508–L1520） | `projects.status` 标注“CHECK 见 13.6”，但 13.6 是汇总项而非枚举 | 删除 `projects.status`；项目级状态由 `findings` + `report_snapshots` 聚合五事实，只读不落库；混合状态并列计数 | 单列无法表达并存状态，且原列无 CHECK、语义不成立 | schema、索引、查询、测试、迁移、文档 | 已实现 / 已测试通过（见 ADR-011） |
| R11 | 9.3（L1176–L1201）、5.10（L531–L575） | 重排“先置 `seq_no=NULL` 再回填”会被有效行必填触发器阻断 | 新增 `renumber_guard`；触发器仅在目标 document 持有 guard 时允许临时 NULL；应用层同事务生成/校验 op+token，提交前断言并删除 guard | 既保留“有效行必须有编号”的不变量，又允许单事务内原子重排 | schema、触发器、服务层、测试、迁移 | 已实现 / 已测试通过（见 ADR-011） |
| R12 | 15.1–15.5（L1552–L1601） | 迁移由单个 `schema_version=2.3` 表述 | 版本编码 2300 → 2301；备份 `VACUUM INTO storage/backups/`；迁移链按文件名 `from_to` 校验；整链单事务，检查通过后才写版本位 | 避免半迁移、提前写版本、误用不匹配迁移 | `db.py`、`init_db.py`、`database/migrations/`、测试 | 2300→2301 已测试通过并在真实库执行；2200→2300 见 R13 |
| R13 | 15.2–15.5、2.2 PDR 8.1–8.4 | 2.2 PDR 无列级 DDL；无 `next_seq_no`/`manual_decision*`/`document_id`/`deleted_at`/`role`/`is_current` 字段 | 依据 2.2 PDR 构造 fixture；`2200→2300` 按“无旧字段、无历史可迁移”处理；主文档歧义/缺失时停止并给人工清单 | 不臆造 2.2 字段，不用迁移方便反向污染 fixture | `database/migrations/0000_2200_to_2300.sql`、`tests/fixtures/schema_2200.sql`、`tests/test_migration_2200.py` | 已实现；构造 fixture 测试通过；**真实 2.2 库未验证** |

## 2. 与原始 PDR 的冲突检查（只报告，不擅自改决策）

| # | PDR 条款 | 与 D8–D10 的关系 | 结论 |
|---|---|---|---|
| C1 | 7.2 “主要业务语言 Python 3.11” | 一致 | 无冲突 |
| C2 | 7.2 “SQLite（≥3.35 优先，低版本需表重建策略）” | 实际 3.45.1，满足优先条件 | 无冲突 |
| C3 | 8.1 “建议启用 WAL” | D10 将“建议”变为“必须设置并校验” | **措辞强化**，不改变业务规则；影响：初始化流程需新增校验步骤 |
| C4 | 8.1 未出现 `busy_timeout` / `synchronous` / 重试 | 属新增运行参数 | 增补，无冲突 |
| C5 | 7.3 推荐目录无 `storage/backups/`、`docs/` | 属结构增补，未删除任何既有目录 | 无冲突 |
| C6 | 15.1 备份 `VACUUM INTO 'paperproof.2.2.bak'` 未规定落点 | `storage/backups/` 可作为落点，但**本附录不定**该落点 | 待阶段一 B 确认 |
| C7 | 17.1 `.gitignore` 要求忽略 `*.db` | 若 `data/demo/` 未来放 `.db` 夹具会被一并忽略（当前演示数据设计为 JSON） | 边界提示，无当前影响 |
| C8 | 20.3 “统一以 Python 3.11 为目标运行环境” | 实际为 3.11.9，而非 3.11 系列最新补丁（3.11.10–3.11.18 无 Windows 安装包） | **字面偏差，需用户确认**，未擅自改决策 |
| C9 | 全部业务条款（5.x、9–14 章） | 本附录未触及 | 无任何修订 |

## 3. 验证状态总表

| 项 | 状态 | 证据位置 |
|---|---|---|
| Python 3.11.9 安装与 venv | 已验证 | 阶段一 A 验收报告 ② |
| `.venv` 内 `sys.executable` / SQLite 版本 | 已验证 | 同上 |
| streamlit / python-docx / pydantic 安装与导入 | 见 A3 结果 | 同上 |
| 最小 Streamlit 应用可启动并健康检查 | 见 A3 结果 | 同上 |
| 目录创建与 cwd 无关路径解析 | 已验证 | 报告 ③ |
| `.gitignore` 忽略/保留 | 已验证 | 报告 ③（含 `git check-ignore -v` 输出） |
| WAL 设置与读回校验 | 已验证（3.45.1） | 报告 ③ / `test_environment_and_connection.py` |
| `foreign_keys` 显式开启与校验 | 已验证（裸连接 0 → `db.connect` 1） | 报告 ③ |
| `busy_timeout` 行为 | 已验证（3.45.1 真实锁竞争） | 报告 ③ / `test_environment_and_connection.py` |
| 重试/退避/`SQLITE_BUSY_SNAPSHOT` 分类 | 已实现 / 已测试通过；O10 已执行，压测中重试计数为 0（未被触发） | `tests/test_transactions.py`、§6.H |
| `synchronous=FULL` 性能影响 | 已采集 FULL 与 NORMAL 对照数据；仅数据，不设通过线 | §6.H |
| 多连接并发写压测（O10） | **已执行**（1,000 / 50,000 两档；2/4/8/16 线程；多进程；同文档重排；20 轮强杀）；并发追加未执行（依赖阶段二接口） | §6.H |
| G1 删除 `projects.status` | 已实现 / 已测试通过 | ADR-011、`tests/test_project_status.py` |
| G1 五事实聚合与并存 | 已实现 / 已测试通过 | `repositories/project_repo.py`、`services/project_service.py` |
| G1 索引取舍 | 已实测并决定保留 `(is_demo)` | ADR-011 §1.3 |
| G6 `renumber_guard` 与触发器 | 已实现 / 已测试通过 | ADR-011、`tests/test_renumber.py` |
| G6 重排服务（19 步） | 已实现 / 已测试通过 | `services/reference_service.py` |
| 触发器验证 token | 不可行，边界已明确 | ADR-011 §2.2 |
| `reference_list_sync` 完整重算 | 未实现（待 DOCX 章节匹配） | ADR-011 §2.6 |
| 末尾追加快路径（PDR 9.2） | 未实现 | ADR-011 §2.6 |
| 迁移 2300→2301 | 已测试通过，已在真实库执行 | 报告 ⑤ / `tests/test_migrations.py` |
| 迁移 2200→2300 | 已实现；构造 fixture 测试通过；**真实 2.2 库未验证** | `tests/test_migration_2200.py`、ADR-012 |
| 全链路 2200→2301 | 构造 fixture 测试通过 | `tests/test_migration_2200.py` |
| 真实 2.2 数据形态（枚举/列名/顺序/脏数据） | **未验证（未关闭风险）** | ADR-012 §2 |
| 备份恢复（backup API → 独立库） | 已测试通过 | `tests/test_backup_and_synchronous.py` |
| WAL 只复制 `.db` 的丢数反例 | 已测试通过 | 同上 |
| 迁移失败整体回滚 | 已测试通过 | `tests/test_migrations.py` |

## 4. 生效与回滚

- 本附录自阶段一 A 验收通过后生效，作为阶段一 B 的实现约束。
- 回滚方式：删除本附录与对应 ADR 即可回到原始 PDR 口径；已安装的 3.11.9 与 `.venv` 不在版本库内，删除 `.venv` 不影响仓库内容。

## 5. 需用户确认的未决项

1. **C8**：接受 3.11.9 作为“最新可安装的 3.11 补丁版”，还是要求 3.11.10 以上（需源码编译或第三方构建）。
2. **R9**：`synchronous=FULL` 是否长期保持为默认（待性能实测后决定）。
3. **C6**：迁移备份文件落点是否固定为 `storage/backups/`。
4. 安装器在 `py` 启动器中登记了 3.11；原失效的 `-V:3.12` 条目未清理，是否需要清理。
5. **2.2 历史链路**：已按 2.2 PDR 构造 fixture 并实现 2200→2300，但**仍缺真实 2.2 数据库**；是否提供真实样本以关闭“完整历史链路未获真实库验证”的风险。
6. **G1 语义确认**：`report_generated` 以“存在 `report_status='final'` 快照”为准；`teacher_review_completed` 以“至少一条 finding 且全部 `closed_*`”为准。
7. **R11 已知限制**：`reference_list_sync` 在接入 DOCX 章节匹配前不会被置为 `synced`，是否接受该保守状态。
8. **O10**：已按批准参数执行完毕（§6.H）；并发追加因冻结基线无 append 接口未执行；性能数据仅采集，不设通过线。

## 6. O10 并发与锁压测方案与执行结果

> 本节先定义“怎么测、怎么判定”（6.A–6.G），执行结果见 §6.H。**O10 已执行**；性能数字只作为采集数据，不设通过线；并发追加未执行（依赖阶段二接口）。

### 6.A 测试环境（A）

| 项 | 值 | 说明 |
|---|---|---|
| OS | Windows 11 Home China 10.0.26300 | 本机实测（2026-12-13） |
| CPU | Intel Core i7-14650HX，16 核 / 24 逻辑核 | 本机实测 |
| 内存 | 16,547,704 KB（约 15.8 GiB） | 本机实测 |
| 磁盘 | D: 剩余约 276.6 GiB | 本机实测；要求 SSD |
| Python | 3.11.9（`.venv`） | 与生产基线一致 |
| SQLite | 3.45.1 | 与生产基线一致 |
| 数据库配置 | WAL、`synchronous=FULL`、`busy_timeout=5000`、`foreign_keys=ON` | 由 `database/db.py` 每连接校验 |
| 连接方式 | 每个写事务新建连接；`BEGIN IMMEDIATE`；整事务重试最多 3 次（0.1s/0.2s 退避） | 与 `write_transaction` 一致 |
| 测试数据规模 | 基线：5 项目 × 200 文献（1000 文献）、200 findings；大规模：1 项目 × 50,000 文献、10,000 findings | 覆盖 MVP 与索引退化 |
| 数据隔离 | 只用 `tmp_path`/临时副本；禁止指向 `data/paperproof.db` | 硬性要求 |
| 记录项 | 压测前后环境快照、数据库 `PRAGMA` 快照、脚本版本与随机种子 | 保证可复现 |

### 6.B 并发场景（B）

| ID | 场景 | 进程 × 线程 | 每线程操作 | 读写比 | 事务长度 | 正式轮次 | 目的 |
|---|---|---|---|---|---|---|---|
| S1 | 低竞争读写 | 1 × 4 | 200 | 90/10 | 单条 INSERT | 3 | 基线延迟 |
| S2 | 均衡竞争 | 1 × 8 | 200 | 50/50 | 单条 INSERT/查询 | 3 | 常见页面负载 |
| S3 | 高写竞争 | 1 × 8 | 200 | 10/90 | 单条 INSERT | 3 | 锁等待与重试 |
| S4 | 多进程写 | 2 × 4 | 100 | 50/50 | 单条 INSERT | 3 | 模拟多 Streamlit 进程 |
| S5 | 并发重排（不同文档） | 1 × 4 | 50 | 纯写 | 全量重排（≥50 文献） | 3 | 重排吞吐与编号守恒 |
| S6 | 并发重排（同一文档） | 1 × 4 | 20 | 纯写 | 全量重排 | 3 | guard 冲突与串行化 |
| S7 | 并发追加 | 1 × 4 | 100 | 纯写 | 末尾 append | 3 | **依赖阶段二 append 接口**；未实现时只能用测试脚本执行等价 INSERT，不得声称产品接口已验证 |
| S8 | 写中异常退出 | 2 × 1 | 20 轮 | 纯写 | 混合 | 20 轮 | 崩溃恢复 |

补充约束：
- S1–S4 的“读”走 `read_transaction` 或单条查询；“写”走 `write_transaction`。
- S5/S6 使用 `services/reference_service.renumber`；S6 预期出现 `RenumberGuardConflict` 或等待后成功，不允许交错编号。
- 所有场景在 `synchronous=FULL` 下执行；另做一轮 `synchronous=NORMAL` 对照，仅用于性能参考，不作为验收口径。

### 6.C 数据正确性检查（C）

每轮结束后（以及异常退出重启后）必须执行：

1. **重复编号**：`SELECT document_id, seq_no, COUNT(*) FROM "references" WHERE deleted_at IS NULL AND seq_no IS NOT NULL GROUP BY 1,2 HAVING COUNT(*)>1` 必须为空。
2. **编号不连续/NULL**：每个文档有效行必须满足 `MIN(seq_no)=1`、`MAX(seq_no)=COUNT(*)`、`COUNT(DISTINCT seq_no)=COUNT(*)`、`SUM(seq_no IS NULL)=0`。
3. **重复审计**：按 `(operation_id, reference_id, old_seq, new_seq)` 分组不得出现重复；每次重排 `reference_number_changes` 行数 = 实际 old≠new 数。
4. **部分提交**：一次重排的“编号回填 + 审计 + `citation_sync=not_synced` + operation_id”必须同时存在；任一缺失即失败。
5. **Guard 残留**：`SELECT COUNT(*) FROM renumber_guard` 必须为 0。
6. **外键错误**：`PRAGMA foreign_key_check` 必须为空。
7. **数据丢失**：按工作负载清单（业务键集合）对比期望行数/键集合；缺失即失败。
8. **重复业务操作**：带 `idempotency_key` 的重复提交只允许一条；无幂等键场景按业务唯一键核对。
9. **已提交但页面未反映**：每轮后用 `project_service.get_project_status` 与 `project_repo.fetch_project_status` 读取，和直接 SQL 结果逐项比对（五事实 + 计数）。
10. **完整性**：`PRAGMA integrity_check` 必须为 `ok`。

### 6.D 错误分类口径（D）

按 `sqlite3.Error.sqlite_errorcode` / `sqlite_errorname` 分类，**不按消息文本**；判定顺序固定 `BUSY_SNAPSHOT` 先于 `BUSY`。

| 类别 | 判定 | 计入系统错误 | 是否重试 | 示例 |
|---|---|---|---|---|
| 业务拒绝 | 工作负载声明的预期拒绝（guard 冲突、非法参数、重复幂等提交） | 否 | 否 | `RenumberGuardConflict` |
| BUSY | 主码 5 / `SQLITE_BUSY` | 是 | 是（整事务） | 普通写锁等待超时 |
| BUSY_SNAPSHOT | 517 / `SQLITE_BUSY_SNAPSHOT` | 是 | 是（重读重做） | 读事务升级写 |
| LOCKED | 6 / `SQLITE_LOCKED` | 是 | 否（先诊断） | 游标/共享缓存占用 |
| 唯一约束 | 2067 / `SQLITE_CONSTRAINT_UNIQUE` | 按场景：预期重复=业务拒绝；非预期=系统错误 | 否 | 重复 `seq_no` |
| 外键 | 787 / `SQLITE_CONSTRAINT_FOREIGNKEY` | 是 | 否 | 引用不存在文档 |
| CHECK | 275 / `SQLITE_CONSTRAINT_CHECK` | 是 | 否 | 非法枚举 |
| 其他 | 其余错误码 | 是 | 否 | I/O、语法 |

统计必须同时给出“业务拒绝数 / 系统错误数 / 重试成功数”，业务拒绝不得混入系统错误率。

### 6.E 性能指标与统计口径（E）

1. **预热**：每场景先跑 50 次/线程，不计入正式统计。
2. **正式轮次**：3 轮；报告 3 轮的中位数，并附每轮原始值。
3. **延迟定义**：从调用 `write_transaction` 前到返回后的墙钟时间，**包含**重试与退避；另报“单次尝试耗时（不含退避）”作为对照。
4. **P50/P95**：最近秩法（排序后取第 `ceil(p×n)` 个），不插值；样本量每轮 ≥200。
5. **汇总字段**：计划操作数、成功数、业务拒绝数、系统错误数、重试次数、首次尝试成功率、最终成功率、P50/P95/最大延迟。
6. **成功率分母**：计划操作数；失败请求计入分母。延迟统计只取成功请求，失败请求单独列 P50/P95。
7. **随并发量变化**：按 2/4/8/16 线程各跑一遍 S2，绘制成功率与 P95 曲线。
8. **对照**：`synchronous=FULL` vs `NORMAL` 各一轮，仅作参考，不改变验收阈值。

### 6.F 异常退出验证（F）

1. 用独立进程执行写事务，在随机 1–3 秒后用 `Stop-Process -Force` 终止；重复 20 轮。
2. 分别覆盖：**提交后、客户端确认前**；**COMMIT 前**；**事务执行中**。
3. 重启后依次检查：`integrity_check` → `foreign_key_check` → `renumber_guard` 残留 → 有效编号连续唯一非 NULL → 审计完整性 → 期望已提交行存在 / 未提交行不存在 → `journal_mode` 仍为 WAL。
4. 每轮保留崩溃前数据库副本与进程日志；任何部分提交或 guard 残留判为硬失败。

### 6.G 建议规模与阈值（待批准）（G）

#### 6.G.1 硬性正确性要求（不可调整）

| 要求 | 判定 |
|---|---|
| 有效编号重复 | 必须 0 |
| 有效编号不连续 / NULL | 必须 0 |
| `renumber_guard` 残留 | 必须 0 |
| 部分提交（编号/审计/同步不一致） | 必须 0 |
| 审计重复 / 缺失 | 必须 0 |
| `PRAGMA integrity_check` | 必须 `ok` |
| `PRAGMA foreign_key_check` | 必须为空 |
| 异常退出后已提交数据丢失 | 必须 0 |
| 同一幂等键重复业务结果 | 必须 0 |

#### 6.G.2 建议性能目标（可随硬件调整，全部待批准）

| 场景 | 建议目标 | 理由 |
|---|---|---|
| S1 低竞争（4 线程，90/10） | 最终成功率 ≥ 99.9%；P95 ≤ 200 ms | 单条写 + FULL 同步在 SSD 上通常 1–10 ms；200 ms 留 20 倍余量 |
| S2 均衡（8 线程，50/50） | 最终成功率 ≥ 99.5%；P95 ≤ 500 ms | 读写混合，允许少量 BUSY 重试 |
| S3 高写（8 线程，10/90） | 最终成功率 ≥ 99%；P95 ≤ 1500 ms；首次尝试成功率 ≥ 90% | `busy_timeout=5000`、3 次尝试、退避 ≤0.3 s；1.5 s 为保守上限 |
| S4 多进程（2×4） | 最终成功率 ≥ 99%；P95 ≤ 1500 ms | 跨进程锁竞争更明显 |
| S5 并发重排（不同文档） | 最终成功率 ≥ 99.9%；50 文献重排 P95 ≤ 500 ms | 50 次回填 + 50 次审计 + 同步更新 |
| S6 同文档重排 | 100% 串行化：要么完整成功，要么明确业务拒绝；编号零交错 | guard + `BEGIN IMMEDIATE` 的正确性要求 |
| S8 异常退出 | 20/20 轮恢复后全部硬性正确性要求通过 | 原子性与 WAL 恢复要求 |

#### 6.G.3 建议测试矩阵（具体数字）

| 项 | 建议值 | 为什么 |
|---|---|---|
| 线程数 | 4 / 8 / 16（S2 曲线）；S1/S3/S4 固定 4/8/8 | 覆盖 Streamlit 单进程多会话与多进程；16 线程用于观察锁竞争拐点 |
| 进程数 | 1 与 2 | 2 个进程最贴近多实例部署，更多进程收益低 |
| 每线程操作数 | 200（S1–S3、S7）；100（S4）；50（S5）；20（S6） | 每轮 ≥200 样本才能稳定估计 P95；重排成本高，降低次数 |
| 轮次 | 3 轮正式 + 1 轮预热 | 3 轮可看方差；预热排除首次连接/缓存影响 |
| 读写比 | 90/10、50/50、10/90 | 覆盖读多、均衡、写多 |
| 数据规模 | 1,000 文献基线；50,000 文献大规模；10,000 findings | 基线贴近 MVP；大规模验证索引与扫描退化 |
| 异常退出 | 20 轮，每轮 1 次强杀 | 20 次足以暴露常见崩溃窗口，成本可控 |
| 随机种子 | 固定并记录 | 可复现 |

#### 6.G.4 失败处理

- **硬性正确性失败**：立即停止压测，保留数据库副本、日志、随机种子；按根因修复代码后重跑全部场景，不得通过放宽阈值解决。
- **性能目标未达**：记录硬件与配置，报告差异；是否调整阈值由用户决定，不得自行放宽。
- **环境差异**：换机器必须重测并注明硬件，不得直接套用本机数字。

### 6.H 执行结果（2026-12-13，已执行）

**执行对象与隔离**：压测对象为已提交基线 `de58486` 的独立导出副本（`git archive` → 临时目录），原因是执行时工作区存在未提交的阶段二改动，不能把压测结果与移动目标混在一起。真实库 `data/paperproof.db` 未被任何压测指向：压测器对 `--db` / `--baseline` 做硬性校验，命中真实库路径直接退出；真实库在压测前后均为 `projects` 等业务表 0 行、`reset_guard=1`、`integrity_check=ok`、`foreign_key_check` 空、`user_version=2301`。`storage/backups/` 三个既有备份文件大小与修改时间均未变化。

**环境**：Windows 10.0.26300、i7-14650HX（24 逻辑核）、Python 3.11.9、SQLite 3.45.1；连接读回 `journal_mode=wal`、`synchronous=2`、`busy_timeout=5000`、`foreign_keys=1`、`user_version=2301`。

**规模与场景**：1,000 与 50,000 参考文献各一套独立库（每文档 50 条、每文档一个项目）；S1 低竞争 90/10、S2 高写 10/90（2/4/8/16 线程），S3 多进程 2 进程 × 4 线程 50/50，S4 同文档并发重排 4 线程；每线程预热 50，正式 3 轮（每轮 S1/S2 200、S3 100、S4 20）；另做 `synchronous=NORMAL` 对照 1 组（仅性能参考）。S6 强杀以 50k 基线执行 20 轮（前 7 / 中 6 / 后 7，每轮 20,000 行）。**6.B 的编号与并发为方案初稿，实际执行口径以本段与下表为准。** **S7 并发追加：冻结基线无 append 接口，标“依赖阶段二接口，未执行”，未用替代测试顶替。**

**硬性正确性（所有场景、所有轮次一致）**

| 检查项 | 结果 | 断言方式 |
|---|---|---|
| 重复编号 | 0 | 按 `(document_id, seq_no)` 分组 `HAVING COUNT(*)>1` |
| 编号不连续 / NULL | 0 个文档 | `SUM(seq_no IS NULL)=0`、`MIN=1`、`MAX=COUNT(*)`、`COUNT(DISTINCT)=COUNT(*)` |
| Guard 残留 | 0 | `SELECT COUNT(*) FROM renumber_guard` |
| 部分提交 | 0 | 每个重排 operation 的 `reference_number_changes` 行数 = 该次 `changed_count`；目标文档 `citation_sync='not_synced'` 且 `citation_sync_operation_id` 属于成功 operation 集合 |
| 重复审计 | 0 组 | 按 `(operation_id, reference_id, old_seq, new_seq)` 分组 `HAVING COUNT(*)>1` |
| `PRAGMA integrity_check` | `ok` | 每个场景 3 轮结束后执行（强杀场景每轮执行） |
| `PRAGMA foreign_key_check` | 空 | 每个场景 3 轮结束后执行（强杀场景每轮执行） |

重排审计非空：1,000 档与 50,000 档各含 2 次真正产生变更的重排（各 50 行 `reference_number_changes`），其余为重排后幂等（0 变更），逐 operation 核对无不一致。

**性能数据（FULL；单位 ms；成功率均为 100%，重试均为 0，系统错误均为 0）**

1,000 参考文献：

| 场景 | 并发 | 样本 | P50 | P95 | 最大 |
|---|---|---|---|---|---|
| S1 90/10 | 2 线程 | 1200 | 0.03 | 12.32 | 46.03 |
| S1 90/10 | 4 线程 | 2400 | 0.03 | 16.15 | 318.35 |
| S1 90/10 | 8 线程 | 4800 | 0.03 | 21.99 | 577.81 |
| S1 90/10 | 16 线程 | 9600 | 0.03 | 42.74 | 833.13 |
| S2 10/90 | 2 线程 | 1200 | 11.58 | 21.71 | 38.84 |
| S2 10/90 | 4 线程 | 2400 | 12.43 | 45.61 | 1087.32 |
| S2 10/90 | 8 线程 | 4800 | 16.97 | 48.63 | 2615.49 |
| S2 10/90 | 16 线程 | 9600 | 33.75 | 120.43 | 3702.59 |
| S3 多进程 2×4 | 8 | 2400 | 0.23 | 39.91 | 674.06 |
| S4 同文档重排 | 4 | 240 | 15.14 | 46.78 | 563.99 |
| S2 对照 NORMAL | 8 线程 | 4800 | 27.83 | 65.67 | 217.83 |

50,000 参考文献：

| 场景 | 并发 | 样本 | P50 | P95 | 最大 |
|---|---|---|---|---|---|
| S1 90/10 | 2 线程 | 1200 | 6.06 | 12.92 | 51.40 |
| S1 90/10 | 4 线程 | 2400 | 7.44 | 14.65 | 45.92 |
| S1 90/10 | 8 线程 | 4800 | 14.33 | 19.76 | 67.87 |
| S1 90/10 | 16 线程 | 9600 | 37.68 | 43.13 | 83.73 |
| S2 10/90 | 2 线程 | 1200 | 11.42 | 24.21 | 57.20 |
| S2 10/90 | 4 线程 | 2400 | 12.16 | 42.42 | 1299.97 |
| S2 10/90 | 8 线程 | 4800 | 22.53 | 65.74 | 2287.82 |
| S2 10/90 | 16 线程 | 9600 | 29.96 | 89.02 | 3591.83 |
| S3 多进程 2×4 | 8 | 2400 | 8.04 | 44.21 | 873.59 |
| S4 同文档重排 | 4 | 240 | 60.86 | 826.89 | 5045.63 |
| S2 对照 NORMAL | 8 线程 | 4800 | 17.44 | 63.22 | 774.75 |

观察（只陈述数据，不作通过判定）：
- 全场景 `success_rate=1.0`、`retries=0`、`BUSY/BUSY_SNAPSHOT/LOCKED` 错误 0 次；`busy_timeout=5000` 把锁等待吸收为延迟，没有升级为失败，因此**重试路径在本次负载下未被触发**（其正确性仍只由单元测试覆盖）。
- 写占比升高（S2）与线程数升高时 P95/最大值上升明显；1,000 档尾延迟绝对值高于 50,000 档部分场景，属于测试期间工作区存在并发开发活动带来的噪声，性能数据不用于结论。
- 同文档重排 S4：240 次正式重排全部成功，`RenumberGuardConflict=0`；原因是 `BEGIN IMMEDIATE` 已串行化写事务，guard 只在同一事务内检查，故并发场景下冲突不可达。
- 强杀 20/20 原子：COMMIT 前 7/7 为 0 行；COMMIT 执行中 6/6 为 0 行且子进程均未打印 `COMMITTED`（说明确实在 COMMIT 未返回时被杀），WAL 残留 2.1–2.5 MB 由下次打开恢复为未提交状态；COMMIT 成功后 7/7 为 20,000 行（子进程测得的 COMMIT 耗时 5.9–9.6 ms）。每轮均 `integrity_check=ok`、`foreign_key_check` 空、`renumber_guard=0`。**未预设“COMMIT 期间强杀一定提交或一定回滚”，以上均为实测状态。**
- 进程强杀 ≠ 断电：`TerminateProcess` 不丢失操作系统已接收的写入，因此本结果不能外推到断电/掉电场景（未测试）。

**原始结果文件**：`<LOCAL_TEMP>/o10/results/`（`s1_*`、`s2_*`、`s2n_*`、`mp_*`、`rn_*`、`kill_50000.json`；临时目录，未纳入版本库）。

**批准状态：已执行。S7 并发追加依赖阶段二接口，未执行；真实 2.2 库仍未验证。**

---

## 7. 阶段二 P0 增补（DOCX 解析与章节匹配）

> 本节为阶段二 P0 实施记录，**原始 `PaperProof_2.3_PDR.md` 仍未被修改**。详细决策见 `docs/decisions/ADR-013-phase2-p0-docx-and-reference-list-sync.md`。

| 编号 | 影响 PDR 位置 | 原始要点 | 增量要求 | 验证状态 |
|---|---|---|---|---|
| R14 | 10.5 第五步（L1298–L1307） | 无可靠身份依据时判“文本不一致” | 默认口径改为：同位置文本不同一律 `unresolved`；仅“两侧 DOI 有效且相同、均唯一、无相反证据”才允许 `text_mismatch`。身份依据规则**待批准、默认关闭**（`IDENTITY_BASIS_DEFAULT_ENABLED=False`） | 已实现；两种路径均有测试（`tests/test_reference_list_matcher.py`）；规则本身待批准 |
| R15 | 5.1（L204）、10.5 第一步（L1277–L1278） | 记录解析覆盖，但未规定覆盖与章节范围的关系 | 覆盖判定只绑定参考文献章节范围：页眉页脚、封面/章节外表格、章节外文本框/公式只做全篇声明；章节内未支持内容或位置不确定才 `unknown`；章节内**完整解析**表格不算 `unknown` | 已实现；`tests/test_docx_coverage.py` 10 项通过 |
| R16 | 10.3（L1254–L1264）、10.4（L1266–L1273） | 两种同步状态独立 | 审计并测试：两状态只由 `sync_service` 写入；页面操作不会把 `unknown` 变为 `synced`，`unknown` 只由重算改变 | 已实现；`tests/test_sync_status.py` 10 项通过 |
| R17 | 5.1（L198–L210） | 未规定解析与写事务的版本竞态 | 版本读取→事务外解析→`BEGIN IMMEDIATE`→重读版本→过期拒绝→原子写入；失败清理本次上传文件 | 已实现；`tests/test_paper_service.py::test_version_change_during_parse_aborts_without_partial_write` 通过 |
| R18 | 8.1、17.1 | 未规定测试对真实库的隔离 | 测试默认路径临时化 + `db.connect` 测试进程拒绝真实库 + `init_db` CLI 拒绝真实库 | 已实现；`tests/test_real_db_guard.py` 通过 |

### 7.1 冲突与事件记录

| # | 内容 | 结论 |
|---|---|---|
| C10 | PDR 10.5 判 `text_mismatch` 的条件与 TEST_PLAN M4/MB5 相反 | 采用 TEST_PLAN 的保守默认（`unresolved`）；身份依据规则待批准、默认关闭 |
| C11 | 页眉页脚、封面表格、章节外文本框/公式既被声明“未扫描”，又曾被当作 `unknown` 依据 | 已修正：全篇声明不参与章节判定，只有章节范围内未支持内容才 `unknown` |
| E1 | 本轮之前的测试曾写入真实库 `data/paperproof.db` | **如实记录**：未修改/未清理真实库，未验证其数据完整性；已加三层拦截，但该风险不因此关闭 |

### 7.2 验证状态

| 项 | 状态 | 证据 |
|---|---|---|
| 八类差异分类（含默认 `unresolved` 与 DOI 开关两路径） | 已实现 / 已运行通过 | `tests/test_reference_list_matcher.py` |
| 覆盖判定 10 项 | 已实现 / 已运行通过 | `tests/test_docx_coverage.py` |
| 状态映射与独立性 6.2 | 已实现 / 已运行通过 | `tests/test_sync_status.py` |
| 上传解析版本竞态 6.4 | 已实现 / 已运行通过 | `tests/test_paper_service.py` |
| 页面 AppTest 6.5 | 已实现 / 已运行通过 | `tests/test_app_sync_page.py` |
| 真实库守卫 | 已实现 / 已运行通过 | `tests/test_real_db_guard.py` |
| 真实学校模板大样本覆盖 | **未执行** | — |
| 身份依据规则产品批准 | **待批准** | ADR-013 §1 |
| 真实库历史写入影响评估 | **未执行** | ADR-013 §5 |

---

## 8. 阶段二 P1 增补（正文引用提取与 citation_sync）

> 本节为阶段二 P1 实施记录，**原始 `PaperProof_2.3_PDR.md` 仍未被修改**。详细决策见 `docs/decisions/ADR-014-phase2-p1-citation-sync.md`。

| 编号 | 影响 PDR 位置 | 原始要点 | 增量要求 | 验证状态 |
|---|---|---|---|---|
| R19 | 5.3（L254–L300） | 支持五种方括号数字引用，异常需可定位 | 每次出现单独记录位置；组合引用拆条但保留原始组合文本；异常含段落/字符区间；去重；页眉页脚/公式不参与引用降级 | 已实现；`tests/test_citation_parser.py` 通过 |
| R20 | 10.1–10.2（L1231–L1252） | 三态与 unknown→synced 转换 | 引用匹配只用“编号→有效 seq_no”；覆盖不足或编号信息不可靠（空/重复）→ unknown；明确不连续 → not_synced；硬解析错误/dangling → not_synced；未引用文献仅诊断 | 已实现；`tests/test_citation_sync.py` 通过 |
| R21 | 8.4、10.2 | 仅有 `citation_parse_issues_json` | 新增 `citation_sync_detail_json`、`citation_sync_checked_at`，两状态诊断分开保存 | 已实现；迁移 2302 与备份/回滚测试通过 |
| R22 | 9.2（L547）、10.2（L1246） | 末尾追加不修改 citation_sync | 追加时刷新诊断但保持状态；重排时写入失效标记 | 已实现；服务测试通过 |

### 8.1 冲突与待确认

| # | 内容 | 处理 | 状态 |
|---|---|---|---|
| C12 | 任务要求“参考文献新增后旧状态失效” vs PDR“末尾追加保持原值” | 遵循 PDR：保持状态、刷新诊断（ADR-015 F 已冻结） | **已决定** |
| C13 | `[2024]` 是否导致 `not_synced` | 只记年份诊断，不单独降级（ADR-015 B 已冻结） | **已决定** |
| C14 | 未被引用文献是否影响 `citation_sync` | 独立诊断，不影响状态；方案 C 只进候选（ADR-015 C） | **已决定**（转正口径待定） |
| C15 | 系统编号不连续判 `not_synced` 还是 `unknown` | 明确不连续 → `not_synced`；空/重复等不可靠信息 → `unknown`；不重排（2026-12-15 已定，见 R23） | **已决定** |
| C16 | 报告与 findings 流水线 | 本轮未实现，报告要求标“依赖其他模块/未执行” | 未执行 |

### 8.2 验证状态

| 项 | 状态 | 证据 |
|---|---|---|
| 引用格式/异常/位置/去重/表格 | 已实现 / 已运行通过 | `tests/test_citation_parser.py` |
| 匹配、缺失、未引用、重复、组合、编号异常、软删除 | 已实现 / 已运行通过 | `tests/test_citation_sync.py` |
| 追加保持状态、重排失效、两状态诊断独立 | 已实现 / 已运行通过 | `tests/test_citation_sync.py` |
| 页面双状态与诊断展示 | 已实现 / 已运行通过 | `tests/test_app_sync_page.py` |
| 迁移 2302（备份/回滚/完整性） | 已实现 / 已运行通过 | `tests/test_migrations.py`、`tests/test_migration_2200.py` |
| 报告同步状态 | **未执行（依赖报告模块）** | — |
| 真实模板大样本 | **未执行** | — |

---

## 9. 阶段一语义冻结增补（正文引用与 citation_sync）

> 本节记录 2026-12-15 语义冻结，**原始 `PaperProof_2.3_PDR.md` 仍未修改**。详细决策与审查见 `docs/decisions/ADR-015-phase2-semantic-freeze.md`。

| 编号 | 影响 PDR 位置 | 原始要点 | 冻结口径 | 状态 |
|---|---|---|---|---|
| R23 | 10.2（L1243–L1252） | 编号映射异常 → not_synced；无法可靠映射 → unknown | 明确不连续且信息可可靠读取 → `not_synced`；编号为空/重复 → `unknown`；一律不重排 | 已实现、已测试通过 |
| R24 | 5.6（L388–L394） | `uncited_reference` 为正式 finding，不改变同步状态 | 仅作独立诊断；覆盖不足时标 `uncited_conclusive=false`，页面显示“可能未被引用”，不写成确定 finding | 已实现；**最终处置待澄清** |
| R25 | 5.3（L254–L300）、5.6 | `[2024]` 不得当作编号引用 | 只记 `ambiguous_year_like`、保留位置；不判映射失败、不改变 `citation_sync` | 已实现、已测试通过 |
| R26 | 10.2 | 末尾追加快路径 | 追加后复查唯一性/连续性、执行新文献引用检查、重算 `reference_list_sync`；不得修改 `citation_sync` | 已实现、已测试通过 |
| R27 | 5.6、10.2 | 区分“没有发现引用”与“无法确认” | 零引用判 `synced` 但必须显示“未检测到可识别引用、不代表没有引用”；覆盖不足 → `unknown` | 已实现、已测试通过 |
| R28 | 5.6（L391） | `uncited_reference` 为正式 finding，未规定覆盖不足时处置 | **方案 C（已批准）**：触发条件 = 正文引用覆盖不足（文本框/脚注/未完整表格/截断/段落未纳入）。此时只进候选列表（`detail.uncited_references`，`uncited_conclusive=false`），**不写 findings 表**、不参与项目状态、不改变 `citation_sync`；页面标题用“可能未被正文引用的系统文献（结果不确定）”，必须出现“覆盖不足，无法断言”，不得用确定性表述。覆盖恢复后可恢复为诊断；**是否转为正式 finding、何时入表，PDR 无依据 → 待定**。编号异常时同属信息不可靠，暂不作确定结论（口径待定） | 已实现、已测试通过；转正口径待定 |
| R29 | 7.4、8.2 | 测试必须使用隔离数据 | pytest 进程**无条件**拒绝真实库；环境变量不可绕过；连接、初始化/迁移、CLI 三处均拦截；人工验证仅限非 pytest 流程 | 已实现、已测试通过 |
| R30 | 5.6（L391） | 未引用 finding 不得因能力不足误判 | `uncited_status` 分档：`confirmed`（覆盖充分+编号可靠+无硬错误+至少一条数字引用）/ `no_recognizable_citations`（零可识别引用）/ `citation_parse_uncertain` / `coverage_insufficient` / `numbering_unreliable`；仅 `confirmed` 具备正式 finding 依据，其余只进候选；不改变 `citation_sync` | 已实现、已测试通过 |
| R31 | 5.1、10.5 覆盖 | 表格可能含引用 | 表格块新增 `has_content`：真正空表格不影响覆盖；有文本或有未支持结构的表格未完整解析时必须计入覆盖不足；表格内引用按正文/参考文献范围分别扫描或排除 | 已实现、已测试通过 |
| R32 | 8.4 | `content_text` 上限 2 MB | 单位明确为 **UTF-8 字节**；按 `len(text.encode("utf-8"))` 计，不再用字符数；数值 2 MB 不变 | 已实现、已测试通过 |
| R33 | 5.1 表格解析 | 合并单元格去重 | 仅当相邻单元格共享同一底层 `w:tc` 时去重；内容相同的独立单元格分别保留；不制造重复引用记录 | 已实现、已测试通过 |
| R34 | 9.2、10.2 | 重排后旧诊断失效 | stale 诊断保留 `previous_counts`/`previous_coverage`；页面明确“诊断已过期”，不得误显示为覆盖不足或解析失败 | 已实现、已测试通过 |
| R35 | 5.7、8.2 角色 | 补充材料上传 | `role='supplement'` 不降级当前主文档、`is_current=0`；只有 `role='main'` 才切换当前主文档 | 已实现、已测试通过 |
| R36 | 8.2（L801/L821/L828） | `role` / `is_current` 定义；部分唯一索引仅约束 `role='main'` | **补充材料隔离口径（已确认）**：supplement 上传成功、失败、解析失败、重复上传、替换均不得改变当前 main 的 `is_current`、`document_id`、参考文献关联、两状态与版本历史；main 替换在单个 `write_transaction` 内完成“降级旧 main + 插入新 main + 同步”，任一失败整体回滚。supplement 与 main 的关联当前仅通过同 `project_id` + `role` 表达，**不新增字段/表**；PDR 未定义 supplement 的删除入口与文献归属，**待定** | 已实现、已测试通过（删除入口不存在，未验证） |
| R37 | 5.6（L391） | `uncited_reference` 逐条判定 | 以**每条有效非空文献**为单位，记录五维：正文覆盖、引用语法识别覆盖、编号可靠性、映射完整性、例外（未支持格式/用户说明/覆盖不足）。结论：`cited` / `confirmed_uncited` / `explained_exempt` / 各类 `candidate_*`。仅 `confirmed_uncited` 具备正式 finding 依据；其余只进候选，**方案 C 不变**。用户说明的存储/查询尚未实现，当前仅纯函数支持 `explained_reference_ids`，服务层传空集合 | 已实现、已测试通过；用户说明集成待定 |
| R38 | 7.4、8.2 | 测试隔离 | pytest 下真实库保护对**连接、初始化、迁移、探测（`_existing_version`）、备份、CLI** 全部无条件生效；环境变量不可绕过；非 pytest 保留合法连接 | 已实现、已测试通过 |

### 9.1 待澄清

| # | 问题 | 当前处理 |
|---|---|---|
| Q1 | 扫描覆盖不足/恢复后，`uncited_reference` 候选何时可转为正式 finding 并写入 findings 表？ | 方案 C：覆盖不足只进候选、不写 findings；恢复后仅恢复诊断；**转正口径待定** |
| Q2 | 编号为空/重复属数据库约束下不可达状态，是否仍需保持 `unknown` 防御？ | 保留防御与纯函数测试 |

### 9.2 验证状态

| 项 | 状态 |
|---|---|
| A 正文重复引用 / 列表撞号 | 已实现、已测试通过 |
| B `[2024]` 诊断 | 已实现、已测试通过 |
| C 未引用文献独立性 | 已实现、已测试通过；方案 C 已批准（候选不写 findings、页面“覆盖不足，无法断言”）；转正口径待定 |
| D 编号明确不连续 → not_synced | 已实现、已测试通过（行为变更） |
| E 两状态独立 | 已实现、已测试通过 |
| F 末尾追加保持 citation_sync | 已实现、已测试通过 |
| G 零引用与无法确认区分 | 已实现、已测试通过 |
| 真实 2.2 历史库迁移兼容性 | **未验证** |
| O10 / 报告层 / 端到端验收 | **本轮未执行** |



