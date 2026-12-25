# 历史 O10 脚本追溯报告（只读，2026-12-19）

- **状态：** 追溯记录（草案级）。本报告不冻结任何参数、不批准任何脚本、不构成 O10 执行依据。
- **性质：** 只读检索与取证。**未修改**任何文件（含历史脚本与结果文件）；**未执行**任何历史脚本；**未覆盖**任何证据；**未打开**任何数据库（含历史测试库与真实库）；**未触碰** `data/paperproof.db-wal` / `-shm` 内容。
- **本轮检索时段：** 2026-12-19T19:44–19:58（Asia/Shanghai，UTC+08:00，约）。同日的上一轮检索（18:48–19:00）已产出 [历史证据查找报告](file:///D:/PaperProof/docs/review/o10-historical-evidence-search-report-2026-12-19.md)；本轮在该基础上**独立复核关键结论**并补充新增证据（脚本行级实现、强杀副本哈希、`VACUUM INTO` 试验产物）。
- **仓库基线（本轮开始）：** HEAD `de584861e51f7edd0ccba2cca9d66fb8fb2343c3`；index tree `fc5342ed8723fd965815e313ec8eab42936e3464`；暂存 44 / 未暂存 20 / 未跟踪 27（`git status --porcelain=v1 -uall` 共 71 行）。
- **证据分级：** 【已确认事实】/【历史执行记录】/【本轮实际检查结果】/【推断】/【未验证】/【待决策】。

---

## 1. 结论摘要

1. **【已确认事实】历史压测脚本已找回，且不在版本库内。**
   - 压测器：`C:\Users\Lenovo\AppData\Local\Temp\o10_runner.py`，33,551 B，mtime 2026-12-13T23:21:10，SHA256 `776EBE78F57B2DA90E5A338AC70E483B9A463D131D912A59CB0D20839CB141AE`。
   - 驱动：`C:\Users\Lenovo\AppData\Local\Temp\o10\run_matrix.py`，3,167 B，mtime 2026-12-13T21:43:32，SHA256 `7310C611CFBCAFD91407CBFD9D6675448C0A3FB2B9DC90D027087436620A8283`。
   - 上述两个 SHA256 与上一轮报告记录（`776EBE78…41AE`、`7310C611…8283`）**逐位一致** → 脚本在本轮之前未被替换或改动（仅能证明“与本轮记录一致”，不能证明“自生成以来未被改动”，因当时无哈希清单）。
2. **【已确认事实】历史原始结果已找回：** `C:\Users\Lenovo\AppData\Local\Temp\o10\results\`，共 **50 个文件**（25 个结果 JSON + 25 个 `.log.json`），另有 `results\kill_rounds\` 23 个文件（20 个轮次数据库副本 + 3 个基线 `.bak`）。目录位置与 Addendum-01 §6.H“原始结果文件：`<LOCAL_TEMP>/o10/results/`”一致。
3. **【已确认事实】仓库内、Git 全历史、终端历史均无 O10 脚本：**
   - `git log --all --name-only -- "*o10*"` → 0 命中；`git log --all --grep="O10"` → 0 命中；`git ls-files` 过滤 `o10|O10` → 0 命中；
   - 仓库 `*.py` 内容检索 `o10|O10|压测|并发压测` → 0 命中；
   - PowerShell 历史 `%APPDATA%\Microsoft\Windows\PowerShell\PSReadLine\ConsoleHost_history.txt` 存在（428 B，mtime 2026-06-24）但 `o10` → 0 命中。
4. **【已确认事实】“脚本—报告—候选版本”关联成立（效力严格限于 `de58486`）：**
   - `run_matrix.py` 写死 `PP_ROOT = …\Temp\o10\baseline`、`RUNNER = …\Temp\o10_runner.py`、`PY = d:\PaperProof\.venv\Scripts\python.exe`（L13–L18）；
   - `baseline\services\reference_service.py` 的 `git hash-object` = `adea9934dbf54935d613912c84ef188423ed98c8` = `de58486:services/reference_service.py`（本轮实测，一致）；
   - `baseline\database\schema.sql` 的 `git hash-object` = `43b40223e5bc68e492ed1e3248f7ba3d41ece31a` = `de58486:database/schema.sql`（本轮实测，一致）。
5. **【已确认事实】脚本实际断言与文档描述存在实质差异**（比 ADR-018 已记录的 4 项更多）：H1 过滤条件实际存在、H2 空文档不计失败、H3/H6/H7 时点为“每场景结束”、写负载为 `INSERT INTO projects`、无 `findings` 数据、无 S5（不同文档重排）与 S7（并发追加）子命令、无幂等重复提交场景、`integrity_check` 只取首行。详见 §5–§6 与 [H1–H7 SQL 核查报告](file:///D:/PaperProof/docs/review/o10-h1-h7-sql-verification-report-2026-12-19.md)。
6. **【已确认事实】未找到的项：** 脚本自身哈希清单、随机种子登记文件、真实库前后状态的原始输出文件、强杀子进程的退出码记录、`findings` 造数脚本、S5/S7/幂等场景的驱动代码——均未找到。
7. **【风险】脚本与结果仍在临时目录**，随时可能被系统清理或人工清空；**未入版本库**、**未归档到受控目录**、**无独立备份**。在归档并生成 SHA256 清单之前，不得把“脚本已取得”写成“脚本已受控”。

---

## 2. 检索范围、命令、时间与结果（逐项）

> 命令均在 `d:\PaperProof` 或直接对绝对路径执行；全部为只读（`Get-ChildItem` / `Get-FileHash` / `Select-String` / `git log|ls-files|hash-object|rev-parse|show` / `Get-Content`）。所有命令退出码 0。

| # | 检索目录 / 对象 | 检索命令（要点） | 时间 | 结果 |
|---|---|---|---|---|
| B-1 | `<LOCAL_TEMP>` 根目录（`C:\Users\Lenovo\AppData\Local\Temp`）按名过滤 `o10*` | `Get-ChildItem -Filter "o10*" -Force` | 19:44 | **命中**：文件 `o10_runner.py`（33,551 B）、目录 `o10\`（mtime 2026-12-13 23:21:24） |
| B-2 | `<LOCAL_TEMP>\o10\` 顶层 | `Get-ChildItem -Force` | 19:44 | **命中 20 项**：`baseline\`、`kill_rounds\`、`results\`、`baseline_de58486.zip`、`cleanup_real.py`、`env_snapshot.json/.py`、`o10_1000.db`、`o10_1000.db.meta.json`、`o10_50000.db`、`o10_50000.db.meta.json`、`probe16.json`、`probe_audit.py`、`probe_real.py`、`run_matrix.py`、`smoke_kill.json`、`smoke_rn.json`、`smoke_s1.json`、`summarize.py` |
| B-3 | `<LOCAL_TEMP>\o10\results\` | `Get-ChildItem -File -Force`；`ConvertFrom-Json` 解析 | 19:45 | **命中 50 个文件**（25 JSON + 25 `.log.json`）；另有子目录 `kill_rounds\` |
| B-4 | `<LOCAL_TEMP>\o10\results\kill_rounds\` | `Get-ChildItem -File -Force` + 哈希 | 19:52 | **命中 23 个文件**：`kill_before_{1..7}.db`、`kill_during_{1..6}.db`、`kill_after_{1..7}.db`、`paperproof-20261213T134945221189Z-vo10.bak`、`…T152036945962Z-vo10.bak`、`…T152124103677Z-vo10.bak` |
| B-5 | `<LOCAL_TEMP>\o10\kill_rounds\`（smoke 阶段） | `Get-ChildItem -Force` | 19:45 | **命中 4 个文件**：`kill_after_1.db` 655,360 B、`kill_before_1.db` 385,024 B、`kill_during_1.db` 659,456 B、`paperproof-20261213T134158512990Z-vo10.bak` 385,024 B（属 smoke 试验，非正式 20 轮） |
| B-6 | `<LOCAL_TEMP>` 邻近目录（`pp_*`） | `Get-ChildItem -Directory` + 名称正则 `o10|pp_` | 19:53 | 命中 15 个目录；其中 `pp_o10b\`（2026-12-19 17:31–17:32）是 **`VACUUM INTO` 试验**，非压测：`vacuum_case.py`、`seed.py`、`verify_backup.py`、`src2302.db`（+`-shm` 32,768 B、`-wal` 0 B）、`case1-qo0.vacuum.bak`（188,416 B）、`case2-qo1.vacuum.bak`（0 B）。其余 `pp_*` 为其它任务产物，**不含 O10 压测场景参数** |
| B-7 | 仓库根目录（递归名称） | `Get-ChildItem` 顶层；名称检索 `o10|O10` | 19:53 | **0 命中**（无 O10 脚本/结果/report 目录） |
| B-8 | Git 全历史 | `git log --all --oneline --name-only -- "*o10*"`；`git log --all --grep="O10"`；`git ls-files | Select-String 'o10|O10'` | 19:54 | **0 命中**（O10 从未进入版本库） |
| B-9 | 仓库代码内容 | `Grep -n "o10|O10|压测|并发压测" -g "*.py"` | 19:55 | **0 命中**（`scripts/`、`tests/`、`services/` 等均无压测脚本） |
| B-10 | 终端历史 | 读 `%APPDATA%\Microsoft\Windows\PowerShell\PSReadLine\ConsoleHost_history.txt` + `Select-String 'o10'` | 19:54 | 文件存在（428 B，mtime 2026-06-24 16:45:00）；`o10` **0 命中** |
| B-11 | 备份目录 | `Get-ChildItem storage\backups` | 19:54 | **4 个 `.bak`**：`…v2300.bak` ×3（各 184,320 B）+ `paperproof-20261219T103137548427Z-v2301.bak`（188,416 B，2026-12-19 18:31:37）。**无 O10 脚本**；§6.H 当时记录为“三个既有备份文件”，第四个为 2026-12-19 新增（与本轮无关，见 [2301 备份状态记录](file:///D:/PaperProof/docs/2301-backup-status-2026-12-19.md)） |
| B-12 | 历史脚本内容与基线一致性 | `Select-String` 关键断言；`git hash-object` 与 `git rev-parse de58486:…` 对比 | 19:48–19:56 | 脚本断言实现位置见 §5；基线副本 2 个关键文件与 `de58486` **完全一致** |
| B-13 | 结果文件数值抽样 | `ConvertFrom-Json` 解析 `rn_1000/rn_50000/s1_1000_t2/s2_1000_t8/mp_1000/s2n_1000_t8/kill_50000` | 19:51 | 数值与 §6.H 表**逐项吻合**（见 §5.4） |

**失败处理：** 无超时、无权限错误、无命令失败；未出现需要中断的情形。

---

## 3. 找到的文件清单（路径 / 大小 / mtime / SHA256）

### 3.1 脚本与工具（`<LOCAL_TEMP>\o10\` 及 `<LOCAL_TEMP>\`）

| 文件 | 绝对路径 | 大小(B) | mtime | SHA256 | 用途 | 关联报告 |
|---|---|---|---|---|---|---|
| `o10_runner.py` | `C:\Users\Lenovo\AppData\Local\Temp\o10_runner.py` | 33,551 | 2026-12-13T23:21:10 | `776EBE78F57B2DA90E5A338AC70E483B9A463D131D912A59CB0D20839CB141AE` | 压测器：`build/scenario/multiprocess/renumber/kill/worker` | Addendum-01 §6.B–§6.H |
| `run_matrix.py` | `…\Temp\o10\run_matrix.py` | 3,167 | 2026-12-13T21:43:32 | `7310C611CFBCAFD91407CBFD9D6675448C0A3FB2B9DC90D027087436620A8283` | 正式矩阵驱动 | §6.G.3、§6.H |
| `summarize.py` | `…\Temp\o10\summarize.py` | 2,894 | 2026-12-13T23:19:19 | `1C328F50A1EFD50A55EEA6EE87A512A0F11D25736F8375C627D84D4A31201859` | 结果聚合 | §6.H 两张表 |
| `env_snapshot.py` | `…\Temp\o10\env_snapshot.py` | 1,594 | 2026-12-13T21:43:14 | `9E00F22A67C1AE529C9503B924B99DE1E0F1477808B9F87AECAE10BC07A84126` | 环境采集（对象为 `o10_1000.db`） | §6.A、§6.H“环境” |
| `env_snapshot.json` | `…\Temp\o10\env_snapshot.json` | 595 | 2026-12-13T21:44:10 | `40890A156D204031ABAEEC995214170B4B67F98A93DA712A9271C0D40FE23E94` | 环境快照输出 | 同上 |
| `probe_real.py` | `…\Temp\o10\probe_real.py` | 554 | 2026-12-13T21:38:57 | `F2C98626B5A560F600AB11B61A93AF6272C6061DC73E48E37979EFB7DBE3CE34` | **打开真实库**做只读查询 | §6.H“真实库未被指向” |
| `cleanup_real.py` | `…\Temp\o10\cleanup_real.py` | 1,074 | 2026-12-13T21:39:21 | `07C929FA73E828D00F58ABF89A591F98EB87E5BE8F0A9194B0894AEB8C319C9A` | **写真实库**（`DELETE FROM projects WHERE title LIKE 'o10f-smoke-%'`） | Addendum-01 §7.1 E1 |
| `probe_audit.py` | `…\Temp\o10\probe_audit.py` | 626 | 2026-12-13T21:42:13 | `68C78E8AA67BF4D8E411316EC7FDBC388C0F271FD931A4C2F9955DF55224FFCD` | 审计行/operation 计数 | §6.H“重排审计非空” |
| `probe16.json` | `…\Temp\o10\probe16.json` | 40,633 | 2026-12-13T21:43:53 | `C1D5F4CEA5F36CAB2A7B17F2D7F93AD95CD1F4432043D93D185C496D24F57F71` | 16 线程探测输出 | 非正式 |
| `smoke_s1.json` | `…\Temp\o10\smoke_s1.json` | 3,280 | 2026-12-13T21:40:59 | `C6A45D064F5DBCBF19D6966C6DD682EBCE46779235AE7BFD12AC55CB70D556AF` | 冒烟（非正式） | — |
| `smoke_rn.json` | `…\Temp\o10\smoke_rn.json` | 965 | 2026-12-13T21:41:14 | `1F58948805EBFA943F30AF87845200AE1E17EFFF77D2B6397177B555A2044838` | 冒烟（非正式） | — |
| `smoke_kill.json` | `…\Temp\o10\smoke_kill.json` | 2,115 | 2026-12-13T21:42:01 | `F4CEAD0908EA340887E13F15FE366431A235EA76D38DD32BA3C5426821BA3619` | 冒烟（非正式） | — |

### 3.2 测试库与基线（`…\Temp\o10\`）

| 文件 | 大小(B) | mtime | SHA256 |
|---|---|---|---|
| `baseline_de58486.zip` | 139,305 | 2026-12-13T21:36:20 | `CF8CB0E0801E62EB7912955D09AE7AAAF4EF546AB8D2BFB8F53504991A863DB2` |
| `o10_1000.db` | 3,780,608 | 2026-12-13T21:46:29 | `8FC130C7D35823C06323E69A4AE6F35B74D0A05A6CB85BB60763A10D7630490E` |
| `o10_1000.db.meta.json` | 297 | 2026-12-13T21:44:11 | `966B4A7411E3DD2654D8604C9310CDCD2898B6E16440689B01F9EC805F70FC44` |
| `o10_50000.db` | 11,780,096 | 2026-12-13T21:49:44 | `EA916ADB7F928D0910BA0121D77CC04351DE77EE36E84D272E83398C07542B06` |
| `o10_50000.db.meta.json` | 10,836 | 2026-12-13T21:46:32 | `747D592D23AE010A54B544951BBB143573DA165E06BDA9FB74DFD4A076CBEFC2` |

> 上述测试库本轮**未打开**（避免产生/触碰 `-wal`/`-shm`），哈希与大小为纯字节读取结果。`baseline\` 目录为 `de58486` 的导出副本（A-1 已核 2 个关键文件 blob 一致；上一轮报告称 34/34 全部一致）。

### 3.3 结果文件（`…\Temp\o10\results\`，25 JSON + 25 `.log.json`）

| 文件 | 大小(B) | mtime | SHA256 |
|---|---|---|---|
| `build_1000.log.json` | 142 | 2026-12-13 21:44:11 | `FADC94960396CD38B56114F556778A94F964769FFF8C8BD24ABF758523AD3A09` |
| `build_50000.log.json` | 146 | 2026-12-13 21:46:32 | `FE3BC67EABD8AACA3FBF65FBBB8E0D12281F48FAB5305DE84AD2D0931B692EDA` |
| `kill_50000.json` | 12,369 | 2026-12-13 23:21:45 | `BE2F21B31EBD711886B49AE7E296A145899A40AE874D14DF4E9AA1DCDCA63FE6` |
| `kill_50000.log.json` | 4,577 | 2026-12-13 21:50:06 | `CA42721F55D671BDFD24A722B96B95B7AB3771F4999CB6216883B714888A0862` |
| `mp_1000.json` | 61,886 | 2026-12-13 21:46:01 | `7AE439A3E3B680830DBA447DC2C3D6E17924E9DA19CFA553F4492E774179A240` |
| `mp_1000.log.json` | 436 | 2026-12-13 21:46:01 | `1D0564E58B4116CBB14B3585CD4BCF46B6B4D585DE46926CCFD0BBE8BC4162A3` |
| `mp_50000.json` | 59,185 | 2026-12-13 21:48:58 | `146E6B4DBCE8D947E441519F071C1A1041269022ED25376A989CDED662F03C85` |
| `mp_50000.log.json` | 437 | 2026-12-13 21:48:58 | `DB9817B84A4188C23FB0DF6B679321C80655EF66A00BC7C1FEF18BF1A342DBA2` |
| `mp_child_0.json` | 59,705 | 2026-12-13 21:48:57 | `F3A76FFF778299B3130574CDC31FBA0B31A4AF2B260CFEA0F55F46B617E1B7DC` |
| `mp_child_1.json` | 59,631 | 2026-12-13 21:48:57 | `7843B8E126A6D9C90457284482C85957352B1651B5782B65EAAAE8580AB0390D` |
| `rn_1000.json` | 972 | 2026-12-13 21:46:07 | `924D282D1C7BC3A4E79942B6EE1E616DF76823FE95239B45B03064BF3C304D50` |
| `rn_1000.log.json` | 702 | 2026-12-13 21:46:07 | `C7E8316E12AD952AD9DB86FAA22D802BBD9DCB6D6BA96C8C39EC4A60CB365BE9` |
| `rn_50000.json` | 974 | 2026-12-13 21:49:25 | `6F223CFAC90ECFE8CD401DE3FCFA3192E3DF12355A16A699F4C62C00F5F9227D` |
| `rn_50000.log.json` | 702 | 2026-12-13 21:49:25 | `72A8F2C890AA39AFEEB0C4B6FCE06BA50BB84E7B67EF6F47AAD3CB6DFA41EE4E` |
| `s1_1000_t2.json` | 64,554 | 2026-12-13 21:44:13 | `05248A297403111A91E250A69717E3C6CEB24EE6A02BF4AC49953FE9B2B315E0` |
| `s1_1000_t2.log.json` | 636 | 2026-12-13 21:44:13 | `9DE0E8C799794ACAB459AD956E3F279AD264CF46484A84F24CE72AAF03722923` |
| `s1_1000_t4.json` | 127,278 | 2026-12-13 21:44:25 | `00BAD34B1DEFCD51EEC61398CD92176D2DBC2FF1C7CC0CBACCAF5C0526B2FB16` |
| `s1_1000_t4.log.json` | 637 | 2026-12-13 21:44:25 | `96E3C4C6BF6F8A5DBFE61F1345F9A21433717AB4A8E557F7CCA329FA30B12E70` |
| `s1_1000_t8.json` | 253,240 | 2026-12-13 21:44:44 | `5AB6E12D4643FCBE62067A63D02A17463455F2E17D0D6B87858FF65D0994FA8A` |
| `s1_1000_t8.log.json` | 637 | 2026-12-13 21:44:44 | `896D53321C05DC774646FFD0779ACF56CF0B115CDEC6032624A72B8D8689BAFC` |
| `s1_1000_t16.json` | 503,010 | 2026-12-13 21:45:11 | `B2C753A325541C21018C2E34D90ADEE6591E97EC31C567498A195365989F3AB7` |
| `s1_1000_t16.log.json` | 637 | 2026-12-13 21:45:11 | `BD7C8D6A9D56285FDE5A42579D3DF30C6CD55321AA8BE74DEB3181BD514C963F` |
| `s1_50000_t2.json` | 59,199 | 2026-12-13 21:46:37 | `4211606BAD27A07A5AC6E0E1FA8521DFE39CC4A9F5002788A1C001655E9E4F79` |
| `s1_50000_t2.log.json` | 637 | 2026-12-13 21:46:38 | `A073AA2A65516F3303899C956DD1D766C6FCEBF773E53CC261BFE538DCE1329C` |
| `s1_50000_t4.json` | 116,967 | 2026-12-13 21:46:54 | `8182FE907B30EB31995A58C4A458B37E21F61EA36B8C4ACD6E646FE11E201B54` |
| `s1_50000_t4.log.json` | 636 | 2026-12-13 21:46:54 | `9EB8C62A779C615C2FE50DC9149E3B7EA0D8BE1AA66469CCD2102D3AA748FD53` |
| `s1_50000_t8.json` | 238,706 | 2026-12-13 21:47:20 | `EED8DF64735F0A0F80DB54DAF5DDDDB6A92CDC63C8380CE9505BDBC32690B06D` |
| `s1_50000_t8.log.json` | 636 | 2026-12-13 21:47:20 | `BE4719E1D4073E2927B9695C3DB3BF7514A774C81CAACB89C40FBF52E780AFD8` |
| `s1_50000_t16.json` | 467,564 | 2026-12-13 21:48:10 | `CAAD1B8729383ED3295122BB9389952D33B5D37AFF29E52322E976EDBE8F61DA` |
| `s1_50000_t16.log.json` | 640 | 2026-12-13 21:48:11 | `439D2BB2DE43FEA8E1271E18949F0E7731658CC6265A85C4F81B812A5F58D215` |
| `s2_1000_t2.json` | 60,925 | 2026-12-13 21:44:22 | `D23146CFD9E708061DEC82DDB826F151F8406B3B71DB579C63C229F950751AEE` |
| `s2_1000_t2.log.json` | 635 | 2026-12-13 21:44:22 | `7020C3FE402629F5C7378E827F54528DDD4DAE068A2B5F9716FDF579F56278AD` |
| `s2_1000_t4.json` | 120,306 | 2026-12-13 21:44:40 | `1656EDEF762D4B045DECE0FC9E028199DF3753A3D3A4709F61AFA33DC829899E` |
| `s2_1000_t4.log.json` | 636 | 2026-12-13 21:44:40 | `5CBDDBC2530C00C47B7BECF44902B509463349A9F551AB34EFACDBA87646089D` |
| `s2_1000_t8.json` | 238,426 | 2026-12-13 21:45:05 | `4443206FF7A259310AC3A1894C2466580BCD4C55C042CF4A0712DFBB0D415BC3` |
| `s2_1000_t8.log.json` | 636 | 2026-12-13 21:45:05 | `365FB6549C57100ACA3CBEA8FFF1F175EC052ABF48720FC48DCB2DDF86430EF9` |
| `s2_1000_t16.json` | 471,760 | 2026-12-13 21:45:54 | `8B922A4E71EF8C8E5050FD58B89FD082B94BB3B3085E7CF402A45ABEB8EC153C` |
| `s2_1000_t16.log.json` | 636 | 2026-12-13 21:45:54 | `E72E142ACAEA4FD0AFB38D785F5AD6D4B9EDA36995DC137FEF1AF43F4B6A66F4` |
| `s2_50000_t2.json` | 60,489 | 2026-12-13 21:46:47 | `7901A42DA9DB830B3AA68CD880335D63C69EC6837C3D169A20C20040B5A6ED77` |
| `s2_50000_t2.log.json` | 637 | 2026-12-13 21:46:47 | `7F38C34661CFC168777D5800636FAC7F4833DBAF1466188A03CC40478DC2229D` |
| `s2_50000_t4.json` | 119,370 | 2026-12-13 21:47:09 | `9ED9D1D00D9CBC29C590E7D3A21A80C4FD087B777C99EF96BF2E6FE2CABAEC95` |
| `s2_50000_t4.log.json` | 637 | 2026-12-13 21:47:09 | `E5587C2275984B9B34B9744A0D2087B4DD163603DE785D94B866E0AE1D1786C6` |
| `s2_50000_t8.json` | 236,271 | 2026-12-13 21:47:45 | `1CC9DF6D78369AD3D38EA8D7C5BD3E93C2374B1F8E977299F37FA485E4FB71D9` |
| `s2_50000_t8.log.json` | 637 | 2026-12-13 21:47:45 | `A94BAF8342EE832430F7D750AEA9A0CC8F8387A84089812D31D2304DE47A5D99` |
| `s2_50000_t16.json` | 469,121 | 2026-12-13 21:48:48 | `DFFD0D9C3713D810381EA3CC0164B2DD8B371BEAD08C6C8B646A34AF61FD1786` |
| `s2_50000_t16.log.json` | 639 | 2026-12-13 21:48:48 | `9F0BB44DA7AC0536262B3C73735B1DC5002C18835F104CEFB847246A66D504F2` |
| `s2n_1000_t8.json` | 236,937 | 2026-12-13 21:46:29 | `3175261797276C88E3322EF5C76DC9BD655503D669FBCF6FAD3860FD07A0547F` |
| `s2n_1000_t8.log.json` | 638 | 2026-12-13 21:46:29 | `8D161D154EB5939857A470BA6604306387DF64EE80CD11BF3B6EC504C6BB3DB5` |
| `s2n_50000_t8.json` | 236,330 | 2026-12-13 21:49:44 | `955500CC9DAAF9E8A3ECDBB27FF54DF02B11B72E93ED76B60BF8E39A5B651801` |
| `s2n_50000_t8.log.json` | 639 | 2026-12-13 21:49:44 | `65C097BD40E4647297CE61B7A01D1CE7FBC0EA417A2F84DE9FDC53EE20B5FBAF` |

### 3.4 强杀轮次副本（`…\Temp\o10\results\kill_rounds\`）

| 文件（组） | 大小(B) | mtime | SHA256 |
|---|---|---|---|
| `kill_before_{1..7}.db`（7 个） | 11,493,376 | 2026-12-13 23:21:24–31 | 全部相同：`9E847DB3BFF73F403BC1C1C1E26D797B23B145AA2D42CF7D2E4B26FB3C185022` |
| `kill_during_{1..6}.db`（6 个） | 11,493,376 | 2026-12-13 23:21:32–37 | 全部相同：`9E847DB3BFF73F403BC1C1C1E26D797B23B145AA2D42CF7D2E4B26FB3C185022` |
| `kill_after_{1..7}.db`（7 个） | 14,176,256 | 2026-12-13 23:21:38–45 | **互不相同**（逐轮变化；详见下注） |
| `paperproof-20261213T134945221189Z-vo10.bak` | 11,493,376 | 2026-12-13 21:49:45 | `C27042471FA24FB46271DCE0BFDBA2A8DA8C99B5989FCAE3BE5B2BE6236488A6` |
| `paperproof-20261213T152036945962Z-vo10.bak` | 11,493,376 | 2026-12-13 23:20:37 | `C27042471FA24FB46271DCE0BFDBA2A8DA8C99B5989FCAE3BE5B2BE6236488A6` |
| `paperproof-20261213T152124103677Z-vo10.bak` | 11,493,376 | 2026-12-13 23:21:24 | `C27042471FA24FB46271DCE0BFDBA2A8DA8C99B5989FCAE3BE5B2BE6236488A6` |

> **注（【已确认事实】）**：`kill_before_*` 与 `kill_during_*` 共 13 个副本哈希**完全相同**，且与 3 个基线 `.bak` 的哈希不同——与“COMMIT 前/中被强杀 → 未提交行不落盘”的预期一致（13 轮均停在同一位点态）。`kill_after_*` 7 个互不相同（每轮提交 20,000 行后继续写入/时间戳变化所致）。**这些副本是“重新打开并检查之后”的文件，不是崩溃瞬间的现场镜像**，与 §6.F.4“每轮保留崩溃前数据库副本”的措辞不完全对应（见 §6 R-7）。
>
> `kill_after_*` 逐轮 SHA256：`04C8643864847595CB5729C9D165AE1CF0B5EB3B6CB7652F4683D14BAC218EBD`、`A3D204FB5A78A16D6BFDAD088012F147D0940DB94D6B18C8DBD2D9500F9EEB0A`、`737A9574728EC8C2863C66F96678DF8B49FC4B90354833E479652E653BD89140`、`DAE6FDC139CECEC5C7217D2C1E286CE63B9B5B76D885F1814A519CAFB4C2B73A`、`AFD7E7C76758FA6D2EDFDC8A8B56A79F0FD21113303A54B8516B5DF88E80BCAD`、`E606170C7C6559EA1C13F98C7E3BE19DAE27827323671E4E1CBEB8B6396DCF5B`、`FBD19F8893E0828F28DC9DCBE952EAB69653C39A0516F06AD5B118CDD58AA583`（按轮次 1→7）。

---

## 4. 与历史报告的关联关系

| 关联对象 | 关联方式 | 本轮复核结果 |
|---|---|---|
| [Addendum-01](file:///D:/PaperProof/docs/revisions/PaperProof_2.3_PDR_Addendum_01.md) §6.H“原始结果文件” | 文档记录目录 `<LOCAL_TEMP>/o10/results/` 与文件名前缀 `s1_*`、`s2_*`、`s2n_*`、`mp_*`、`rn_*`、`kill_50000.json` | **逐项对应，无缺无余**（25 个 JSON 全部有名可对） |
| [历史证据查找报告](file:///D:/PaperProof/docs/review/o10-historical-evidence-search-report-2026-12-19.md) §1/§3 | 该报告已记录脚本路径、大小、SHA256 与结果清单 | 两个核心脚本 SHA256 **逐位一致**；结果文件数量一致（25+25）；该报告“34/34 blob 一致”本轮抽查 2 个关键文件亦一致 |
| [H1–H7 统计口径核查表](file:///D:/PaperProof/docs/review/o10-h1-h7-criteria-check-2026-12-19.md) | 引用 `o10_runner.py` 断言实现行号 | 本轮定位一致（`_check_db` L122–L176、H4 比对 L668–L694 与 L729–L757、`_assert_isolated` L36–L45） |
| [场景编号映射草案](file:///D:/PaperProof/docs/review/o10-scenario-id-mapping-draft-2026-12-19.md) | 引用结果文件与新 ID 映射 | 抽查 3 条（`O10-RW-BAL50-P1` 无结果文件；`O10-RN-MULTIDOC` 无子命令；§6.H 无 S5/S7）**一致** |
| [场景矩阵草案](file:///D:/PaperProof/docs/review/o10-scenario-matrix-draft-2026-12-19.md) | 参数与检查 SQL 来源 | 本轮未逐条复核该草案（不在本轮范围），仅引用其作为“草案存在、未冻结”的事实 |
| [ADR-018](file:///D:/PaperProof/docs/decisions/ADR-018-o10-release-gate-hard-criteria.DRAFT.md) §7.2 A-3 / D-5 | “脚本不可得” | **已被本轮证据更新**（脚本已取得、仍未归档），建议见 [ADR-018 最终审阅报告](file:///D:/PaperProof/docs/review/adr-018-final-review-report-2026-12-19.md) F-A3 |
| `storage/backups/`（4 个 `.bak`） | §6.H 称“三个既有备份文件未变化” | 现为 4 个；第 4 个（`…v2301.bak`，188,416 B）为 2026-12-19 新增，非 O10 产物；**未据其推断任何 O10 结论** |

---

## 5. 历史脚本内容要点（只读静态阅读，未执行）

### 5.1 结构与隔离保护

| 项 | 位置 | 内容 |
|---|---|---|
| 真实库硬拦截 | `o10_runner.py` L36–L45 | `_assert_isolated`：解析 `--db`，命中 `config.DB_PATH` 或 `<ROOT>/data/paperproof.db` 即 `SystemExit` 拒绝执行 |
| 子命令 | L486–L533 | `build`、`scenario`、`multiprocess`、`renumber`、`kill`、`worker`；**无 `append` 子命令**（S7 无实现） |
| 建库 | L71–L119 | 先 `unlink` 旧库与侧车 → `db.connect` + `apply_schema` + `set_schema_version` → 每文档 1 项目、50 条 `references`（`seq=1..50`）；**不造 findings** |
| 场景执行 | L209–L353 | 预热 50/线程 → 3 轮正式；写负载 = `INSERT INTO projects`（L283–L290）；`synchronous` 可覆盖 |
| 多进程 | L577–L620 | 2 子进程 × 4 线程；子进程结果写 `mp_child_*.json` |
| 同文档重排 | L625–L790 | 先建“空档文档”（`seq=2,4,…,100`）作为测试夹具；预热与正式**不同文档**；每操作比对 `changed_count` 与审计行数 |
| 强杀 | L358–L480 | 子进程 `BEGIN IMMEDIATE` + 20,000 行 `INSERT INTO projects`；`before/during/after` 三种时点；重开连接后查 `integrity_check`/`foreign_key_check`/`renumber_guard`/`journal_mode`，并记录强杀后 WAL 是否存在 |
| 矩阵驱动 | `run_matrix.py` L43–L73 | 两档规模 × 线程 2/4/8/16 × `s1`(0.9)/`s2`(0.1) + `mp`(2×4) + `rn`(4 线程/20 ops) + `s2n`(NORMAL) + `kill_50000`(20,000 行, 7/6/7) |

### 5.2 断言实现位置（供 H1–H7 核查使用）

| 检查 | 位置 | 实现要点 |
|---|---|---|
| H1 重复编号 | L125–L130 | `WHERE deleted_at IS NULL AND seq_no IS NOT NULL GROUP BY document_id, seq_no HAVING COUNT(*)>1`（**与 §6.C 逐字一致**，§6.H 文字漏写过滤条件） |
| H2 不连续/NULL | L131–L140 | `WHERE deleted_at IS NULL GROUP BY document_id HAVING SUM(seq_no IS NULL)>0 OR MIN(seq_no)<>1 OR MAX(seq_no)<>COUNT(*) OR COUNT(DISTINCT seq_no)<>COUNT(*)` |
| H3 Guard | L144 | `SELECT COUNT(*) FROM renumber_guard` |
| H5 重复审计 | L145–L150 | `GROUP BY operation_id, reference_id, old_seq, new_seq HAVING COUNT(*)>1`（无 WHERE，全表） |
| H6/H7 | L151–L152 | `PRAGMA integrity_check`（`fetchone()[0]`，**只取首行**）；`PRAGMA foreign_key_check`（`fetchall()`） |
| H4 数量+归属 | L668–L694；L729–L757 | 每操作 `SELECT COUNT(*) … WHERE operation_id=?` vs `result["changed_count"]`；末态 `citation_sync`/`citation_sync_operation_id` 归属成功 operation 集合 |
| 额外检查（文档未列） | L141–L143；L153–L158 | `active_missing_document`（有效行 `document_id IS NULL`）；`refs_citation_synced_after_renumber` |
| 检查时点 | L567；L619；L782；L390–L480 | `_check_db` 在**场景/多进程/重排各自结束后各调用一次**；强杀**每轮**内联检查 |

### 5.3 关键行为差异（相对文档）

1. **时点：** §6.C 要求“每轮结束后（以及异常退出重启后）”检查；脚本实际是**每场景 3 轮全部结束后一次**（强杀每轮）。
2. **H4：** 脚本实现的是 §6.H 的“数量 + 归属”断言，不是 §6.C 的“存在性”断言；且唯一事实源是服务返回值。
3. **写负载：** `INSERT INTO projects`，不写 `references`；因此 S1–S4 的“写竞争”不落在参考文献行上。
4. **数据形态：** 每文档 1 项目、每文档 50 条；无 `findings`；与 §6.A/§6.G.3 的“5 项目×200 文献 + findings”“1 项目×50,000 + 10,000 findings”不一致。
5. **S5/S7/幂等：** 无“不同文档并发重排”子命令、无 append 子命令、无幂等重复提交场景；§6.H 只声明 S7 未执行，未声明 S5 未执行。
6. **可复现性：** `random.seed(20261213)` 固定，但标题/`stored_key`/`sha256` 使用 `uuid4()`；`_build_db` 中 `sample` 先在循环内生成再于 L112 整体重建（前一次生成被丢弃）。

### 5.4 数值抽样复核（【本轮实际检查结果】，只读解析 JSON）

| 文件 | 本轮读到 | §6.H 记录 | 结论 |
|---|---|---|---|
| `rn_1000.json` | `planned=240, success=240, audit_ops_checked=240, mismatched=[], sync_bad=0, target_sync_ok=true, check.ok=true`；P50 15.14 / P95 46.78 / max 563.99 ms | “S4 同文档重排 4 / 240 / 15.14 / 46.78 / 563.99” | **一致** |
| `rn_50000.json` | 同上计数；`mismatched=[]` | “60.86 / 826.89 / 5045.63” | 结构与 §6.H 表述一致（分位值本轮未逐项重算） |
| `s1_1000_t2.json` | `planned=1200, success=1200, rate=1.0, retries=0, sys_err=0, check.ok=true` | “S1 2 线程 1200 样本” | **一致** |
| `s2_1000_t8.json` | `planned=4800, success=4800, retries=0, check.ok=true` | “S2 8 线程 4800” | **一致** |
| `mp_1000.json` | `planned=2400, success=2400, check.ok=true` | “S3 多进程 2×4 2400” | **一致** |
| `s2n_1000_t8.json` | `planned=4800, success=4800, check.ok=true` | “S2 对照 NORMAL 8 线程 4800” | **一致** |
| `kill_50000.json` | 20 轮：`before` 7 轮、`during` 6 轮、`after` 7 轮；各轮 `atomic=true`、`integrity=ok`、`fk_violations=[]`、`guard_rows=0` | “强杀 20/20 原子；每轮 integrity ok、fk 空、guard=0” | **一致** |
| 所有抽样文件的 `check` 字段 | `duplicate_seq=0, bad_contiguous_docs=0, active_missing_document=0, guard_rows=0, duplicate_audit_groups=0, integrity="ok", fk_violations=[], refs_citation_synced_after_renumber=0` | §6.H“硬性正确性（所有场景、所有轮次一致）” | **一致**（仅证明“脚本判定为 0”，不证明检测力充分，见 H1–H7 报告） |

---

## 6. 未验证、缺口与风险

| # | 项 | 等级 | 说明 |
|---|---|---|---|
| R-1 | 脚本与结果仍位于临时目录 | **高** | 可被系统清理；未归档、未备份、无哈希清单。上一轮报告 U-1 已记录“脚本自身哈希清单未找到”。 |
| R-2 | 脚本哈希的“首次性” | 中 | 本轮哈希只能与上一轮记录比对；**无法证明**脚本自 2026-12-13 生成后未被改动（当时未生成清单）。 |
| R-3 | 结果 JSON 的完整原始输出 | 中 | `integrity_check` 只 `fetchone()` 取首行；若返回多行错误，其余行会丢失。 |
| R-4 | 强杀子进程退出码/信号 | 中 | `_kill_round` 只记录 `stderr_tail`、`marker_seen`、`kill_delay_ms`、`killed_rows`；子进程退出码未写入结果。 |
| R-5 | 真实库前后状态原始输出 | **高** | §6.H 首段“真实库在压测前后均为 0 行 / reset_guard=1 / integrity ok”**无留存输出**；`probe_real.py` 只打印到终端。只能按【历史执行记录】引用。 |
| R-6 | 历史脚本曾写入真实库 | 中 | 存在 `cleanup_real.py`（`BEGIN IMMEDIATE` + `DELETE FROM projects WHERE title LIKE 'o10f-smoke-%'`），与 Addendum-01 §7.1 E1 一致；该事实不得被表述为“O10 全程未写真实库”。 |
| R-7 | “崩溃前副本”语义 | 中 | `kill_*_*.db` 是重新打开并检查之后的副本，不是崩溃瞬间镜像；§6.F.4 的“崩溃前数据库副本”在历史上无独立产物。 |
| R-8 | 无 findings 数据 | 中 | §6.A/§6.G.3 的 `findings` 规模（200 / 10,000）在历史执行中不存在；任何引用“findings 相关结论”的表述都无据。 |
| R-9 | 无 S5 / S7 / 幂等场景 | **高** | 三项均无历史执行证据；“历史 O10 通过”不得覆盖这三项。 |
| R-10 | 脚本未执行、未复跑 | — | 本轮按要求只读，未运行脚本；脚本行为结论均来自静态阅读。 |
| R-11 | `baseline_de58486.zip` 未解包核对 | 低 | 本轮只对已解包的 `baseline\` 抽查 2 个 blob；zip 与解包目录的一致性依赖上一轮 34/34 比对。 |

---

## 7. 本轮禁止事项执行情况

| 禁止项 | 执行情况 |
|---|---|
| 修改/覆盖历史脚本与结果 | **未发生**（脚本与结果哈希与上一轮记录一致；本轮无写操作指向这些路径） |
| 执行历史脚本 / 压测 | **未发生**（无 `python` 调用，仅 `Select-String`/`Get-Content` 读取） |
| 打开任何数据库 | **未发生**（未执行 SQLite 连接；测试库仅取文件哈希/大小） |
| 触碰真实库与侧车 | **未发生**（真实库仅由开工时的目录列举得到元数据，后续未再读取） |
| 修改 Git 暂存区/历史 | **未发生**（仅 `git log`/`ls-files`/`hash-object`/`rev-parse` 只读命令） |
| 伪造历史脚本 | **未发生**（本报告不含任何自写脚本；未按历史报告重写脚本） |
