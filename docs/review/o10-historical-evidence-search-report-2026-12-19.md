# O10 历史脚本与证据查找报告（只读，2026-12-19）

- **性质：** 只读查找与取证。**本轮未执行任何 O10 压测/并发测试，未编写任何测试脚本，未修改代码、数据库、PDR、Addendum、既有 ADR；未执行 `git add/commit/reset`；未打开真实库（未执行 SQL、未触碰侧车内容，仅读取文件系统元数据与主文件 16 字节文件头）。**
- **查找时间：** 2026-12-19 18:48–19:00（Asia/Shanghai，UTC+08:00）。
- **仓库基线：** HEAD `de584861e51f7edd0ccba2cca9d66fb8fb2343c3`；index tree `fc5342ed8723fd965815e313ec8eab42936e3464`；`git status --porcelain`：暂存 44、未暂存 20、未跟踪 21（写入本报告前实测）。
- **证据分级：** 【已确认事实】= 本轮直接读取到并可复算；【历史执行记录】= 文档/结果文件自述、本轮未见独立旁证；【本轮实际检查结果】= 本轮命令输出；【推断】= 由多条事实推出但无直接证据；【未验证】；【待决策】。
- **关联交付：** [场景编号映射草案](computer:///D:/PaperProof/docs/review/o10-scenario-id-mapping-draft-2026-12-19.md)、[新场景矩阵草案](computer:///D:/PaperProof/docs/review/o10-scenario-matrix-draft-2026-12-19.md)、[H1–H7 统计口径核查表](computer:///D:/PaperProof/docs/review/o10-h1-h7-criteria-check-2026-12-19.md)。

---

## 1. 结论摘要

1. **【已确认事实】历史 O10 执行脚本已找到，且不在版本库内：** `C:\Users\Lenovo\AppData\Local\Temp\o10_runner.py`（33,551 B，mtime 2026-12-13T23:21:10，SHA256 `776EBE78…41AE`）。该脚本内含全部断言 SQL，可替代此前“脚本不可得”的状态（ADR-018 §7.2 A-3 的“脚本不可得”结论需更新为“脚本已取得，位于临时目录，未入版本库”）。
2. **【已确认事实】历史原始结果已找到：** `<LOCAL_TEMP>\o10\results\`（25 个结果 JSON + 25 个 `.log.json` 执行记录 + `kill_rounds\` 内 20 个轮次数据库副本与 3 个基线 `.bak`），与 Addendum-01 §6.H“原始结果文件：`<LOCAL_TEMP>/o10/results/`”的记录位置一致。
3. **【已确认事实】“脚本—报告—候选代码版本”三者关联成立（效力限于 `de58486`）：**
   - 报告侧：Addendum-01 §6.H 记录的目录、文件名前缀（`s1_*`、`s2_*`、`s2n_*`、`mp_*`、`rn_*`、`kill_50000.json`）与实际文件逐一对应；
   - 执行侧：`run_matrix.py` 内写死 `PP_ROOT = <LOCAL_TEMP>\o10\baseline`、`RUNNER = <LOCAL_TEMP>\o10_runner.py`、`PY = d:\PaperProof\.venv\Scripts\python.exe`；
   - 代码侧：`<LOCAL_TEMP>\o10\baseline\` 导出副本共 34 个受版本控制文件，逐个 `git hash-object` 与 `git ls-tree -r de58486` 比对 **34/34 一致、无多余、无缺失**；
   - 数值侧：结果 JSON 的分位值与成功率**逐项复现** §6.H 两张性能表（见 §5 抽样对照），非事后重写可复现的程度。
4. **【已确认事实】历史脚本的实际断言与 §6.H 文字描述存在实质差异**（不止 ADR-018 已记录的 4 项）：H1 过滤条件实际存在、H2 空文档不计失败、H3/H6/H7 时点为“每场景结束”、写负载语义为 `INSERT INTO projects`、**无 findings 数据、无 S5 不同文档重排、无 S7 并发追加、无幂等重复提交场景**。详见 §6 与 [H1–H7 核查表](computer:///D:/PaperProof/docs/review/o10-h1-h7-criteria-check-2026-12-19.md)。
5. **【已确认事实】历史执行过程中曾写入真实库：** 临时目录存在 `cleanup_real.py`（对 `d:\PaperProof\data\paperproof.db` 执行 `DELETE FROM projects WHERE title LIKE 'o10f-smoke-%'`），`probe_real.py` 会打开真实库；真实库主文件 mtime = 2026-12-13T21:39:36，晚于 `cleanup_real.py` 的 mtime 21:39:21。与 Addendum-01 §7.1 E1“本轮之前的测试曾写入真实库”一致。【推断】真实库最后一次写入由该清理脚本造成（时间顺序与脚本内容相符，但无该脚本执行输出的留存文件，故为推断）。
6. **【未验证】§6.H 首段“真实库在压测前后均为 0 行 / `reset_guard=1` / `integrity_check=ok`”无原始输出留存**：`probe_real.py` 只 `print` 到终端，`<LOCAL_TEMP>\o10\` 下无对应输出文件，PowerShell 历史文件亦无相关记录（见 §3.4）。该结论**只能按“历史执行记录”引用，不能按“已复现证据”引用**。
7. **【已确认事实】未找到的项：** 仓库内（含 Git 全历史、被 `.gitignore` 覆盖目录）**不存在**任何 O10 脚本、结果或报告文件；`git log --all` 仅 1 个提交、无删除文件、无其它分支/标签/stash。O10 从未进入版本库。

---

## 2. 查找范围、方法与结果（逐项）

| # | 搜索范围 | 命令/方法 | 时间 | 结果 | 退出码 |
|---|---|---|---|---|---|
| B-1 | `<LOCAL_TEMP>\o10\`（`$env:TEMP` = `C:\Users\Lenovo\AppData\Local\Temp`） | `Get-ChildItem`（递归列举，仅列元数据） | 18:48–18:49 | **命中**：1 个脚本 + 1 个驱动 + 6 个工具脚本 + 结果目录 + 1000/50000 两个测试库 | 0 |
| B-2 | `$env:TEMP` 根目录（按名过滤 `o10|paper|bench|stress|perf|press`） | `Get-ChildItem -Force` + 名称正则 | 18:48 | **命中**：`o10_runner.py`（33,551 B）、目录 `o10\`、目录 `pp_o10b\` | 0 |
| B-3 | `$env:TEMP` 根目录全部文件（mtime 限于 2026-12-13） | `Get-ChildItem -File` + 时间过滤 | 18:57 | 命中同日其它工具脚本（`pp_backup_verify.py`、`pp_verify_state.py`、`pp_inspect.py`、`pp_g1_plan*.py`、`pp_debug_citation.py`、`pp_make_2300_copy.py`），**均非 O10 压测脚本** | 0 |
| B-4 | 相邻临时目录（`pp_matrix`、`pp_matrix_real`、`pp_ro_test`、`pp_batchA`、`pp_id*`、`pp_probe*`、`pp_mig`、`pp_restore_*`、`pp_o10b`） | `Get-ChildItem` 列举 | 18:57–18:58 | 均为**其它会话/其它任务**（2026-12-16 与 2026-12-19）的产物：`pp_o10b` 是 2026-12-19 的 `VACUUM INTO` 备份验证；`pp_matrix*` 是 pytest 探测；`pp_batchA` 是身份/备份一致性批处理。**无 O10 压测场景参数或报告** | 0 |
| B-5 | Git 历史（全部 refs、已删除文件、stash） | `git log --all --oneline --decorate`；`git log --all --diff-filter=D --name-only`；`git for-each-ref`；`git stash list` | 18:48 | 仅 `de58486`（master）1 个提交；**删除文件 0 条**；无其它分支/标签；stash 为空 | 0 |
| B-6 | 被 `.gitignore` 覆盖目录 | 读 `.gitignore` + 列举 `data/`、`storage/backups/`、`.pytest_cache/`、`.venv/` | 18:57 | `.gitignore` 覆盖 `.venv/`、`*.db(-wal/-shm)`、`data/cache/`、`storage/{uploads,attachments,reports,audit,backups}/`、`*.log`、`*.tmp`；`storage/backups/` 现有 **4** 个 `.bak`（§6.H 记录时为 3 个，见 §7）；`data/` 无脚本 | 0 |
| B-7 | 项目文档中提到的脚本路径 | `Select-String -Pattern "o10"` 覆盖 `*.md`（根目录 + `docs/**`）及 `scripts/*.py`、`tests/*.py` | 18:53 | 文档命中：ADR-018（37 处）、Addendum-01（9 处）、review 文档 4 份、ADR-011/015/017、TEST_PLAN、OPEN_ISSUES；**`scripts/`、`tests/` 内 0 命中**（仓库内无 O10 脚本） | 0 |
| B-8 | 终端历史 | 读 `%APPDATA%\Microsoft\Windows\PowerShell\PSReadLine\ConsoleHost_history.txt` | 18:53 | 文件存在但仅 428 B，`o10` 命中 **0**（该历史非 O10 执行所用宿主；O10 命令经 `subprocess` 调用，本不会进历史） | 0 |
| B-9 | 结果 JSON 的字段与数值 | `.venv` Python 只读解析 25 个结果 JSON 与 25 个 `.log.json` | 18:55 | 全部可解析；log 中 `rc` 全为 0；数值与 §6.H 表一致（§5） | 0 |
| B-10 | 日志目录内含 `reset_guard` 的真实库前后快照 | `Select-String` 于 `<LOCAL_TEMP>\o10\**\*.json|*.py` | 18:58 | 仅脚本源码命中，**无真实库状态输出文件** | 0 |

**失败处理记录：** B-1 首次递归列举在默认超时内未返回（目录含 20 个 14 MB 级数据库），改为“先列顶层、再分目录列举、哈希与哈希分别批量执行”后完成；未改变只读性质。

---

## 3. 找到的文件清单

### 3.1 脚本与驱动（核心）

| 文件名 | 绝对路径 | 大小 | mtime | SHA256 | 主要内容 | 关联报告 |
|---|---|---|---|---|---|---|
| `o10_runner.py` | `C:\Users\Lenovo\AppData\Local\Temp\o10_runner.py` | 33,551 | 2026-12-13T23:21:10 | `776EBE78F57B2DA90E5A338AC70E483B9A463D131D912A59CB0D20839CB141AE` | 压测器本体：子命令 `build/scenario/multiprocess/renumber/kill/worker`；含 H1/H2/H3/H5/H6/H7 断言 SQL、`changed_count` 对比、真实库路径硬拦截 | Addendum-01 §6.B–§6.H |
| `run_matrix.py` | `…\Temp\o10\run_matrix.py` | 3,167 | 2026-12-13T21:43:32 | `7310C611CFBCAFD91407CBFD9D6675448C0A3FB2B9DC90D027087436620A8283` | 正式矩阵驱动：写死 `PY`、`RUNNER`、`PP_ROOT=…\o10\baseline`；两档规模 × 2/4/8/16 线程 × S1/S2 + 多进程 + 同文档重排 + NORMAL 对照 + 20 轮强杀；逐项写 `.log.json`（含 `rc`） | §6.E、§6.G.3、§6.H |
| `summarize.py` | `…\Temp\o10\summarize.py` | 2,894 | 2026-12-13T23:19:19 | `1C328F50A1EFD50A55EEA6EE87A512A0F11D25736F8375C627D84D4A31201859` | 结果聚合脚本（§6.H 数字的来源逻辑） | §6.H 两张表 |
| `env_snapshot.py` | `…\Temp\o10\env_snapshot.py` | 1,594 | 2026-12-13T21:43:14 | `9E00F22A67C1AE529C9503B924B99DE1E0F1477808B9F87AECAE10BC07A84126` | 采集平台/Python/SQLite/PRAGMA；**打开对象为 `o10_1000.db`，不是真实库** | §6.A、§6.H“环境” |
| `probe_real.py` | `…\Temp\o10\probe_real.py` | 554 | 2026-12-13T21:38:57 | `F2C98626B5A560F600AB11B61A93AF6272C6061DC73E48E37979EFB7DBE3CE34` | **打开真实库** `d:\PaperProof\data\paperproof.db` 只读查询 `integrity_check`/`user_version`/`projects`/`o10%`、`probe%` 行 | §6.H“真实库未被压测指向” |
| `cleanup_real.py` | `…\Temp\o10\cleanup_real.py` | 1,074 | 2026-12-13T21:39:21 | `07C929FA73E828D00F58ABF89A591F98EB87E5BE8F0A9194B0894AEB8C319C9A` | **写真实库**：`BEGIN IMMEDIATE` + `DELETE FROM projects WHERE title LIKE 'o10f-smoke-%'`，前后统计 14 张表行数 | Addendum-01 §7.1 E1 |
| `probe_audit.py` | `…\Temp\o10\probe_audit.py` | 626 | 2026-12-13T21:42:13 | `68C78E8AA67BF4D8E411316EC7FDBC388C0F271FD931A4C2F9955DF55224FFCD` | 查 `o10_1000.db` 的审计行/operation/文档/引用计数 | §6.H“重排审计非空” |

### 3.2 结果文件（`…\Temp\o10\results\`，25 个 + 25 个 `.log.json`）

```
SHA256                                                             size    mtime                name
FADC94960396CD38B56114F556778A94F964769FFF8C8BD24ABF758523AD3A09    142  2026-12-13T21:44:11  build_1000.log.json
FE3BC67EABD8AACA3FBF65FBBB8E0D12281F48FAB5305DE84AD2D0931B692EDA    146  2026-12-13T21:46:32  build_50000.log.json
BE2F21B31EBD711886B49AE7E296A145899A40AE874D14DF4E9AA1DCDCA63FE6  12369  2026-12-13T23:21:45  kill_50000.json
CA42721F55D671BDFD24A722B96B95B7AB3771F4999CB6216883B714888A0862   4577  2026-12-13T21:50:06  kill_50000.log.json
7AE439A3E3B680830DBA447DC2C3D6E17924E9DA19CFA553F4492E774179A240  61886  2026-12-13T21:46:01  mp_1000.json
1D0564E58B4116CBB14B3585CD4BCF46B6B4D585DE46926CCFD0BBE8BC4162A3    436  2026-12-13T21:46:01  mp_1000.log.json
146E6B4DBCE8D947E441519F071C1A1041269022ED25376A989CDED662F03C85  59185  2026-12-13T21:48:58  mp_50000.json
DB9817B84A4188C23FB0DF6B679321C80655EF66A00BC7C1FEF18BF1A342DBA2    437  2026-12-13T21:48:58  mp_50000.log.json
F3A76FFF778299B3130574CDC31FBA0B31A4AF2B260CFEA0F55F46B617E1B7DC  59705  2026-12-13T21:48:57  mp_child_0.json
7843B8E126A6D9C90457284482C85957352B1651B5782B65EAAAE8580AB0390D  59631  2026-12-13T21:48:57  mp_child_1.json
924D282D1C7BC3A4E79942B6EE1E616DF76823FE95239B45B03064BF3C304D50    972  2026-12-13T21:46:07  rn_1000.json
C7E8316E12AD952AD9DB86FAA22D802BBD9DCB6D6BA96C8C39EC4A60CB365BE9    702  2026-12-13T21:46:07  rn_1000.log.json
6F223CFAC90ECFE8CD401DE3FCFA3192E3DF12355A16A699F4C62C00F5F9227D    974  2026-12-13T21:49:25  rn_50000.json
72A8F2C890AA39AFEEB0C4B6FCE06BA50BB84E7B67EF6F47AAD3CB6DFA41EE4E    702  2026-12-13T21:49:25  rn_50000.log.json
B2C753A325541C21018C2E34D90ADEE6591E97EC31C567498A195365989F3AB7 503010  2026-12-13T21:45:11  s1_1000_t16.json
BD7C8D6A9D56285FDE5A42579D3DF30C6CD55321AA8BE74DEB3181BD514C963F    637  2026-12-13T21:45:11  s1_1000_t16.log.json
05248A297403111A91E250A69717E3C6CEB24EE6A02BF4AC49953FE9B2B315E0  64554  2026-12-13T21:44:13  s1_1000_t2.json
9DE0E8C799794ACAB459AD956E3F279AD264CF46484A84F24CE72AAF03722923    636  2026-12-13T21:44:13  s1_1000_t2.log.json
00BAD34B1DEFCD51EEC61398CD92176D2DBC2FF1C7CC0CBACCAF5C0526B2FB16 127278  2026-12-13T21:44:25  s1_1000_t4.json
96E3C4C6BF6F8A5DBFE61F1345F9A21433717AB4A8E557F7CCA329FA30B12E70    637  2026-12-13T21:44:25  s1_1000_t4.log.json
5AB6E12D4643FCBE62067A63D02A17463455F2E17D0D6B87858FF65D0994FA8A 253240  2026-12-13T21:44:44  s1_1000_t8.json
896D53321C05DC774646FFD0779ACF56CF0B115CDEC6032624A72B8D8689BAFC    637  2026-12-13T21:44:44  s1_1000_t8.log.json
CAAD1B8729383ED3295122BB9389952D33B5D37AFF29E52322E976EDBE8F61DA 467564  2026-12-13T21:48:10  s1_50000_t16.json
439D2BB2DE43FEA8E1271E18949F0E7731658CC6265A85C4F81B812A5F58D215    640  2026-12-13T21:48:11  s1_50000_t16.log.json
4211606BAD27A07A5AC6E0E1FA8521DFE39CC4A9F5002788A1C001655E9E4F79  59199  2026-12-13T21:46:37  s1_50000_t2.json
A073AA2A65516F3303899C956DD1D766C6FCEBF773E53CC261BFE538DCE1329C    637  2026-12-13T21:46:38  s1_50000_t2.log.json
8182FE907B30EB31995A58C4A458B37E21F61EA36B8C4ACD6E646FE11E201B54 116967  2026-12-13T21:46:54  s1_50000_t4.json
9EB8C62A779C615C2FE50DC9149E3B7EA0D8BE1AA66469CCD2102D3AA748FD53    636  2026-12-13T21:46:54  s1_50000_t4.log.json
EED8DF64735F0A0F80DB54DAF5DDDDB6A92CDC63C8380CE9505BDBC32690B06D 238706  2026-12-13T21:47:20  s1_50000_t8.json
BE4719E1D4073E2927B9695C3DB3BF7514A774C81CAACB89C40FBF52E780AFD8    636  2026-12-13T21:47:20  s1_50000_t8.log.json
8B922A4E71EF8C8E5050FD58B89FD082B94BB3B3085E7CF402A45ABEB8EC153C 471760  2026-12-13T21:45:54  s2_1000_t16.json
E72E142ACAEA4FD0AFB38D785F5AD6D4B9EDA36995DC137FEF1AF43F4B6A66F4    636  2026-12-13T21:45:54  s2_1000_t16.log.json
D23146CFD9E708061DEC82DDB826F151F8406B3B71DB579C63C229F950751AEE  60925  2026-12-13T21:44:22  s2_1000_t2.json
7020C3FE402629F5C7378E827F54528DDD4DAE068A2B5F9716FDF579F56278AD    635  2026-12-13T21:44:22  s2_1000_t2.log.json
1656EDEF762D4B045DECE0FC9E028199DF3753A3D3A4709F61AFA33DC829899E 120306  2026-12-13T21:44:40  s2_1000_t4.json
5CBDDBC2530C00C47B7BECF44902B509463349A9F551AB34EFACDBA87646089D    636  2026-12-13T21:44:40  s2_1000_t4.log.json
4443206FF7A259310AC3A1894C2466580BCD4C55C042CF4A0712DFBB0D415BC3 238426  2026-12-13T21:45:05  s2_1000_t8.json
365FB6549C57100ACA3CBEA8FFF1F175EC052ABF48720FC48DCB2DDF86430EF9    636  2026-12-13T21:45:05  s2_1000_t8.log.json
DFFD0D9C3713D810381EA3CC0164B2DD8B371BEAD08C6C8B646A34AF61FD1786 469121  2026-12-13T21:48:48  s2_50000_t16.json
9F0BB44DA7AC0536262B3C73735B1DC5002C18835F104CEFB847246A66D504F2    639  2026-12-13T21:48:48  s2_50000_t16.log.json
7901A42DA9DB830B3AA68CD880335D63C69EC6837C3D169A20C20040B5A6ED77  60489  2026-12-13T21:46:47  s2_50000_t2.json
7F38C34661CFC168777D5800636FAC7F4833DBAF1466188A03CC40478DC2229D    637  2026-12-13T21:46:47  s2_50000_t2.log.json
9ED9D1D00D9CBC29C590E7D3A21A80C4FD087B777C99EF96BF2E6FE2CABAEC95 119370  2026-12-13T21:47:09  s2_50000_t4.json
E5587C2275984B9B34B9744A0D2087B4DD163603DE785D94B866E0AE1D1786C6    637  2026-12-13T21:47:09  s2_50000_t4.log.json
1CC9DF6D78369AD3D38EA8D7C5BD3E93C2374B1F8E977299F37FA485E4FB71D9 236271  2026-12-13T21:47:45  s2_50000_t8.json
A94BAF8342EE832430F7D750AEA9A0CC8F8387A84089812D31D2304DE47A5D99    637  2026-12-13T21:47:45  s2_50000_t8.log.json
3175261797276C88E3322EF5C76DC9BD655503D669FBCF6FAD3860FD07A0547F 236937  2026-12-13T21:46:29  s2n_1000_t8.json
8D161D154EB5939857A470BA6604306387DF64EE80CD11BF3B6EC504C6BB3DB5    638  2026-12-13T21:46:29  s2n_1000_t8.log.json
955500CC9DAAF9E8A3ECDBB27FF54DF02B11B72E93ED76B60BF8E39A5B651801 236330  2026-12-13T21:49:44  s2n_50000_t8.json
65C097BD40E4647297CE61B7A01D1CE7FBC0EA417A2F84DE9FDC53EE20B5FBAF    639  2026-12-13T21:49:44  s2n_50000_t8.log.json
```

**每文件内容要点：**

- `s1_*` / `s2_*` / `s2n_*`：`scenario` 子命令输出，键含 `label/threads/ops_per_thread/warmup_per_thread/read_ratio/rounds/planned/success/writes_success/business_rejected/system_errors/first_attempt_success/retries/errors/latencies_ms/failed_latencies_ms/rounds_detail/latency/failed_latency/raw_latencies_ms/raw_failed_latencies_ms/success_rate/first_attempt_rate/check/synchronous`；`s2n` 另含 `"synchronous": "NORMAL"`。
- `mp_*.json`：父进程合并结果（`procs/threads/children/merged latency`）；`mp_child_{0,1}.json` 为两个子进程各自的原始样本。
- `rn_*.json`：同文档并发重排结果，含 `warmup_document_id/target_document_id/warmup_attempts/warmup_success/business_rejected_guard_conflict/audit_ops_checked/audit_ops_mismatched/audit_rows_mismatch_events/citation_sync_bad/target_sync_ok/ok`。
- `kill_50000.json`：20 轮强杀汇总，`by_mode = {before:{7,ok7,zero7}, during:{6,ok6,zero6}, after:{7,ok7,full7}}`，`all_ok=true`；每轮含 `marker_seen/kill_delay_ms/commit_completed_before_kill/commit_ms_reported_by_child/killed_rows/allowed/atomic/integrity/fk_violations/guard_rows/journal_mode_after_reopen/wal_file_present_after_kill/wal_size_after_kill/stderr_tail`。
- `*.log.json`：`run_matrix.py` 的 `run()` 写入的执行记录，字段 `name/rc/elapsed_s/stdout_tail/stderr_tail`；**本轮实测 25 个文件 `rc` 全为 0**，`stderr_tail` 全为空串。

### 3.3 测试库副本与元数据

| 文件 | 大小 | mtime | SHA256 | 说明 |
|---|---|---|---|---|
| `o10_1000.db` | 3,780,608 | 21:46:29 | `8FC130C7D35823C06323E69A4AE6F35B74D0A05A6CB85BB60763A10D7630490E` | 1,000 文献测试库（20 文档 × 50，20 个项目） |
| `o10_1000.db.meta.json` | 297 | 21:44:11 | `966B4A7411E3DD2654D8604C9310CDCD2898B6E16440689B01F9EC805F70FC44` | 采样映射（20 组 `(document_id, seq)`），随机种子 `20261213` 由脚本内固定 |
| `o10_50000.db` | 11,780,096 | 21:49:44 | `EA916ADB7F928D0910BA0121D77CC04351DE77EE36E84D272E83398C07542B06` | 50,000 文献测试库（1,000 文档 × 50，1,000 个项目） |
| `o10_50000.db.meta.json` | 10,836 | 21:46:32 | `747D592D23AE010A54B544951BBB143573DA165E06BDA9FB74DFD4A076CBEFC2` | 同上（1,000 组） |
| `baseline_de58486.zip` | 139,305 | 21:36:20 | `CF8CB0E0801E62EB7912955D09AE7AAAF4EF546AB8D2BFB8F53504991A863DB2` | `git archive` 导出副本压缩包（命名即候选提交号） |
| `baseline\`（目录，34 个受控文件） | — | 21:27:06（源文件） | 逐文件 `git hash-object` **34/34 = `de58486` 树** | 压测实际导入路径（`PP_ROOT`） |
| `baseline\data\paperproof.db` | 4,096 | 21:36:58 | `E3BA06536F7DBBA337DEE3C1C5F01B43660CE276ABB54C5CEE2D5DEFC5B970AA` | 文件头 `53 51 4C 69 74 65 20 66 6F 72 6D 61 74 20 33 00` = **空 SQLite 库**；非版本控制文件（导出副本内被运行时创建）。【推断】某次连接使用了副本默认路径 `config.DB_PATH`（随 `PP_ROOT` 解析到副本内），未指向真实库 |
| `env_snapshot.json` | 595 | 21:44:10 | `40890A156D204031ABAEEC995214170B4B67F98A93DA712A9271C0D40FE23E94` | 平台 `Windows-10-10.0.26300-SP0`、Python 3.11.9、SQLite 3.45.1、`cpu_count 24`；连接 PRAGMA `journal_mode=wal / synchronous=2 / busy_timeout=5000 / foreign_keys=1 / user_version=2301` |
| `probe16.json` | 40,633 | 21:43:53 | `C1D5F4CEA5F36CAB2A7B17F2D7F93AD95CD1F4432043D93D185C496D24F57F71` | 试探性单轮：16 线程 / 50 ops / warmup 5 / 读占比 0.1 / 1 轮 / planned 800 |
| `smoke_s1.json` | 3,280 | 21:40:59 | `C6A45D064F5DBCBF19D6966C6DD682EBCE46779235AE7BFD12AC55CB70D556AF` | 冒烟：2 线程 / 20 ops / warmup 10 / 读占比 0.9 / 1 轮 / label `smoke`；字段名 `business_rejected`（旧版脚本命名） |
| `smoke_rn.json` | 965 | 21:41:14 | `1F58948805EBFA943F30AF87845200AE1E17EFFF77D2B6397177B555A2044838` | 冒烟重排：2 线程 / 5 ops / 1 轮 |
| `smoke_kill.json` | 2,115 | 21:42:01 | `F4CEAD0908EA340887E13F15FE366431A235EA76D38DD32BA3C5426821BA3619` | 冒烟强杀：3 轮 × 2,000 行，`all_ok=true` |

### 3.4 强杀轮次数据库副本

`…\Temp\o10\kill_rounds\`（4 个，冒烟）与 `…\Temp\o10\results\kill_rounds\`（23 个，正式）：

```
E80589457299301CBC813DB13940E93EF164C696983622B0C9478D606ABD43EB   655360  kill_rounds\kill_after_1.db
353F3DD417D79220DE9B94D64FE4FD601C93251BC5D8F8E4E32BC5D29B1C4AED   385024  kill_rounds\kill_before_1.db
DB77FFBAA1CA4E439830372FDB83AD5AF97316294651039352A486C493C538DD   659456  kill_rounds\kill_during_1.db
97EAEE51EF440D80FA78B7C16460A3C0C254DCFA8DE2E1FE00886AEB084FD019   385024  kill_rounds\paperproof-20261213T134158512990Z-vo10.bak
04C8643864847595CB5729C9D165AE1CF0B5EB3B6CB7652F4683D14BAC218EBD 14176256  results\kill_rounds\kill_after_{1..7}.db（7 个，大小相同；哈希 04C8…/A3D2…/737A…/DAE6…/AFD7…/E606…/FBD1…）
9E847DB3BFF73F403BC1C1C1E26D797B23B145AA2D42CF7D2E4B26FB3C185022 11493376  results\kill_rounds\kill_before_{1..7}.db 与 kill_during_{1..6}.db（13 个，同一哈希 = 未提交状态相同）
C27042471FA24FB46271DCE0BFDBA2A8DA8C99B5989FCAE3BE5B2BE6236488A6 11493376  results\kill_rounds\paperproof-20261213T134945221189Z-vo10.bak
C27042471FA24FB46271DCE0BFDBA2A8DA8C99B5989FCAE3BE5B2BE6236488A6 11493376  results\kill_rounds\paperproof-20261213T152036945962Z-vo10.bak
C27042471FA24FB46271DCE0BFDBA2A8DA8C99B5989FCAE3BE5B2BE6236488A6 11493376  results\kill_rounds\paperproof-20261213T152124103677Z-vo10.bak
```

【已确认事实】13 个“COMMIT 前 / COMMIT 中”被杀轮次的数据库文件字节完全相同（同一 `9E84…` 哈希），且与干净基线 `.bak` 内容不同 → 与 §6.H“COMMIT 前 7/7 为 0 行、COMMIT 中 6/6 为 0 行”自洽（同一起点、无部分提交落盘）。

---

## 4. “脚本—报告—候选代码版本”关联证据

| 证据类型 | 内容 | 强度 |
|---|---|---|
| E-1 路径一致 | §6.H 写“原始结果文件：`<LOCAL_TEMP>/o10/results/`（`s1_*`、`s2_*`、`s2n_*`、`mp_*`、`rn_*`、`kill_50000.json`）”；实际目录内文件名前缀逐一吻合 | 强（命名+目录+时间窗共同锁定） |
| E-2 时间一致 | §6.H 记“2026-12-13 执行”；全部结果文件 mtime ∈ 21:44–23:21；`env_snapshot.json` 21:44:10 早于首个场景结果 | 强 |
| E-3 代码一致 | `baseline\` 34 文件 `git hash-object` = `de58486` 树 34/34（本报告 §3.3）；`run_matrix.py` 的 `PP_ROOT` 指向该目录；`o10_runner.py` 从 `PP_ROOT` 导入 `database.db`、`config`、`services.reference_service` | 强 |
| E-4 参数一致 | `run_matrix.py` 的规模/线程/ops/轮次/读写比与 §6.H“规模与场景”逐项一致（§5） | 强 |
| E-5 数值一致 | 结果 JSON 的 `planned/success/p50/p95/max` 与 §6.H 两张表逐格一致（§5 抽样 13 组、逐格全等） | 强 |
| E-6 脚本自身标识 | `env_snapshot.json` 记录了 Python/SQLite/PRAGMA 与 §6.H“环境”一致；`o10_1000.db.meta.json` 记录 `refs=1000, documents=20` 与脚本 `refs//50` 逻辑一致 | 中（无脚本 SHA256 清单文件） |
| E-7 缺失项 | ① 无脚本自身的哈希/版本清单文件；② 无真实库前后状态输出；③ 无 `S5`（不同文档重排）与 `S7`（并发追加）任何结果文件；④ 无 findings 规模数据 | — |

**结论：** 对 `de58486` 而言，“脚本—结果—候选代码版本”关联**已证实**；但该证明的效力**仅限 `de58486`**（Addendum-01 §6.H、ADR-018 §3.2 已作同一限制）。**不得**据此声称当前候选（工作区，`user_version=2302`）的 O10 可复现或已通过。

---

## 5. 数值抽样复核（本节为【本轮实际检查结果】）

方法：`.venv` Python 只读解析 JSON（命令示例：`python -c "json.loads(...)"`，退出码 0，18:55），与 Addendum-01 §6.H 表逐格比对；下表 13 组为抽样，其余 12 个结果文件按同一方法核对成功率/重试/错误计数。

| 文件 | planned | p50 | p95 | max | §6.H 对应格 | 一致 |
|---|---|---|---|---|---|---|
| `s1_1000_t2.json` | 1200 | 0.0261 | 12.3217 | 46.0295 | 0.03 / 12.32 / 46.03 | 是 |
| `s1_1000_t16.json` | 9600 | 0.0326 | 42.7357 | 833.1303 | 0.03 / 42.74 / 833.13 | 是 |
| `s2_1000_t8.json` | 4800 | 16.9682 | 48.6311 | 2615.4919 | 16.97 / 48.63 / 2615.49 | 是 |
| `s2_1000_t16.json` | 9600 | 33.7535 | 120.4336 | 3702.5873 | 33.75 / 120.43 / 3702.59 | 是 |
| `mp_1000.json` | 2400 | 0.2292 | 39.9118 | 674.0632 | 0.23 / 39.91 / 674.06 | 是 |
| `rn_1000.json` | 240 | 15.1437 | 46.7751 | 563.9878 | 15.14 / 46.78 / 563.99 | 是 |
| `s2n_1000_t8.json` | 4800 | 27.8294 | 65.6720 | 217.8346 | 27.83 / 65.67 / 217.83 | 是 |
| `s1_50000_t2.json` | 1200 | 6.0607 | 12.9239 | 51.3978 | 6.06 / 12.92 / 51.40 | 是 |
| `s1_50000_t16.json` | 9600 | 37.6765 | 43.1346 | 83.7311 | 37.68 / 43.13 / 83.73 | 是 |
| `s2_50000_t16.json` | 9600 | 29.9607 | 89.0210 | 3591.8325 | 29.96 / 89.02 / 3591.83 | 是 |
| `mp_50000.json` | 2400 | 8.0406 | 44.2068 | 873.5877 | 8.04 / 44.21 / 873.59 | 是 |
| `rn_50000.json` | 240 | 60.8612 | 826.8944 | 5045.6343 | 60.86 / 826.89 / 5045.63 | 是 |
| `s2n_50000_t8.json` | 4800 | 17.4434 | 63.2171 | 774.7455 | 17.44 / 63.22 / 774.75 | 是 |
| 全部 25 个结果 | — | — | — | — | `success_rate = 1.0`、`retries = 0`、`system_errors = 0` | 是 |
| 全部 25 个 `.log.json` | — | — | — | — | 退出码 `rc = 0`、`stderr_tail = ""` | 是 |
| `kill_50000.json` | 20 轮 | — | — | — | `before 7/7` 0 行、`during 6/6` 0 行、`after 7/7` 20,000 行、每轮 `integrity=ok`、`fk=[]`、`guard=0`、`journal_mode=wal` | 是 |
| `rn_50000.json` / `rn_1000.json` | 240 | — | — | — | `audit_ops_mismatched=[]`、`guard_conflict=0`、`target_sync_ok=true`、`ok=true` | 是 |

**未能在结果文件中直接复核的 §6.H 断言：**

- “1,000 档与 50,000 档各含 2 次真正产生变更的重排（各 50 行 `reference_number_changes`）”——结果 JSON 只存 `audit_ops_checked=240` 与不匹配清单（空），**未存每 operation 的期望/实际行数**；结论可从脚本逻辑推出（预热文档与正式文档各首次重排产生 50 条变更，其余为幂等 0 变更）→ 列为【推断】，**未直接验证**。
- “真实库压测前后 0 行 / `reset_guard=1` / `integrity_check=ok` / `foreign_key_check` 空 / `user_version=2301`”“`storage/backups/` 三个既有备份未变化”——无留存输出文件 → 【未验证】。

---

## 6. 历史脚本实际行为与本轮新增的关键事实（供矩阵/口径起草使用）

以下均为【本轮实际检查结果】（源码静态阅读，未执行）。

1. **H1 断言含过滤条件**：`_check_db` 用 `WHERE deleted_at IS NULL AND seq_no IS NOT NULL GROUP BY document_id, seq_no HAVING COUNT(*)>1` → 与 §6.C 第 1 条一致；§6.H 表内“按 `(document_id, seq_no)` 分组 `HAVING COUNT(*)>1`”**省略了过滤条件**（文档表述不完整，不是脚本行为不同）。
2. **H2 排除失效行、空文档不计失败**：`WHERE deleted_at IS NULL GROUP BY document_id HAVING SUM(seq_no IS NULL)>0 OR MIN(seq_no)<>1 OR MAX(seq_no)<>COUNT(*) OR COUNT(DISTINCT seq_no)<>COUNT(*)`；对“有效行 0”的文档，`MIN/MAX` 为 NULL，`NULL <> 1` 为 NULL（非真）→ **不判失败**。这与 §6.C 一致，但 §6.C/§6.H 均未写明该 NULL 语义。
3. **额外两项文档未列的检查**：`active_missing_document`（有效行 `document_id IS NULL` 计数）与 `refs_citation_synced_after_renumber`（有效行所属文档 `citation_sync='synced'` 且 `citation_sync_operation_id IS NOT NULL` 的计数）。二者不属 §6.C 十条，也不属 §6.G.1 九条。
4. **检查时点 = 每场景结束（非每轮）**：`scenario` 在 3 轮全部结束后调用一次 `_check_db`；`multiprocess` 在子进程结束后调用一次；`renumber` 结束后一次；`kill` 每轮一次（`_kill_round` 内）。→ 与 §6.C“每轮结束后”不一致、与 §6.H“每场景 3 轮结束后（强杀场景每轮）”一致。
5. **H4 的 `changed_count` 来源与范围**：`services/reference_service.py` 中 `changed = [(rid, old, new) ... if old is None or old != new]`（仅目标文档 `deleted_at IS NULL` 的有效行），`changed_count = len(changed)`；随后按 `changed` 逐条写 `reference_number_changes`，并在同事务内断言审计行数 `== len(changed)`。历史脚本另把服务返回的 `changed_count` 记为 `op_expectations[operation_id]`，再与库内 `COUNT(*) ... WHERE operation_id=?` 比对（`o10_runner.py` 第 668–694、729–755 行）。**库内无 `changed_count` 列**；“实际 old≠new 数”在重排后被覆盖，事后只能通过审计表本身反推 → 复核是“服务返回值 vs 同一事务写入的审计表”，**属弱独立**（详见核查表 H4）。
6. **写负载语义**：`scenario` 的“写”= `INSERT INTO projects(title, is_demo)`（`o10_runner.py` 第 197–206 行），**不是**写 `references`；“读”= 按 `(document_id, seq_no)` 取 `raw_text`。→ §6.B“每线程操作 单条 INSERT”未说明写入哪张表。
7. **数据规模与 §6.A/§6.G.3 不符**：`_build_db` 只建 `projects/documents/references`，**无 findings**；每文档 50 条、每文档 1 个项目 → 1,000 档 = 20 文档/20 项目（非“5 项目 × 200 文献、200 findings”）；50,000 档 = 1,000 文档/1,000 项目（非“1 项目 × 50,000 文献、10,000 findings”）。
8. **S5（不同文档并发重排）无执行证据**：`renumber` 子命令只对**单一** `target_document_id` 并发重排；无多文档重排子命令、无对应结果文件。
9. **S7（并发追加）无执行证据且冻结基线无接口**：`o10_runner.py` 无 append 子命令；`de58486` 的 `reference_service.py` **无 `append_reference`**（grep 仅 `renumber`/`changed_count`）；**当前工作区已有 `append_reference`**（`services/reference_service.py:355`，未提交）。
10. **无幂等重复提交场景、无页面一致性（§6.C 第 9 条）检查、无数据丢失清单（§6.C 第 7 条）检查**：脚本中均不存在对应断言。
11. **真实库拦截为“相对 `PP_ROOT`”实现**：`_assert_isolated()` 比较 `Path(config.DB_PATH).resolve()` 与 `ROOT/data/paperproof.db`，`ROOT = $PP_ROOT`（默认 `d:\PaperProof`）。→ 当 `PP_ROOT` 指向导出副本时，被保护对象是**副本内**路径；对真实库的隔离依赖“所有 `--db` 参数都传临时路径”，而非守卫本身（与副本内出现空 `data/paperproof.db` 的现象一致）。
12. **`ux_refs_seq_active` 与 H1 谓词完全相同**：`database/schema.sql:142–144` `CREATE UNIQUE INDEX ux_refs_seq_active ON "references"(document_id, seq_no) WHERE deleted_at IS NULL AND seq_no IS NOT NULL`；`reference_number_changes` 只有 `idx_rnc_op`（`:382`），**无唯一索引**（H5 仅有查询级保障）；`renumber_guard` 有主键 + 禁 UPDATE 触发器 + “删除需编号完整”触发器（`:83–:106`）。

---

## 7. 真实库影响的历史事实（只读核对）

| 项 | 观测值 | 时间 | 等级 |
|---|---|---|---|
| `data/paperproof.db` | 188,416 B；mtime 2026-12-13T21:39:36；ctime 2026-12-13T18:03:10 | 18:57 列举 | 【本轮实际检查结果】（仅元数据，未打开） |
| `data/paperproof.db-wal` | 0 B；mtime 2026-12-19T17:17:33 | 同上 | 【本轮实际检查结果】 |
| `data/paperproof.db-shm` | 32,768 B；mtime 2026-12-19T18:33:47 | 同上 | 【本轮实际检查结果】（侧车今日被他会话触碰，**不**证明业务写入） |
| `storage/backups/` | **4** 个 `.bak`：`…T110133…v2300`、`…T110420…v2300`、`…T125333…v2300`（均 184,320 B，2026-12-13）+ `paperproof-20261219T103137548427Z-v2301.bak`（188,416 B，2026-12-19T18:31:37） | 18:57 列举 | 【本轮实际检查结果】 |
| §6.H“`storage/backups/` 三个既有备份未变化” | 当时为 3 个；**现为 4 个**（新增 2026-12-19 备份） | — | 与 §6.H 记录相比已变化，**该句不可作为当前状态引用** |
| `cleanup_real.py` 曾 `DELETE FROM projects WHERE title LIKE 'o10f-smoke-%'` | 脚本内容确认；真实库 mtime 晚于脚本 mtime 15 秒 | — | 【已确认事实】（脚本内容）+【推断】（该写入即由该脚本造成） |

**说明：** 本轮**没有**执行 `probe_real.py`、`cleanup_real.py` 或任何 SQL；上述均为读取脚本源码与文件系统元数据。

---

## 8. 未验证 / 待核实 清单

| # | 项 | 状态 | 关闭方式 |
|---|---|---|---|
| U-1 | 脚本自身哈希/版本清单是否存在原始记录 | 未找到 | 若后续归档，须为新脚本生成 SHA256 清单（ADR-018 §5 第 12 项） |
| U-2 | §6.H 真实库前后状态（0 行、`reset_guard=1` 等）的原始输出 | 未留存 | 无法补证；只能标“历史执行记录”，不得标“已复现” |
| U-3 | 每 operation 的期望/实际审计行数（是否各 50 行、是否各 2 次变更） | 结果文件未存 | 需重跑或读历史测试库（本轮不打开） |
| U-4 | 副本内 `data/paperproof.db`（4,096 B 空库）由哪一步创建 | 仅在推断级 | 需脚本级复核或重跑时加路径日志 |
| U-5 | 历史脚本与文档的差异是否已被任何既有文档记录 | 部分（ADR-018 记 4 项） | 本报告与核查表补齐（第 6 节第 3/6/7/8/9/10 项为新发现） |
| U-6 | `pp_o10b`、`pp_matrix*`、`pp_batchA` 等相邻目录是否与 O10 判定有关 | 无 O10 场景/报告内容 | 与 O10 判定无关（属其它任务） |

---

## 9. 本轮禁止事项执行情况

| 禁止项 | 执行情况 |
|---|---|
| 改代码 / 数据库 / PDR / Addendum / 既有 ADR | **未执行**（仅新增 4 个 `docs/review/` 新文件） |
| `git add` / `commit` / `reset` | **未执行**（`git status` 仅读） |
| 编写、执行任何 O10 测试 | **未执行**（未运行 `o10_runner.py`、`run_matrix.py`、`summarize.py`） |
| 触碰真实库与侧车 | **未执行**（未打开真实库，未读侧车内容，仅列元数据与读主文件 16 字节文件头） |
| 按报告重建脚本冒充旧脚本 | **未执行**（脚本为原始文件，路径/哈希/时间戳可核） |

---

## 10. Git 前后对照

| 时点 | HEAD | index tree | 暂存 | 未暂存 | 未跟踪 |
|---|---|---|---|---|---|
| 本轮开始时（18:48） | `de584861e51f7edd0ccba2cca9d66fb8fb2343c3` | `fc5342ed8723fd965815e313ec8eab42936e3464` | 44 | 20 | 21 |
| 本轮结束时（19:00） | 同上（**未提交**） | 同上（**未 `add`**） | 44 | 20 | **27** |

`git status --porcelain` 统计明细（开始时）：`MM 5`、`M 10`、`A 14`、`AM 15`、`?? 12`（`??` 行为 21 个未跟踪文件，含目录展开）。

未跟踪数 21 → 27 的构成（逐项核对，均为新增文件，无既有文件被修改/删除）：

| 来源 | 文件 | 创建时间 | 归属 |
|---|---|---|---|
| 本任务交付 | `docs/review/o10-historical-evidence-search-report-2026-12-19.md` | 18:55:52 | 本会话 |
| 本任务交付 | `docs/review/o10-scenario-id-mapping-draft-2026-12-19.md` | 18:56:24 | 本会话 |
| 本任务交付 | `docs/review/o10-scenario-matrix-draft-2026-12-19.md` | 18:57:17 | 本会话 |
| 本任务交付 | `docs/review/o10-h1-h7-criteria-check-2026-12-19.md` | 18:58:11 | 本会话 |
| **非本任务** | `docs/2301-backup-status-2026-12-19.md` | 18:54:26 | **他会话并发写入**（本轮未创建、未修改） |
| **非本任务** | `docs/paperproof-0.1-closed-trial-risk-register-2026-12-19.md` | 18:55:35 | **他会话并发写入**（本轮未创建、未修改） |

暂存 44 / 未暂存 20 在本轮内**未变化**；`HEAD` 与 index tree 未变化 → 未执行任何 `git add/commit/reset`。
