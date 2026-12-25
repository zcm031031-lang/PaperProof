"""Streamlit 页面渲染（PaperProof 0.1）。

页面层约束（PDR 7.4）：
- 不写数据库 SQL，只调用服务层；
- 不在页面层计算编号；
- 两种同步状态并列展示，任一非 synced 常驻警告；
- 自动提取结果一律标注为候选/未核验，不伪装成确定结论。
"""

from __future__ import annotations

import hashlib

import streamlit as st
import streamlit.components.v1 as components

import config

from services import (
    attachment_service,
    batch_service,
    confirmation_service,
    detection_service,
    feedback_service,
    finding_service,
    paper_service,
    project_service,
    reference_edit_service,
    reference_service,
    report_service,
    review_flow_service,
    review_service,
    sync_service,
    verification_service,
)
from ui import view_models

PAGES = (
    "首页",
    "论文上传",
    "解析结果",
    "引用一致性检查",
    "检查结果",
    "文献编辑与核验",
    "待核验问题（学生）",
    "教师复核",
    "证据报告",
    "反馈",
)

#: 需要选择项目的页面（其余页面与项目无关）。
PROJECT_PAGES = (
    "论文上传",
    "解析结果",
    "引用一致性检查",
    "检查结果",
    "文献编辑与核验",
    "待核验问题（学生）",
    "教师复核",
    "证据报告",
    "反馈",
)

_CITATION_SCOPE_NOTE = (
    "本检查只验证编号映射与机械一致性：不判断引用是否支持观点、不论证是否成立、"
    "不判断是否读过文献；仅识别方括号数字引用与上标数字引用，其他引用格式未覆盖。"
)

_PUBLIC_DEMO_NOTICE = (
    "公开演示模式（只读）：为保护演示数据与外部接口配额，上传、编辑、核验、检测、"
    "提交、复核、生成报告与反馈等写操作均已禁用；仅保留浏览、查看报告与下载已有报告。"
)


def _public_demo() -> bool:
    return config.public_demo_enabled()


def go(page: str) -> None:
    """切换页面（必须在控件实例化之前执行，供按钮 on_click 回调使用）。"""

    st.session_state["nav_page"] = page


# ---------------------------------------------------------------- 首页


def render_home() -> None:
    st.title("PaperProof｜论文证据核验与审查复核平台")
    st.markdown(
        "**上传 DOCX 论文，PaperProof 将提取参考文献与正文引用，开展文献元数据核验和问题提示，"
        "并支持学生举证、教师逐条复核，形成可追溯的审查记录。**"
    )
    st.caption("论文证据核验、学生举证与教师复核 · PaperProof 0.4")

    if _public_demo():
        st.info(_PUBLIC_DEMO_NOTICE)

    columns = st.columns(4)
    steps = (
        ("1. 上传论文", "选择 .docx，系统保存为新的文档版本"),
        ("2. 自动解析", "提取章节、参考文献列表与正文中的方括号/上标引用"),
        ("3. 执行检查", "分别计算正文引用一致性与参考文献章节一致性"),
        ("4. 查看诊断", "逐条查看未匹配引用、未被引用文献与差异依据"),
    )
    for column, (title, detail) in zip(columns, steps):
        with column:
            st.markdown(f"**{title}**")
            st.caption(detail)

    if _public_demo():
        st.button("查看演示样本的证据报告", type="primary", on_click=go, args=("证据报告",))
    else:
        st.button("开始上传论文", type="primary", on_click=go, args=("论文上传",))

    st.divider()
    left, right = st.columns(2)
    with left:
        st.subheader("能做什么")
        st.markdown(
            "\n".join(
                [
                    "- 解析 DOCX 正文、章节结构与参考文献章节，并声明解析覆盖范围；",
                    "- 把参考文献章节拆成条目，生成可编辑的系统编号列表；",
                    "- 提取正文中的方括号数字引用（如 [1]、[2,3]、[4-6]）与上标数字引用，"
                    "并映射到系统编号；",
                    "- 分别给出 `citation_sync`（正文引用一致性）与 "
                    "`reference_list_sync`（参考文献章节一致性）两个独立状态；",
                    "- 给出未被正文引用的文献诊断，并区分“已确认”与“仅候选”；",
                    "- 允许人工修正参考文献书目字段并确认当前内容，原始提取文本始终保留；",
                    "- 可用 Crossref / OpenAlex 做一次元数据核验，并区分匹配成功、仅候选、"
                    "未找到、查询失败与信息不足；",
                    "- 记录文档版本，每次上传都可回溯历史解析状态；",
                    "- 把引用与证据问题整理为待核验问题（Finding），逐条给出定位、"
                    "原文证据与触发依据；",
                    "- 学生可就单条问题提交情况说明与补充材料"
                    "（PDF/DOCX/XLSX/CSV/PNG/JPG，单文件不超过 20MB）；",
                    "- 教师逐条独立复核，记录“通过 / 问题成立 / 需要补充”结论与复核意见，"
                    "形成可回溯的处理记录。",
                ]
            )
        )
    with right:
        st.subheader("明确不做什么")
        st.markdown(
            "\n".join(
                [
                    "- 元数据核验只比对 Crossref / OpenAlex 的公开记录："
                    "“未找到记录”不等于文献不存在，“匹配成功”也不等于内容支持论点；",
                    "- 不判断学术不端、抄袭、AI 生成或论文内容真实性；",
                    "- 不判断引用是否支撑观点、是否规范到期刊要求；",
                    "- 生成的是“待核验问题（Finding）”，教师复核逐条只针对单条问题，"
                    "不代表整篇论文通过学校或期刊的正式审查；",
                    "- 不做用户登录与项目隔离，当前为演示身份模式。",
                ]
            )
        )

    st.subheader("使用提示")
    st.markdown(
        "\n".join(
            [
                "- 仅支持 `.docx`，单文件不超过 20MB；旧版 `.doc` 请先另存为 `.docx`；",
                "- 支持**方括号数字引用**（`[1]`、`[2,3]`、`[4-6]`）与**上标数字引用**"
                "（如 研究¹）；上标紧跟数字（如 10²）按指数/单位处理，不计为引用；",
                "- 作者—年份、脚注/尾注等格式仍只作为“未支持格式”提示，不会被计为引用；",
                "- 自动提取结果都是**候选结果**，解析覆盖不足时会显式标注为“部分完成”；",
                "- 人工编辑只改确认文本与书目字段，原始提取文本永久保留；修改后旧确认与"
                "旧核验结论立即失效，需要重新确认/核验；",
                "- 元数据核验依赖外部接口可用性，查询失败只记录原因，不改变已有结论，"
                "也不影响上传、解析与引用检查；",
                "- 结论只覆盖已扫描范围与已支持格式，请结合人工复核使用。",
            ]
        )
    )


def render_startup_blocked(status: dict) -> None:
    """数据库不可用/版本不匹配时的启动提示（不进入业务页面）。"""

    st.title("PaperProof｜暂时无法启动")
    st.error("运行数据库未就绪，页面无法读写论文数据。")
    st.write(
        {
            "数据库路径": status.get("path"),
            "文件存在": status.get("exists"),
            "当前 user_version": status.get("user_version"),
            "代码要求版本": status.get("expected_version"),
            "缺失列": status.get("missing_columns") or "无",
            "错误": status.get("error") or "无",
        }
    )
    if status.get("missing_columns"):
        st.warning(
            "数据库结构比代码旧，缺少正文引用检查所需的列。"
            "本轮约定不迁移真实库 `data/paperproof.db`；请改用独立运行库。"
        )
    st.markdown(
        "\n".join(
            [
                "**修复步骤（独立运行库 + 独立存储根，不触碰正式库与正式 storage）**",
                "",
                "```powershell",
                "cd d:\\PaperProof",
                ".\\scripts\\init_db.ps1 -DbPath data\\runtime\\paperproof_0_1.db",
                ".\\scripts\\run_app.ps1",
                "```",
                "",
                "也可以用环境变量手动初始化并启动（注意同时指定存储根）：",
                "",
                "```powershell",
                "$env:PAPERPROOF_DB_PATH=\"d:\\PaperProof\\data\\runtime\\paperproof_0_1.db\"",
                "$env:PAPERPROOF_STORAGE_DIR=\"d:\\PaperProof\\data\\runtime\\storage\"",
                ".\\.venv\\Scripts\\python.exe scripts\\init_db.py --db $env:PAPERPROOF_DB_PATH",
                ".\\.venv\\Scripts\\python.exe -m streamlit run app.py",
                "```",
            ]
        )
    )


def render_startup_configuration_blocked(message: str, status: dict | None = None) -> None:
    """运行环境未通过安全检查时的阻断页：不进入业务页面，不创建目录、不连接数据库。"""

    status = status or {}
    st.title("PaperProof｜运行环境未通过安全检查")
    st.error("启动被拒绝：当前数据库/存储配置未被证明为安全的独立运行环境。")
    if message:
        st.code(message)
    st.write(
        {
            "数据库路径": status.get("db_path"),
            "数据库身份": status.get("db_identity"),
            "进程模式": status.get("process_mode"),
            "存储根": status.get("storage_dir"),
            "存储身份": status.get("storage_identity"),
            "正式数据库显式确认": status.get("real_db_acknowledged"),
            "正式存储显式确认": status.get("real_storage_acknowledged"),
        }
    )
    st.markdown(
        "\n".join(
            [
                "**为什么被拒绝**",
                "",
                "- 未显式指定安全运行环境时，程序不得静默回落到正式数据库 `data/paperproof.db` "
                "或正式 `storage/`（含 uploads / attachments / reports / audit / backups / feedback）；",
                "- 任何拒绝都发生在创建目录、打开连接、读写 storage 之前；",
                "- 测试进程无条件拒绝正式数据库与正式 storage，环境变量不可绕过。",
                "",
                "**合法用法 1（推荐）：使用专用启动脚本**",
                "",
                "```powershell",
                "cd d:\\PaperProof",
                ".\\scripts\\init_db.ps1 -DbPath data\\runtime\\paperproof_0_1.db",
                ".\\scripts\\run_app.ps1",
                "```",
                "",
                "**合法用法 2：显式设置独立运行库与独立存储根**",
                "",
                "```powershell",
                "$env:PAPERPROOF_DB_PATH=\"d:\\PaperProof\\data\\runtime\\paperproof_0_1.db\"",
                "$env:PAPERPROOF_STORAGE_DIR=\"d:\\PaperProof\\data\\runtime\\storage\"",
                ".\\.venv\\Scripts\\python.exe scripts\\init_db.py --db $env:PAPERPROOF_DB_PATH",
                ".\\.venv\\Scripts\\python.exe -m streamlit run app.py",
                "```",
                "",
                "**合法用法 3：运行测试（自动使用临时库与临时 storage 根）**",
                "",
                "```powershell",
                ".\\scripts\\run_tests.ps1",
                "```",
                "",
                "**仅在确需人工操作正式数据时（不是常规操作）**：在非测试进程中显式设置 "
                "`PAPERPROOF_ALLOW_REAL_DB=1`（正式数据库）与/或 `PAPERPROOF_ALLOW_REAL_STORAGE=1`"
                "（正式 storage）。该确认不会由默认值满足，生效时会在日志与页面持续警示。",
            ]
        )
    )


# ---------------------------------------------------------------- 侧边栏


def render_project_picker() -> int | None:
    projects = project_service.list_projects()
    if not projects:
        st.info("暂无项目。请在下方“新建项目”中创建一个。")
        return None
    options = {f"#{project['id']} {project['title']}": project["id"] for project in projects}
    selected = st.selectbox("项目/论文", list(options.keys()), key="project_picker")
    return options[selected]


def render_create_project() -> None:
    if _public_demo():
        return
    with st.sidebar.expander("新建项目"):
        title = st.text_input("项目标题", key="new_project_title")
        if st.button("创建项目", key="create_project_button"):
            try:
                project_id = project_service.create_project(title)
            except Exception as exc:  # noqa: BLE001 - 业务错误必须可读展示
                st.error(f"创建失败：{exc}")
            else:
                # st.success 会被紧随其后的 st.rerun() 丢弃，改用可跨 rerun 的 flash；
                # 用独立槽位，避免与主页面（文献编辑/学生说明/教师复核）的提示互相抢占。
                _flash("success", f"已创建项目 #{project_id}", key="project_create_flash")
                st.rerun()
    # 在展开器之外、仍在侧边栏内渲染：提示紧贴创建按钮常驻可见，
    # 不受展开状态与正文滚动位置影响。
    with st.sidebar:
        _render_flash("project_create_flash")


# ---------------------------------------------------------------- 论文上传


def render_upload_page(project_id: int, role: str) -> None:
    st.header("论文上传")
    st.markdown(
        "上传 DOCX 论文后，系统会保存一个新的**文档版本**，自动解析正文与参考文献章节，"
        "并立即给出两种一致性的初始诊断。"
    )
    st.caption("仅支持 .docx；单文件不超过 20MB；解析失败也会留下记录，不会被静默丢弃。")

    paper = paper_service.get_project_paper(project_id)
    document = paper["document"]
    if document is None:
        st.info("该项目尚未上传 DOCX，请使用下方上传区上传第一份论文。")
    else:
        status = view_models.parse_status_display(
            document["parse_status"], document["parse_message"]
        )
        if status["tone"] == "red":
            st.error(f"{status['title']}：{status['message']}")
        elif status["tone"] == "orange":
            st.warning(f"{status['title']}：{status['message']}")
        elif status["tone"] == "green":
            st.success(status["title"])
        st.write(
            {
                "当前版本 ID": document["id"],
                "文件名": document["original_filename"],
                "大小（字节）": document["file_size"],
                "SHA256": document["sha256"],
                "正文引用一致性": document["citation_sync"],
                "参考文献章节一致性": document["reference_list_sync"],
            }
        )
        st.caption("如需查看完整提取结果，请到“解析结果”页面；如需重新计算检查，请到“引用一致性检查”页面。")

    if _public_demo():
        st.info("公开演示模式（只读）：上传新版本 DOCX 已禁用。")
        if paper["documents"]:
            st.divider()
            st.subheader("文档版本记录")
            st.caption("每次上传都会新增一个版本，旧版本保留在数据库中以便回溯。")
            st.dataframe(
                view_models.document_version_rows(paper["documents"]),
                use_container_width=True,
                hide_index=True,
            )
        return

    st.subheader("上传新版本 DOCX")
    uploaded = st.file_uploader("选择 .docx 文件", type=["docx"], key="docx_uploader")
    confirm = st.checkbox(
        "我确认该文档用于引用编号自查，结果需人工复核", value=True, key="upload_confirm"
    )
    if st.button(
        "解析并保存",
        type="primary",
        disabled=uploaded is None or not confirm,
        key="ingest_button",
    ):
        data = uploaded.getvalue()
        # 防误触：同一份“已选择文件”（同一项目）只保存一次；重新选择文件会得到新的 file_id，
        # 因此重复上传同一文件仍可正常创建新版本。
        file_token = getattr(uploaded, "file_id", None) or hashlib.sha256(data).hexdigest()
        signature = f"{project_id}:{uploaded.name}:{len(data)}:{file_token}"
        if st.session_state.get("last_ingested_signature") == signature:
            st.info(
                "这份已选择的文件在当前项目中已经保存过一次，未重复创建版本；"
                "如需新增版本，请重新选择该文件。"
            )
        else:
            try:
                with st.spinner("正在解析（文件解析与落盘在数据库写事务之外）…"):
                    result = paper_service.ingest_docx(
                        project_id,
                        uploaded.name,
                        data,
                        actor_role=role,
                    )
            except paper_service.UnsupportedFileError as exc:
                st.error(f"上传被拒绝：{exc}")
            except paper_service.ProjectNotFoundError as exc:
                st.error(f"项目不存在：{exc}")
            except Exception as exc:  # noqa: BLE001 - 业务错误必须可读展示
                st.error(f"上传失败：{exc}")
            else:
                st.session_state["last_ingested_signature"] = signature
                if result["parse_status"] == "failed":
                    st.error(f"解析失败：{result['parse_message']}")
                elif result["parse_status"] == "partial":
                    st.warning(f"解析部分完成：{result['parse_message']}")
                else:
                    st.success(
                        f"解析成功，已保存文档版本 #{result['document_id']}，"
                        f"自动提取 {result['reference_count']} 条参考文献"
                    )
                st.info(
                    f"初始检查：正文引用一致性={result['citation_sync']}；"
                    f"参考文献章节一致性={result['reference_list_sync']}。"
                )
                st.rerun()

    if paper["documents"]:
        st.divider()
        st.subheader("文档版本记录")
        st.caption("每次上传都会新增一个版本，旧版本保留在数据库中以便回溯。")
        st.dataframe(
            view_models.document_version_rows(paper["documents"]),
            use_container_width=True,
            hide_index=True,
        )


# ---------------------------------------------------------------- 解析结果


def render_parse_page(project_id: int) -> None:
    st.header("解析结果")
    st.markdown("这里展示系统从 DOCX 中自动提取到的内容，以及解析覆盖范围。")

    paper = paper_service.get_project_paper(project_id)
    document = paper["document"]
    if document is None:
        st.info("该项目尚未上传 DOCX。")
        st.button("去上传论文", on_click=go, args=("论文上传",))
        return

    status = view_models.parse_status_display(
        document["parse_status"], document["parse_message"]
    )
    if status["tone"] == "red":
        st.error(f"{status['title']}：{status['message']}")
    elif status["tone"] == "orange":
        st.warning(f"{status['title']}：{status['message']}")
    else:
        st.success(status["title"])

    st.subheader("文档信息")
    st.write(
        {
            "版本 ID": document["id"],
            "文件名": document["original_filename"],
            "角色": "主文档" if document["role"] == "main" else "补充材料",
            "大小（字节）": document["file_size"],
            "SHA256": document["sha256"],
            "上传时间（UTC）": document["created_at"],
            "识别标题": document["title_extracted"] or "未识别",
        }
    )
    if document["abstract_extracted"]:
        st.caption("自动提取摘要（前 160 字）：" + document["abstract_extracted"][:160])

    citations = paper.get("citation_detail") or {}
    original_sync = paper["detail"] or {}
    summary_columns = st.columns(4)
    summary_columns[0].metric("参考文献条数", len(paper["references"]))
    summary_columns[1].metric(
        "章节数", len(paper["outline"] or [])
    )
    summary_columns[2].metric("正文引用出现次数", citations.get("occurrence_count", 0))
    summary_columns[3].metric(
        "无法映射的引用", citations.get("dangling_occurrence_count", 0)
    )

    if not citations:
        st.info(
            "尚无正文引用提取结果（旧文档或解析失败）。请到“引用一致性检查”页面执行一次检查。"
        )

    st.subheader("解析覆盖范围与限制")
    scope_rows = view_models.coverage_scope_rows(paper["coverage"])
    if scope_rows:
        st.dataframe(scope_rows, use_container_width=True, hide_index=True)
    warnings = view_models.coverage_warnings(paper["coverage"])
    if warnings:
        st.warning("解析覆盖声明：\n\n" + "\n".join(f"- {item}" for item in warnings))
    else:
        st.success("解析覆盖声明：未发现影响参考文献章节判定的未覆盖区域。")
    unsupported = (paper["coverage"] or {}).get("section_affecting_unsupported") or []
    if unsupported:
        st.caption("影响参考文献章节判定的未支持内容：" + "；".join(unsupported))

    st.subheader(f"参考文献列表（{len(paper['references'])} 条，自动提取）")
    st.caption("自动提取结果均为候选：尚未做外部元数据核验，编号由系统按提取顺序生成。")
    if paper["references"]:
        st.dataframe(
            view_models.reference_rows(paper["references"]),
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info(
            "未提取到参考文献条目。可能原因：未识别到参考文献章节、章节为空，或文档解析失败。"
        )

    st.subheader("正文引用提取")
    occurrence_rows = view_models.citation_occurrence_rows(citations)
    if occurrence_rows:
        st.caption(
            "仅列出已识别的方括号数字引用与上标数字引用；同一条中的组合写法会拆成多条出现记录。"
        )
        st.dataframe(occurrence_rows, use_container_width=True, hide_index=True)
    elif citations:
        st.info(
            citations.get("diagnostics", {}).get("no_citations_note")
            or "未检测到可识别的正文引用；不代表论文没有引用，需人工确认引用格式。"
        )
    issue_rows = view_models.citation_issue_rows(citations)
    if issue_rows:
        st.subheader("引用标记解析提示")
        st.dataframe(issue_rows, use_container_width=True, hide_index=True)

    outline = paper["outline"] or []
    if outline:
        with st.expander(f"章节结构（自动识别 {len(outline)} 个标题）"):
            st.dataframe(
                [
                    {"段落": item["index"], "级别": item["level"], "标题": item["title"]}
                    for item in outline
                ],
                use_container_width=True,
                hide_index=True,
            )

    if original_sync:
        section = original_sync.get("section") or {}
        if section.get("detected"):
            st.caption(
                f"参考文献章节识别：{section.get('title')}；"
                f"段落范围 {section.get('paragraph_range')}；条目 {section.get('entry_count')}。"
            )
        else:
            st.warning("未识别到参考文献章节，系统无法自动核对参考文献列表。")

    st.divider()
    st.button("去执行引用一致性检查", type="primary", on_click=go, args=("引用一致性检查",))


# ---------------------------------------------------------------- 引用一致性检查


def render_check_page(project_id: int) -> None:
    st.header("引用一致性检查")
    st.markdown(
        "检查把论文**正文中的引用编号**与**系统当前参考文献编号**做机械比对，"
        "同时核对 DOCX 参考文献章节与系统列表是否一致。"
    )

    paper = paper_service.get_project_paper(project_id)
    document = paper["document"]
    if document is None:
        st.info("该项目尚未上传 DOCX，无法执行检查。")
        st.button("去上传论文", on_click=go, args=("论文上传",))
        return

    left, right = st.columns(2)
    with left:
        st.subheader("正文引用一致性（citation_sync）")
        st.markdown(
            "\n".join(
                [
                    "- 提取正文中的方括号数字引用（如 `[1]`、`[2,3]`、`[4-6]`）"
                    "与上标数字引用（如 研究¹）；",
                    "- 把每个编号映射到系统当前有效参考文献编号；",
                    "- 存在无法映射的引用或编号不可靠时，判为不一致或未知。",
                ]
            )
        )
    with right:
        st.subheader("参考文献章节一致性（reference_list_sync）")
        st.markdown(
            "\n".join(
                [
                    "- 解析 DOCX 参考文献章节并拆成条目；",
                    "- 与系统参考文献列表逐条配对；",
                    "- 给出 DOCX 多出、系统多出、文本不一致、无法唯一确定四类差异。",
                ]
            )
        )

    st.subheader("未被正文引用诊断")
    st.markdown(
        "在检查结果中附带：哪些参考文献没有被正文引用。"
        "只有扫描覆盖充分、引用格式受支持时才会给出“已确认”，"
        "否则只列为“候选”，不构成结论。"
    )

    st.subheader("检查限制")
    st.markdown(
        "\n".join(
            [
                "- 仅识别方括号数字引用与上标数字引用；作者—年份、脚注等格式不在覆盖范围；",
                "- 只覆盖解析器能够读取的区域，文本框、未完整解析的表格会影响结论；",
                "- 两种状态互相独立，不能由一方推导另一方；",
                "- 检查结果不代表文献真实存在，也不判断学术不端或内容真实性。",
            ]
        )
    )

    st.divider()
    st.subheader("当前状态")
    st.write(
        {
            "当前版本 ID": document["id"],
            "解析状态": view_models.parse_status_display(
                document["parse_status"], document["parse_message"]
            )["title"],
            "正文引用一致性": document["citation_sync"],
            "参考文献章节一致性": document["reference_list_sync"],
            "最近检查（UTC）": document["citation_sync_checked_at"]
            or document["reference_list_sync_checked_at"]
            or "尚未检查",
        }
    )

    if document["parse_status"] == "failed":
        st.error("当前版本解析失败，无法执行引用检查。请重新上传可解析的 DOCX。")
        return

    if _public_demo():
        st.info("公开演示模式（只读）：重新执行引用检查已禁用，当前状态来自演示数据中已保存的检查结果。")
    elif st.button("执行检查", type="primary"):
        try:
            with st.spinner("正在计算两种独立状态…"):
                result = sync_service.run_document_checks(project_id)
        except Exception as exc:  # noqa: BLE001 - 业务错误必须可读展示
            st.error(f"检查失败：{exc}")
        else:
            st.success(
                f"检查完成：正文引用一致性={result['citation_sync']}；"
                f"参考文献章节一致性={result['reference_list_sync']}。"
            )
            if result["citation_sync"] != "synced":
                st.warning("正文引用与当前参考文献列表可能不一致，详情见“检查结果”。")
            if result["reference_list_sync"] != "synced":
                st.warning("参考文献章节与系统列表可能不一致，详情见“检查结果”。")
            st.session_state["last_check_document_id"] = result["document_id"]

    st.button("查看检查结果", on_click=go, args=("检查结果",))


# ---------------------------------------------------------------- 检查结果


def render_result_page(project_id: int) -> None:
    st.header("检查结果")
    paper = paper_service.get_project_paper(project_id)
    document = paper["document"]
    if document is None:
        st.info("该项目尚未上传 DOCX，无法计算检查结果。")
        st.button("去上传论文", on_click=go, args=("论文上传",))
        return

    detail = paper["detail"]
    citation_detail = paper.get("citation_detail")
    citation_sync = document["citation_sync"]
    reference_sync = document["reference_list_sync"]

    warnings = view_models.sync_warnings(citation_sync, reference_sync)
    if warnings:
        st.warning("；".join(warnings) + "。状态为机械检查结果，不代表引用内容真实或学术规范已满足。")

    st.caption(
        f"版本 ID {document['id']}｜{document['original_filename']}｜"
        f"检查时间（UTC）{document['citation_sync_checked_at'] or '未记录'}"
    )

    left, right = st.columns(2)
    with left:
        st.subheader("正文引用一致性（citation_sync）")
        reason = citation_detail.get("reason_code") if citation_detail else None
        _render_status(citation_sync, reason)
        if document["citation_sync_checked_at"]:
            st.caption(f"最近检查：{document['citation_sync_checked_at']}")
        st.caption("该状态表示正文引用编号与当前系统编号映射是否一致，不能由参考文献章节状态推导。")
    with right:
        st.subheader("参考文献章节一致性（reference_list_sync）")
        reason = detail.get("reason_code") if detail else None
        _render_status(reference_sync, reason)
        if document["reference_list_sync_checked_at"]:
            st.caption(f"最近检查：{document['reference_list_sync_checked_at']}")
        st.caption("该状态表示 DOCX 参考文献章节与系统列表的机械一致性，不能由正文引用状态推导。")

    if citation_detail:
        _render_citation_details(citation_detail)
    else:
        st.info("尚无正文引用检查结果（旧文档或解析失败），因此该状态只能是 unknown。")

    if detail:
        counts = detail.get("counts", {})
        st.write(
            f"DOCX 条目 {counts.get('docx_entries', 0)} 条；"
            f"系统有效条目 {counts.get('system_active', 0)} 条；"
            f"唯一配对 {counts.get('matched', 0)} 条。"
        )
        section = detail.get("section") or {}
        if section.get("detected"):
            st.caption(
                f"章节标题：{section.get('title')}；段落范围：{section.get('paragraph_range')}"
            )
        else:
            st.info("未识别到参考文献章节，因此该状态只能是 unknown。")

        conflicts = detail.get("docx_number_conflicts") or []
        if conflicts:
            st.warning(
                "DOCX 参考文献列表内存在重复编号："
                + "、".join(f"[{number}]" for number in conflicts)
                + "。该冲突只作独立诊断，不改变两种同步状态。"
            )

        _render_differences(detail)
    else:
        st.info(
            "尚无参考文献章节检查结果（旧文档或解析失败）。"
            "请到“引用一致性检查”页面执行一次检查。"
        )

    _render_diagnosis_basis(paper)

    st.divider()
    _render_reference_actions(project_id, paper, "student")


def _render_diagnosis_basis(paper: dict) -> None:
    """诊断依据、覆盖范围与检查限制（要求显式展示）。"""

    st.subheader("诊断依据与覆盖范围")
    coverage = paper["coverage"] or {}
    scope_rows = view_models.coverage_scope_rows(coverage)
    if scope_rows:
        st.dataframe(scope_rows, use_container_width=True, hide_index=True)

    citation_detail = paper.get("citation_detail") or {}
    citation_coverage = citation_detail.get("coverage") or {}
    citation_warnings = view_models.citation_coverage_warnings(citation_detail)
    if citation_warnings:
        st.caption("正文引用检查的覆盖说明：")
        for item in citation_warnings:
            st.markdown(f"- {item}")

    syntax = citation_detail.get("syntax") or {}
    if syntax:
        st.caption(
            "支持的引用格式："
            + "、".join(syntax.get("supported_formats") or [])
            + f"；未支持格式信号 {len(syntax.get('unsupported_signals') or [])} 处。"
        )

    numbering_rows = view_models.numbering_issue_rows(citation_detail)
    if numbering_rows:
        st.markdown("**系统编号问题**")
        st.dataframe(numbering_rows, use_container_width=True, hide_index=True)
    elif citation_detail:
        st.caption("系统编号检查：有效编号连续，可用于正文引用映射。")

    st.caption(_CITATION_SCOPE_NOTE)
    st.caption(
        "检查限制：只覆盖解析器可读取的区域与已支持的引用格式；"
        "结果不构成学术规范、文献真实性或学术不端判断。"
    )


# ---------------------------------------------------------------- 待核验问题（学生）

_FINDING_BOUNDARY_NOTE = (
    "系统提示只反映当前识别情况，不代表该段落实际缺乏研究依据，也不构成学术不端结论。"
)


def _render_attachments(event: dict, key_prefix: str) -> None:
    attachments = event.get("attachments") or []
    if not attachments:
        return
    st.markdown("**本轮补充材料**")
    for item in attachments:
        try:
            payload = attachment_service.read_bytes(item["id"])
        except attachment_service.AttachmentError as exc:
            st.warning(f"{item['original_filename']}：{exc}")
            continue
        st.download_button(
            f"下载 {item['original_filename']}（{item['file_size']} 字节）",
            data=payload,
            file_name=item["original_filename"],
            mime=item["mime_type"],
            key=f"{key_prefix}_{item['id']}",
        )
    st.caption("附件摘要（SHA-256）仅用于完整性辅助，不代表文件真实、作者身份或研究过程真实。")


def _render_historical_version_notice(detail: dict) -> None:
    """历史文档版本的回应/附件：页面可见，但明确标注不进入当前版本报告。"""

    document = detail.get("document") or {}
    if not document or document.get("is_current"):
        return
    st.warning(
        f"该问题属于**历史文档版本**（document #{document.get('id')} · "
        f"{document.get('original_filename')}）：回应与附件完整保留、页面仍可见，"
        "但不会进入当前版本的证据报告（报告作用域统一为当前文档版本）。"
    )


def _render_review_timeline(detail: dict) -> None:
    events = detail["events"]
    if not events:
        st.info("暂无学生说明与教师复核记录。")
        return
    for event in events:
        is_student = event["action_type"] == "student_submission"
        label = "学生说明" if is_student else "教师复核"
        with st.expander(
            f"第 {event['round_no']} 轮 · {label} · {event['created_at']}", expanded=False
        ):
            if event.get("statement"):
                st.markdown("**学生说明**")
                st.write(event["statement"])
            if event.get("conclusion"):
                st.markdown(
                    "**教师结论**："
                    + review_flow_service.CONCLUSION_LABELS.get(
                        event["conclusion"], event["conclusion"]
                    )
                )
                st.caption(
                    "教师结论只针对该条 Finding：已清除或已确认该条，"
                    "不代表论文整体通过，也不构成审核结论。"
                )
            if event.get("reason"):
                st.markdown("**教师意见/理由**")
                st.write(event["reason"])
            if event.get("in_response_to_review_id"):
                st.caption(
                    f"本次复核针对的学生回应事件：review #{event['in_response_to_review_id']}"
                )
            if event.get("operator_label"):
                st.caption(f"操作标识：{event['operator_label']}")
            _render_attachments(event, key_prefix=f"att_{event['id']}")


def _save_attachments(review_id: int, files) -> tuple[int, list[str]]:
    saved = 0
    errors: list[str] = []
    for uploaded in files or []:
        try:
            attachment_service.attach_to_review(
                review_id=review_id,
                original_filename=uploaded.name,
                data=uploaded.getvalue(),
            )
        except Exception as exc:  # noqa: BLE001 - 单个附件失败不得影响已提交的说明
            errors.append(f"{uploaded.name}：{exc}")
        else:
            saved += 1
    return saved, errors


def _finding_rows(findings: list[dict]) -> list[dict]:
    rows = []
    for item in findings:
        rows.append(
            {
                "ID": item["id"],
                "类型": review_flow_service.SIGNAL_LABELS.get(
                    item["signal_type"], item["signal_type"]
                ),
                "位置": finding_service.location_label(item),
                "章节": item.get("section_title") or "—",
                "状态": review_flow_service.STATUS_LABELS.get(item["status"], item["status"]),
                "学生轮次": item["student_rounds"],
                "教师结论": item["teacher_decisions"],
                "附件": item["attachment_count"],
            }
        )
    return rows


def _render_finding_body(detail: dict) -> None:
    finding = detail["finding"]
    st.markdown(
        "**问题类型**："
        + review_flow_service.SIGNAL_LABELS.get(
            finding["signal_type"], finding["signal_type"]
        )
    )
    st.markdown(f"**定位**：{finding_service.location_label(finding)}")
    if finding.get("section_title"):
        st.markdown(f"**章节**：{finding['section_title']}")
    st.markdown(f"**当前状态**：{review_flow_service.STATUS_LABELS.get(finding['status'], finding['status'])}")
    st.markdown("**原文证据**")
    st.code(finding["quote"], language=None)
    st.markdown("**触发依据**")
    st.write(finding["trigger_reason"])
    st.caption(_FINDING_BOUNDARY_NOTE)


def render_student_findings_page(project_id: int, role: str) -> None:
    st.header("待核验问题（学生）")
    st.caption(
        "演示模式：无登录、无用户隔离；角色切换只记录操作角色，不代表真实权限隔离。"
    )
    _render_flash()

    paper = paper_service.get_project_paper(project_id)
    document = paper["document"]
    if document is None:
        st.info("该项目尚未上传 DOCX。")
        st.button("去上传论文", on_click=go, args=("论文上传",))
        return

    if _public_demo():
        st.info("公开演示模式（只读）：运行检测已禁用，下方展示演示数据中已生成的待核验问题。")
    elif st.button("运行检测（生成问题清单）", type="primary"):
        try:
            result = detection_service.detect_for_project(project_id)
        except detection_service.DetectionError as exc:
            st.error(f"无法检测：{exc}")
        else:
            if result["skipped_reason"]:
                _flash(
                    "warning",
                    f"本次未生成提示（{result['skipped_reason']}）：" + "；".join(result["notes"]),
                )
            else:
                _flash(
                    "success",
                    f"检测完成：新增 {result['created']} 条，已存在 {result['existing']} 条。"
                    + ("；".join(result["notes"]) if result["notes"] else ""),
                )
            st.rerun()

    findings = review_flow_service.list_project_findings(
        project_id, document_id=document["id"]
    )
    if not findings:
        if _public_demo():
            st.info("当前文档版本暂无待核验问题。")
        else:
            st.info("当前文档版本暂无待核验问题。可点击上方「运行检测」。")
        return

    st.subheader("问题清单")
    st.dataframe(_finding_rows(findings), use_container_width=True, hide_index=True)
    st.caption("「参考文献条目」表示该提示针对参考文献条目，没有正文段落位置。")

    options = {
        f"#{item['id']} "
        f"{review_flow_service.SIGNAL_LABELS.get(item['signal_type'], item['signal_type'])}"
        f" · {finding_service.location_label(item)}"
        f" · {review_flow_service.STATUS_LABELS.get(item['status'], item['status'])}": item["id"]
        for item in findings
    }
    selected_label = st.selectbox("选择要处理的问题", list(options))
    detail = review_flow_service.finding_detail(options[selected_label])
    if detail is None:
        st.error("问题记录不存在，请刷新页面。")
        return

    finding = detail["finding"]
    _render_historical_version_notice(detail)
    st.subheader("问题详情")
    _render_finding_body(detail)

    st.subheader("处理记录")
    _render_review_timeline(detail)

    st.subheader("提交情况说明")
    if _public_demo():
        st.info("公开演示模式（只读）：提交情况说明与补充材料已禁用；下方仅展示已保存的处理记录。")
    elif finding["status"] in review_service.STUDENT_SUBMITTABLE:
        with st.form(f"student_submit_{finding['id']}"):
            statement = st.text_area("情况说明（必填）", height=120)
            files = st.file_uploader(
                "补充材料（可多选）",
                accept_multiple_files=True,
                type=[ext.lstrip(".") for ext in config.ALLOWED_ATTACHMENT_EXTENSIONS],
            )
            st.caption(
                f"支持 PDF/DOCX/XLSX/CSV/PNG/JPG/JPEG，单文件不超过 "
                f"{config.MAX_ATTACHMENT_BYTES // (1024 * 1024)}MB；"
                "附件会挂到本次提交事件上。"
            )
            submitted = st.form_submit_button("提交说明")
        if submitted:
            if not statement.strip():
                st.error("情况说明不能为空")
            else:
                try:
                    outcome = review_service.append_student_submission(
                        finding_id=finding["id"],
                        statement=statement,
                        operator_label=f"{role}:demo",
                    )
                except review_service.ReviewError as exc:
                    st.error(f"提交失败（未写入任何记录）：{exc}")
                else:
                    saved, errors = _save_attachments(outcome["review"]["id"], files)
                    if outcome["created"]:
                        head = (
                            f"已提交第 {outcome['review']['round_no']} 轮说明，"
                            f"附件 {saved} 个；当前状态："
                            f"{review_flow_service.STATUS_LABELS.get(outcome['finding_status'], outcome['finding_status'])}"
                        )
                    else:
                        head = f"该说明已存在（同一提交），未重复写入；附件 {saved} 个。"
                    # 附件失败信息必须随 flash 一起跨 st.rerun() 存活，否则提示会被丢弃。
                    if errors:
                        _flash(
                            "warning",
                            head + "。以下附件未保存（类型/大小/内容校验未通过）："
                            + "；".join(errors),
                        )
                    else:
                        _flash("success" if outcome["created"] else "info", head)
                    st.rerun()
    elif finding["status"] == "student_submitted":
        st.info("已提交，等待教师复核。教师复核前不能再次提交，历史说明不会被覆盖。")
    else:
        st.info("该问题已关闭，不再接受新的说明。")


# ---------------------------------------------------------------- 教师复核


def render_teacher_review_page(project_id: int, role: str) -> None:
    st.header("教师复核")
    st.caption(
        "演示模式：无登录、无用户隔离；角色切换只记录操作角色，不代表真实权限隔离。"
        "只有学生正式提交说明后，教师才能复核。"
    )
    _render_flash()

    paper = paper_service.get_project_paper(project_id)
    document = paper["document"]
    if document is None:
        st.info("该项目尚未上传 DOCX。")
        return

    st.subheader("两种一致性（独立）")
    st.write(
        {
            "正文引用一致性": document["citation_sync"],
            "参考文献章节一致性": document["reference_list_sync"],
        }
    )
    st.caption(
        "两种状态严格独立：任一为 unknown 时不得视为通过；本页不改变这两种状态。"
    )

    pending = review_flow_service.pending_findings(
        project_id, document_id=document["id"]
    )
    if not pending:
        st.info("当前没有待复核的问题。学生提交说明后才会出现在这里。")
        return

    st.subheader("待复核清单")
    st.dataframe(_finding_rows(pending), use_container_width=True, hide_index=True)

    options = {
        f"#{item['id']} "
        f"{review_flow_service.SIGNAL_LABELS.get(item['signal_type'], item['signal_type'])}"
        f" · {finding_service.location_label(item)}": item["id"]
        for item in pending
    }
    selected_label = st.selectbox("选择要复核的问题", list(options))
    detail = review_flow_service.finding_detail(options[selected_label])
    if detail is None:
        st.error("问题记录不存在，请刷新页面。")
        return

    st.subheader("问题与证据")
    _render_finding_body(detail)
    _render_historical_version_notice(detail)
    document_info = detail.get("document") or {}
    st.caption(
        f"所属文档版本：#{document_info.get('id')} · {document_info.get('original_filename')} · "
        f"解析状态 {document_info.get('parse_status')}"
    )

    st.subheader("学生说明与历史复核")
    _render_review_timeline(detail)

    target = detail.get("pending_response")
    if target is None:
        st.warning("该问题当前没有待复核的学生回应，无法提交结论。")
        return

    st.subheader("提交复核结论")
    if _public_demo():
        st.info("公开演示模式（只读）：提交教师复核结论已禁用；上方展示的是演示数据中已保存的复核记录。")
        return
    st.markdown(
        f"本次复核针对：**第 {target['round_no']} 轮学生说明**（review #{target['id']}）"
    )
    labels = list(review_flow_service.CONCLUSION_LABELS.items())
    with st.form(f"teacher_decision_{detail['finding']['id']}_{target['id']}"):
        choice = st.selectbox(
            "复核结论",
            [f"{value}" for _, value in labels],
            index=2,
        )
        reason = st.text_area("复核意见/理由（cleared / confirmed 必填）", height=120)
        st.caption(
            "结论映射：该条已清除 → closed_cleared；该条问题成立 → closed_confirmed；"
            "需要补充说明 → awaiting_supplement（学生可再次提交一轮说明）；"
            "仅针对该条 Finding，不代表论文整体通过。"
        )
        decided = st.form_submit_button("提交结论", type="primary")
    if decided:
        conclusion = dict((value, key) for key, value in labels)[choice]
        try:
            outcome = review_service.append_teacher_decision(
                finding_id=detail["finding"]["id"],
                conclusion=conclusion,
                reason=reason,
                in_response_to_review_id=target["id"],
                operator_label=f"{role}:demo",
            )
        except review_service.ReviewError as exc:
            st.error(f"提交失败（未写入任何记录）：{exc}")
        else:
            if outcome["created"]:
                _flash(
                    "success",
                    "复核已提交；当前状态："
                    + review_flow_service.STATUS_LABELS.get(
                        outcome["finding_status"], outcome["finding_status"]
                    ),
                )
            else:
                _flash("info", "该结论已存在（同一提交），未重复写入。")
            st.rerun()


# ---------------------------------------------------------------- 证据报告


def _report_download_key(project_id: int) -> str:
    return f"report_download_{int(project_id)}"


def render_report_page(project_id: int) -> None:
    st.header("证据报告")
    st.markdown(
        "报告是**自包含的固定 HTML 快照**：生成时把文档、核验、审查证据、回应、结论与时间线"
        "固化进文件，之后打开不读取最新数据库，新增回应或结论不会改变既有快照。"
    )
    st.caption(
        "生成后可用下方「历史快照」列表打开、校验与下载；"
        "历史快照只读，校验不修改文件，也不改动不可变记录。"
    )

    try:
        preview = report_service.preview_report(project_id)
    except report_service.ReportError as exc:
        st.error(f"无法读取报告预览：{exc}")
        return

    document = preview["document"]
    if document is None:
        st.info("该项目尚未上传 DOCX，无法生成证据报告。")
        st.button("去上传论文", on_click=go, args=("论文上传",))
        return

    st.subheader("文档与两种一致性")
    st.write(
        {
            "document_id": document["id"],
            "原始文件名": document["original_filename"],
            "documents.sha256（内容标识，非版本号）": document["sha256"],
            "解析状态": document["parse_status"],
            "正文引用一致性": preview["citation_sync"],
            "参考文献章节一致性": preview["reference_list_sync"],
            "事件水位（reviews.id）": preview["watermark"],
        }
    )

    gate = preview["gate"]
    st.subheader("报告门禁（PDR 12.6）")
    st.dataframe(
        [
            {
                "门禁": item["gate"],
                "条件": item["name"],
                "结果": "通过" if item["passed"] else "不通过",
                "说明": item["detail"],
            }
            for item in gate["items"]
        ],
        use_container_width=True,
        hide_index=True,
    )
    if gate["status"] == "final":
        st.success(
            f"拟定报告状态：{gate['status_label']}（G1–G7 七条门禁全部通过；不代表审核结论）"
        )
        st.caption(report_service.REPORT_FINAL_MEANING_TEXT)
    else:
        st.warning(
            f"拟定报告状态：{gate['status_label']}；未通过门禁：{'、'.join(gate['blocking'])}。"
            "草稿必须如实标明不满足项，不能当作终版使用。"
        )
        st.caption(report_service.REPORT_DRAFT_MEANING_TEXT)
    st.caption("报告状态只表示门禁结论，不得被当作审核结论或机构认可。")
    for note in gate["notes"]:
        st.info(note)

    st.subheader("状态维度（三者互不等价）")
    st.dataframe(
        view_models.report_status_dimension_rows(
            gate["status"],
            preview.get("verification_summary"),
            preview.get("workflow_summary"),
        ),
        use_container_width=True,
        hide_index=True,
    )
    verification_summary = preview.get("verification_summary") or {}
    if verification_summary.get("zero_references"):
        st.info(report_service.ZERO_REFERENCES_TEXT)
    elif verification_summary.get("legacy_count"):
        st.warning(
            f"文献核验遗留 {verification_summary['legacy_count']} 条："
            f"非 matched {verification_summary['non_matched_count']} 条、"
            f"未核验 {verification_summary['unverified_count']} 条、"
            f"缓存/非实时来源回退 {verification_summary['cache_fallback_count']} 条。"
            "这些状态与报告状态互不等价，不会因报告为终版而消失。"
        )
        st.dataframe(
            view_models.verification_legacy_rows(verification_summary),
            use_container_width=True,
            hide_index=True,
        )

    band = gate.get("coverage_band")
    if preview.get("limited_coverage"):
        st.warning(report_service.LIMITED_COVERAGE_BANNER)
    elif band == report_service.G1_BAND_C:
        st.error(report_service.INSUFFICIENT_COVERAGE_BANNER)

    batch = preview.get("batch")
    if batch is None:
        st.info(
            "当前没有核验批次：G6 不通过（报告生成不会创建批次，"
            "请在“文献编辑与核验”页显式开始本轮核验）。"
        )
    else:
        facts = preview.get("batch_facts") or {}
        st.caption(
            f"当前核验批次 #{batch['id']}｜{batch['batch_status']}｜"
            f"total {batch['total_refs']}（重算 {facts.get('total_refs')}）｜"
            f"done {batch['done_refs']}（重算 {facts.get('done_refs')}）｜"
            f"failed {batch['failed_refs']}（重算 {facts.get('failed_refs')}）｜"
            f"unresolved {batch['unresolved_failures']}"
            f"（重算 {facts.get('unresolved_failures')}）"
        )

    counts = preview["counts"]
    st.caption(
        f"有效文献 {counts['references']} 条；审查提示 {counts['findings']} 条"
        f"（未关闭 {counts['findings_unresolved']} 条）；"
        f"回应/结论 {counts['reviews']} 条；附件 {counts['attachments']} 个。"
    )

    st.divider()
    if _public_demo():
        st.info(
            "公开演示模式（只读）：生成新的报告快照已禁用。"
            "请在下方「历史快照」中打开、校验并下载演示数据中已有的终版报告。"
        )
    elif st.button("生成证据报告快照", type="primary"):
        try:
            result = report_service.generate_report(project_id)
        except report_service.ReportError as exc:
            st.session_state.pop(_report_download_key(project_id), None)
            st.error(f"生成失败（未登记任何快照记录）：{exc}")
        else:
            st.session_state[_report_download_key(project_id)] = {
                "snapshot_id": result["snapshot_id"],
                "snapshot_path": result["snapshot_path"],
                "sha256": result["sha256"],
                "generated_at": result["generated_at"],
                "status_label": result["status_label"],
                "content": result["content"],
                "warnings": result["warnings"],
            }
            st.success(
                f"已生成快照 #{result['snapshot_id']}（{result['status_label']}）："
                f"{result['snapshot_path']}"
            )

    saved = st.session_state.get(_report_download_key(project_id))
    if saved and not _public_demo():
        st.download_button(
            "下载报告快照（HTML）",
            data=saved["content"],
            file_name=f"paperproof-report-{project_id}-{saved['snapshot_id']}.html",
            mime="text/html",
            key=f"report_download_button_{project_id}",
        )
        st.caption(
            f"快照 #{saved['snapshot_id']} · {saved['status_label']} · "
            f"生成时间 {saved['generated_at']} · sha256 {saved['sha256']}"
        )
        for warning in saved["warnings"]:
            st.warning(warning)

        check = report_service.read_snapshot(saved["snapshot_id"])
        if check["status"] == report_service.SNAPSHOT_STATUS_OK:
            st.caption("完整性复核：文件与记录一致（重新读取原快照校验通过）。")
        else:
            st.error(check["message"])

    _render_report_history(project_id)

    st.subheader("边界与限制")
    st.info(report_service.B_LINE_NO_FINGERPRINT_DISCLOSURE)
    st.markdown(report_service.BOUNDARY_TEXT)


def _render_report_history(project_id: int) -> None:
    """历史快照：状态一律来自实际文件校验，异常快照禁止打开或下载。"""

    st.divider()
    st.subheader("历史快照（只读）")
    st.caption(
        "列表中每个状态都由本次实际读取文件并比对 SHA-256 得出；"
        "未通过校验的快照不会显示为正常，也不会提供打开或下载入口。"
    )
    st.caption(
        "历史快照保持生成时的原始内容，不重算、不改写；"
        "「报告状态」只表示当时门禁结论，不等于全部文献已确认匹配、"
        "不等于没有遗留事项，也不是学校或任何机构的审核结论。"
    )

    audit = report_service.audit_snapshots(project_id)
    snapshots = audit["snapshots"]
    if not snapshots:
        st.caption("该项目尚无报告快照。")
        return

    st.dataframe(
        [
            {
                "快照": f"#{item['id']}",
                "生成时间（UTC）": item["generated_at"],
                "报告状态": report_service.REPORT_STATUS_LABELS.get(
                    item["report_status"], item["report_status"]
                ),
                "事件水位": item["review_event_watermark"],
                "所属文档版本": (
                    "当前版本" if item["belongs_to_current_version"] else item["version_message"]
                ),
                "校验状态": item["status_label"],
                "文件": item["snapshot_path"],
            }
            for item in snapshots
        ],
        use_container_width=True,
        hide_index=True,
    )

    abnormal = [item for item in snapshots if item["status"] != report_service.SNAPSHOT_STATUS_OK]
    if abnormal:
        st.error(
            f"有 {len(abnormal)} 个快照未通过文件校验：以下内容均为「快照异常，非原报告」，"
            "不得作为正常报告使用或下载。"
        )
        for item in abnormal:
            st.error(
                f"快照 #{item['id']}｜{item['status_label']}｜{item['snapshot_path']}\n\n"
                f"{item['message']}"
            )

    orphans = audit["orphan_files"]
    if orphans:
        st.warning(
            "检测到有文件无记录的候选孤立快照文件（未删除、未合并，需人工确认）："
            + "、".join(orphans)
        )

    healthy = [
        item for item in snapshots if item["status"] == report_service.SNAPSHOT_STATUS_OK
    ]
    if not healthy:
        st.info("当前没有通过校验的快照可供打开或下载。")
        return

    labels = {
        item["id"]: (
            f"#{item['id']} · {item['generated_at']} · "
            f"{report_service.REPORT_STATUS_LABELS.get(item['report_status'], item['report_status'])}"
        )
        for item in healthy
    }
    selected = st.selectbox(
        "选择要查看的历史快照（仅列出通过校验的快照）",
        options=[item["id"] for item in healthy],
        format_func=lambda value: labels.get(value, f"#{value}"),
        key=f"report_history_select_{project_id}",
    )
    if selected is None:
        return

    check = report_service.read_snapshot(selected)
    if check["status"] != report_service.SNAPSHOT_STATUS_OK:
        st.error(f"{check['message']}（快照 #{selected}）")
        return

    st.caption(
        f"校验通过：实际文件 SHA-256 = {check['sha256']}，与记录一致。"
        "打开与校验均不会修改文件或不可变快照记录；"
        "展示的是原文件内容，不按当前数据重算或改写。"
    )
    st.download_button(
        "下载该历史快照（HTML）",
        data=check["content"],
        file_name=f"paperproof-report-{project_id}-{selected}.html",
        mime="text/html",
        key=f"report_history_download_{project_id}",
    )
    with st.expander("打开该历史快照（按原文件内容展示）", expanded=False):
        components.html(
            check["content"].decode("utf-8"),
            height=560,
            scrolling=True,
        )


# ---------------------------------------------------------------- 反馈


def render_feedback_page(project_id: int | None) -> None:
    st.header("反馈")
    st.markdown(
        "使用中遇到解析异常、结果看不懂或想要新功能，都可以在这里反馈；"
        "反馈会保存在运行环境中，供后续迭代参考。"
    )

    paper = None
    document = None
    if project_id is not None:
        try:
            paper = paper_service.get_project_paper(project_id)
            document = paper["document"]
        except Exception:  # noqa: BLE001 - 反馈页不因项目读取失败而阻断
            paper = None

    if document is not None:
        st.caption(
            f"当前上下文：项目 #{project_id}（{paper['project_title']}）｜"
            f"文档版本 #{document['id']}｜解析状态 {document['parse_status']}"
        )

    if _public_demo():
        st.info("公开演示模式（只读）：提交反馈已禁用（反馈会写入运行环境文件）。")
        return

    with st.form("feedback_form", clear_on_submit=True):
        category = st.selectbox("反馈类型", feedback_service.FEEDBACK_CATEGORIES)
        content = st.text_area(
            "反馈内容（必填，至少 5 个字符）",
            placeholder="例如：参考文献章节没有被识别出来，我的标题是“主要参考文献”。",
            height=160,
        )
        contact = st.text_input("联系方式（选填）", placeholder="邮箱 / 微信 / 其他")
        submitted = st.form_submit_button("提交反馈", type="primary")

    if submitted:
        try:
            record = feedback_service.submit_feedback(
                category,
                content,
                contact=contact,
                page="反馈",
                project_id=project_id,
                document_id=document["id"] if document else None,
            )
        except feedback_service.FeedbackError as exc:
            st.error(f"提交失败：{exc}")
        except Exception as exc:  # noqa: BLE001 - 落盘失败必须可读展示
            st.error(f"提交失败（未能保存）：{exc}")
        else:
            st.success("反馈已提交，感谢！")
            st.caption(f"反馈编号：{record['feedback_id']}｜提交时间（UTC）：{record['created_at']}")

    st.divider()
    st.caption(
        "提示：反馈内容只用于产品改进，不会用于学术判断；"
        "请不要在反馈中粘贴整篇论文全文。"
    )


# ---------------------------------------------------------------- 复用渲染


def _render_status(status: str, reason_code: str | None) -> None:
    display = view_models.status_display(status, reason_code=reason_code)
    text = f"{display['title']}（{status}）"
    if display["reason"]:
        text += f"\n\n原因：{display['reason']}"
    if display["tone"] == "green":
        st.success(text)
    elif display["tone"] == "red":
        st.error(text)
    else:
        st.info(text)


def _render_citation_details(detail: dict) -> None:
    if detail.get("stale"):
        st.info(detail.get("note") or "参考文献编号已变化，旧检查结果失效，请重新检查。")
        previous = detail.get("previous_counts") or {}
        if any(value is not None for value in previous.values()):
            st.caption(
                "失效前摘要（仅供参考）：引用出现 "
                f"{previous.get('occurrence_count', 0)} 次，未匹配 "
                f"{previous.get('dangling_occurrence_count', 0)} 次，未引用诊断 "
                f"{previous.get('uncited_reference_count', 0)} 条。"
            )
        previous_coverage = detail.get("previous_coverage") or {}
        st.caption(
            "旧检查覆盖状态："
            + ("充分" if previous_coverage.get("sufficient") else "不足或未记录")
            + "。诊断已过期，页面不据此判定覆盖不足，也不会显示为确定 finding。"
        )
        st.caption(
            "本检查只验证编号映射与机械一致性：不判断引用是否支持观点、不论证是否成立、"
            "不判断是否读过文献；仅识别方括号数字引用与上标数字引用，其他引用格式未覆盖。"
        )
        return

    counts = view_models.citation_counts(detail)
    st.write(
        f"引用出现 {counts['occurrence_count']} 次，涉及 {counts['distinct_reference_count']} 篇不同文献；"
        f"已匹配出现 {counts['matched_occurrence_count']} 次，涉及 {counts['distinct_matched_count']} 篇。"
    )
    st.caption(
        f"未匹配出现 {counts['dangling_occurrence_count']} 次（涉及 {counts['dangling_distinct_count']} 篇）；"
        f"未被正文引用的系统文献 {counts['uncited_reference_count']} 条。"
    )
    st.caption(
        f"其中上标数字引用 {detail.get('superscript_occurrence_count', 0)} 次；"
        f"上标片段未计入引用 {detail.get('superscript_signal_count', 0)} 处。"
    )

    coverage = detail.get("coverage") or {}
    warnings = view_models.citation_coverage_warnings(detail)
    if not coverage.get("sufficient", False):
        st.warning("；".join(warnings))
    else:
        st.caption("；".join(warnings))

    dangling_rows = view_models.citation_dangling_rows(detail)
    if dangling_rows:
        st.subheader("无法映射的正文引用")
        st.dataframe(dangling_rows, use_container_width=True, hide_index=True)
    else:
        st.caption("未发现无法映射的正文引用。")

    issue_rows = view_models.citation_issue_rows(detail)
    if issue_rows:
        st.subheader("引用标记解析提示")
        st.dataframe(issue_rows, use_container_width=True, hide_index=True)

    superscript_rows = view_models.superscript_signal_rows(detail)
    if superscript_rows:
        st.subheader("上标片段未计入引用的原因")
        st.caption("以下上标未生成正式引用（保守策略），因此相关文献只会列为候选。")
        st.dataframe(superscript_rows, use_container_width=True, hide_index=True)

    diagnostics = detail.get("diagnostics") or {}
    if diagnostics.get("no_citations_found"):
        st.info(
            diagnostics.get("no_citations_note")
            or "未检测到可识别的正文引用；不代表论文没有引用，需人工确认引用格式。"
        )

    uncited_status = detail.get("uncited_status") or "insufficient_information"
    summary = view_models.citation_uncited_counts(detail)
    confirmed_rows = view_models.citation_confirmed_rows(detail)
    candidate_rows = view_models.citation_candidate_rows(detail)
    invalid_rows = view_models.citation_invalid_rows(detail)

    if uncited_status == "no_uncited_references":
        st.subheader("未被正文引用的系统文献（独立诊断）")
        st.caption("在已扫描范围与支持格式内，未发现未被引用的有效文献。")
        st.caption(
            f"机器确认 0 条；候选 0 条；已引用 {summary.get('cited', 0)} 条；"
            f"无效 {summary.get('invalid', 0)} 条。"
        )
    elif uncited_status == "insufficient_information" and summary.get("total", 0) == 0:
        st.subheader("未引用文献判定")
        st.info("无有效参考文献，无法评估。")
    elif uncited_status == "insufficient_information" and summary.get("invalid", 0) == summary.get("total", 0):
        st.subheader("未引用文献判定")
        st.info("参考文献条目均无效，无法评估。")
        if invalid_rows:
            st.dataframe(invalid_rows, use_container_width=True, hide_index=True)
    else:
        st.subheader("已确认未被正文引用（独立诊断）")
        if confirmed_rows:
            st.dataframe(confirmed_rows, use_container_width=True, hide_index=True)
        else:
            st.caption("暂无已确认未被正文引用的有效文献。")

        st.subheader("待确认候选（不构成结论）")
        if candidate_rows:
            st.dataframe(candidate_rows, use_container_width=True, hide_index=True)
        else:
            st.caption("无待确认候选。")

        if invalid_rows:
            st.subheader("无效参考文献（未参与判定）")
            st.dataframe(invalid_rows, use_container_width=True, hide_index=True)

        explanation_connected = (
            (detail.get("explanation_link") or {}).get("connected") is True
        )
        counts_text = (
            f"机器确认 {summary.get('confirmed', 0)} 条；候选 {summary.get('candidate', 0)} 条；"
            f"已引用 {summary.get('cited', 0)} 条；无效 {summary.get('invalid', 0)} 条。"
        )
        if explanation_connected:
            counts_text += f"已说明 {summary.get('explained', 0)} 条（不改变机器事实）。"
        st.caption(counts_text)

    if uncited_status == "confirmed":
        st.caption("该项仅作为诊断信息，不影响 citation_sync；是否存在问题需人工判断。")
    elif uncited_status == "coverage_insufficient":
        st.subheader("可能未被正文引用的系统文献（覆盖不足）")
        st.warning(
            "覆盖不足，无法断言这些文献未被引用；按方案 C 仅列入候选，不写入 findings 表。"
        )
    elif uncited_status == "no_recognizable_citations":
        st.subheader("无法确认是否未被引用（未检测到可识别引用）")
        st.warning(
            "未检测到可识别的方括号或上标数字引用，无法断言这些文献未被引用；"
            "可能为作者—年份或其他不受支持的格式，仅列入候选，不写入 findings 表。"
        )
    elif uncited_status == "numbering_unreliable":
        st.subheader("可能未被正文引用的系统文献（编号信息不可靠）")
        st.warning(
            "系统编号信息不可靠，无法确认这些文献是否未被引用；暂仅列入候选，不写入 findings 表（口径待定）。"
        )
    elif uncited_status == "mapping_uncertain":
        st.subheader("可能未被正文引用的系统文献（存在无法映射的引用）")
        st.warning(
            "正文存在无法映射的引用编号，可能指向这些文献；仅列入候选，不写入 findings 表。"
        )
    elif uncited_status == "unsupported_citation_formats":
        st.subheader("可能未被正文引用的系统文献（存在未支持引用格式）")
        st.warning(
            "正文存在作者—年份、上标等未支持引用格式，无法确认这些文献是否未被引用；"
            "仅列入候选，不写入 findings 表。"
        )
    elif uncited_status == "citation_parse_uncertain":
        st.subheader("可能未被正文引用的系统文献（引用解析不完整）")
        st.warning(
            "引用标记解析不完整，无法确认这些文献是否未被引用；暂仅列入候选，不写入 findings 表。"
        )
    elif uncited_status == "no_uncited_references":
        if not detail.get("review_adequate", False):
            st.warning("扫描或格式存在限制，上述结论仅覆盖已扫描范围，不构成绝对保证。")
    elif uncited_status == "insufficient_information":
        reason = detail.get("uncited_reason")
        if reason == "review_not_adequate":
            st.info("有效文献均已引用，但扫描或格式条件不完整，无法形成完整结论。")
        elif reason == "invalid_reference_present":
            st.info("存在无效参考文献条目，无法形成完整结论。")
        else:
            st.info("当前信息不足，无法形成完整的未引用判定。")
    else:
        st.warning(
            "引用标记解析不完整，无法确认这些文献是否未被引用；暂仅列入候选，不写入 findings 表。"
        )

    if (detail.get("explanation_link") or {}).get("connected") is False:
        st.caption("说明功能尚未接入；本文不展示说明数量，也不据此推断“已排除说明”。")

    st.caption(
        "本检查只验证编号映射与机械一致性：不判断引用是否支持观点、不论证是否成立、"
        "不判断是否读过文献；仅识别方括号数字引用与上标数字引用，其他引用格式未覆盖。"
    )


def _render_differences(detail: dict) -> None:
    st.subheader("四类差异清单")
    groups = view_models.grouped_differences(detail)
    counts = view_models.category_counts(detail)
    labels = {
        "docx_only": "DOCX 多出",
        "system_only": "系统多出",
        "text_mismatch": "文本不一致",
        "unresolved": "无法唯一确定",
    }
    if not any(counts.values()):
        st.success("未发现四类差异（机械检查）。")
        return
    for key in ("docx_only", "system_only", "text_mismatch", "unresolved"):
        st.markdown(f"**{labels[key]}（{counts[key]} 条）**")
        items = groups.get(key, [])
        if not items:
            st.caption("无")
            continue
        for item in items:
            st.markdown(
                "\n".join(
                    [
                        f"- DOCX：{item.get('docx_text') or '—'}",
                        f"  - DOCX 编号/位置：{_docx_ref(item)}",
                        f"  - 系统：{item.get('system_text') or '—'}",
                        f"  - 系统编号：{item.get('system_seq_no') if item.get('system_seq_no') is not None else '—'}",
                        f"  - 差异类型：{item.get('category_label')}",
                        f"  - 配对依据：{item.get('basis_label')}",
                        f"  - 建议处理：{item.get('suggestion')}",
                    ]
                )
            )


def _docx_ref(item: dict) -> str:
    number = item.get("docx_number")
    position = item.get("docx_position")
    if number is None and position is None:
        return "—"
    if number is None:
        return f"位置 {position}"
    return f"[{number}]（位置 {position}）"


def _render_reference_actions(project_id: int, paper: dict, role: str) -> None:
    document = paper["document"]
    references = paper["references"]
    deleted = paper["deleted_references"]
    expected_updated_at = document["updated_at"]
    expected_seq_map = {row["id"]: row["seq_no"] for row in references}

    st.subheader("系统参考文献列表")
    st.caption("编号由系统维护；软删除、恢复与手动排序会触发全量重排并让旧检查结果失效。")
    if references:
        st.dataframe(
            view_models.reference_rows(references),
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("系统列表为空。")

    if _public_demo():
        st.info("公开演示模式（只读）：追加、软删除、手动排序与恢复已禁用。")
        return

    st.markdown("**末尾追加（快路径）**")
    with st.form("append_reference_form", clear_on_submit=True):
        raw_text = st.text_input("参考文献原文", placeholder="[n] 作者. 标题. 年份")
        doi = st.text_input("DOI（可选）", placeholder="10.1000/ABC")
        submitted = st.form_submit_button("追加到末尾")
    if submitted:
        try:
            result = reference_service.append_reference(
                document["id"],
                {"raw_text": raw_text, "doi": doi or None},
                role,
                expected_document_updated_at=expected_updated_at,
                expected_seq_map=expected_seq_map,
            )
        except Exception as exc:  # noqa: BLE001
            st.error(f"追加失败（已回滚）：{exc}")
        else:
            st.success(
                f"已追加到编号 {result['seq_no']}；已有编号未改动；"
                f"reference_list_sync={result['reference_list_sync']}"
            )
            st.rerun()

    if references:
        st.markdown("**软删除 / 手动排序（触发全量重排）**")
        options = {f"[{row['seq_no']}] {row['raw_text'][:40]}": row for row in references}
        selected_label = st.selectbox("选择条目", list(options.keys()))
        selected = options[selected_label]
        columns = st.columns(3)
        with columns[0]:
            if st.button("软删除该条目"):
                try:
                    reference_service.delete_reference(
                        document["id"],
                        selected["id"],
                        role,
                        expected_document_updated_at=expected_updated_at,
                        expected_seq_map=expected_seq_map,
                    )
                except Exception as exc:  # noqa: BLE001
                    st.error(f"删除失败（已回滚）：{exc}")
                else:
                    st.success("已软删除并完成全量重排")
                    st.rerun()
        with columns[1]:
            if st.button("上移一位", disabled=len(references) < 2 or selected["seq_no"] == 1):
                _reorder(document, references, selected, -1, role, expected_updated_at)
        with columns[2]:
            if st.button(
                "下移一位",
                disabled=len(references) < 2 or selected["seq_no"] == len(references),
            ):
                _reorder(document, references, selected, 1, role, expected_updated_at)

    if deleted:
        st.markdown("**恢复已删除条目（触发全量重排）**")
        deleted_options = {
            f"#{row['id']} {row['raw_text'][:40]}": row for row in deleted
        }
        deleted_label = st.selectbox("选择已删除条目", list(deleted_options.keys()))
        if st.button("恢复该条目"):
            try:
                reference_service.restore_reference(
                    document["id"],
                    deleted_options[deleted_label]["id"],
                    role,
                    expected_document_updated_at=expected_updated_at,
                    expected_seq_map=expected_seq_map,
                )
            except Exception as exc:  # noqa: BLE001
                st.error(f"恢复失败（已回滚）：{exc}")
            else:
                st.success("已恢复并完成全量重排")
                st.rerun()


def _reorder(document, references, selected, offset, role, expected_updated_at) -> None:
    ordered = [row["id"] for row in references]
    index = ordered.index(selected["id"])
    swap = index + offset
    ordered[index], ordered[swap] = ordered[swap], ordered[index]
    try:
        reference_service.reorder_references(
            document["id"],
            ordered,
            role,
            expected_document_updated_at=expected_updated_at,
            expected_seq_map={row["id"]: row["seq_no"] for row in references},
        )
    except Exception as exc:  # noqa: BLE001
        st.error(f"排序失败（已回滚）：{exc}")
    else:
        st.success("已手动排序并完成全量重排")
        st.rerun()


# ---------------------------------------------------------------- 文献编辑与核验


def _flash(kind: str, message: str, key: str = "ref_edit_flash") -> None:
    st.session_state[key] = (kind, message)


def _render_flash(key: str = "ref_edit_flash") -> None:
    payload = st.session_state.pop(key, None)
    if not payload:
        return
    kind, message = payload
    {"success": st.success, "warning": st.warning, "error": st.error}.get(
        kind, st.info
    )(message)


def render_reference_edit_page(project_id: int, role: str) -> None:
    st.header("文献编辑与核验")
    st.markdown(
        "逐条核对系统自动提取的参考文献，必要时人工修正书目字段，"
        "再用 Crossref / OpenAlex 做一次元数据核验。"
    )
    st.caption(
        "原始提取文本永久保留；人工修改只影响确认文本与书目字段。"
        "人工确认只代表你确认了当前书目信息，不代表证明文献存在、"
        "也不代表文献内容支持论文观点。"
    )
    _render_flash()

    paper = paper_service.get_project_paper(project_id)
    document = paper["document"]
    if document is None:
        st.info("该项目尚未上传 DOCX。")
        st.button("去上传论文", on_click=go, args=("论文上传",))
        return
    if document["parse_status"] == "failed":
        st.error("该版本解析失败，没有可编辑的参考文献。请重新上传可解析的 DOCX。")
        return

    references = reference_edit_service.list_references(document["id"])
    if not references:
        st.warning("该文档版本没有提取到参考文献，无法编辑或核验。")
        return

    states = verification_service.verification_states(document["id"])
    st.subheader("参考文献列表")
    st.dataframe(
        view_models.reference_edit_rows(references, states),
        use_container_width=True,
        hide_index=True,
    )
    st.caption(
        "“字段来源=自动提取”表示书目字段由系统推断，可能不准确；"
        "“确认状态”只对应当前内容，内容修改后会自动变为“确认已过期”。"
        "保存后系统会自动重算“参考文献章节一致性”；“正文引用一致性”基于原始提取文本与编号，"
        "不受人工编辑影响；已有核验结论会失效，需要重新核验。"
    )

    options = {
        f"#{row['seq_no']} {(row.get('raw_text') or '')[:40]}": row["id"]
        for row in references
    }
    selected_label = st.selectbox("选择要处理的文献", list(options))
    selected = next(row for row in references if row["id"] == options[selected_label])
    state = states.get(selected["id"]) or {}
    confirmation = selected.get("confirmation") or {}

    if confirmation.get("confirmed"):
        st.success(f"已确认（{confirmation.get('at')}，角色：{confirmation.get('role')}）")
    elif confirmation.get("stale"):
        st.warning("确认已过期：内容在确认后被修改，请重新确认。")
    else:
        st.info("该条尚未确认。")

    save_clicked = False
    confirm_clicked = False
    if _public_demo():
        st.markdown("**原始提取文本（只读，不会被覆盖）**")
        st.code(selected.get("raw_text") or "—", language=None)
        st.markdown("**当前书目字段（只读）**")
        st.write(
            {
                "确认文本": selected.get("confirmed_text") or selected.get("raw_text") or "",
                "标题": selected.get("title") or "—",
                "作者": selected.get("authors") or "—",
                "年份": selected.get("year") if selected.get("year") else "—",
                "期刊/出版": selected.get("venue") or "—",
                "DOI": selected.get("doi") or "—",
            }
        )
        st.info("公开演示模式（只读）：保存修改与确认书目信息已禁用。")
    else:
        with st.form(f"edit_reference_{selected['id']}"):
            st.markdown("**原始提取文本（只读，不会被覆盖）**")
            st.code(selected.get("raw_text") or "—", language=None)
            confirmed_text = st.text_area(
                "确认文本（参考文献列表展示与章节匹配使用）",
                value=selected.get("confirmed_text") or selected.get("raw_text") or "",
                height=90,
            )
            col1, col2 = st.columns(2)
            title = col1.text_input("标题", value=selected.get("title") or "")
            authors = col2.text_input("作者", value=selected.get("authors") or "")
            col3, col4, col5 = st.columns(3)
            year_text = col3.text_input(
                "年份", value="" if not selected.get("year") else str(selected["year"])
            )
            venue = col4.text_input("期刊/出版", value=selected.get("venue") or "")
            doi = col5.text_input("DOI", value=selected.get("doi") or "")
            save_clicked = st.form_submit_button("保存修改")
            confirm_clicked = st.form_submit_button("确认当前书目信息")

    if save_clicked:
        try:
            year = int(year_text) if year_text.strip() else None
        except ValueError:
            st.error("年份必须是整数")
        else:
            try:
                outcome = reference_edit_service.save_and_reverify(
                    document["id"],
                    selected["id"],
                    confirmed_text=confirmed_text,
                    title=title,
                    authors=authors,
                    venue=venue,
                    year=year,
                    doi=doi,
                    actor_role=role,
                    expected_updated_at=selected["updated_at"],
                )
            except reference_edit_service.ReferenceEditError as exc:
                st.error(f"保存失败：{exc}")
            except Exception as exc:  # noqa: BLE001
                st.error(f"保存失败（已回滚）：{exc}")
            else:
                edited = outcome["edit"]
                changed = "、".join(edited.get("changed_fields") or []) or "无"
                prefix = (
                    f"已保存（修改字段：{changed}）。已重算参考文献章节一致性；"
                    "正文引用一致性不受影响。"
                )
                verification = outcome.get("verification")
                if outcome.get("verification_error"):
                    _flash(
                        "warning",
                        prefix
                        + "自动核验未能执行："
                        + outcome["verification_error"]
                        + "；已保存内容不受影响，可手动重试核验。",
                    )
                elif verification and verification.get("applied") is False:
                    _flash(
                        "warning",
                        prefix
                        + "核验期间该文献又被修改，本次核验结果未写入当前状态，请重新核验。",
                    )
                elif verification:
                    cached_note = "（本地缓存，非本次实时查询）" if verification.get("cached") else ""
                    _flash(
                        "success",
                        prefix
                        + f"已自动执行 {verification.get('source_name') or 'Crossref'} 核验："
                        + f"{verification.get('status_label')}{cached_note}。",
                    )
                else:
                    _flash("success", prefix + "未返回核验结果，请手动核验。")
                st.rerun()

    if confirm_clicked:
        try:
            reference_edit_service.confirm_reference_content(
                document["id"],
                selected["id"],
                actor_role=role,
                expected_updated_at=selected["updated_at"],
            )
        except reference_edit_service.ReferenceEditError as exc:
            st.error(f"确认失败：{exc}")
        except Exception as exc:  # noqa: BLE001
            st.error(f"确认失败（已回滚）：{exc}")
        else:
            _flash(
                "success",
                "已确认当前书目信息（不代表外部核验通过）。"
                "参考文献章节一致性已按当前确认文本重算。",
            )
            st.rerun()

    st.divider()
    st.subheader("外部元数据核验")
    st.caption(
        "核验只把本条目与 Crossref / OpenAlex 的公开记录做比对："
        "“未找到记录”不等于文献不存在；“匹配成功”也不等于内容支持论点。"
    )
    if _public_demo():
        st.info(
            "公开演示模式（只读）：执行外部元数据核验已禁用（不发起外部接口请求）；"
            "下方展示的是演示数据中已保存的核验结果。"
        )
    else:
        source = st.radio("核验来源", ["Crossref", "OpenAlex"], horizontal=True)
        if st.button("执行核验"):
            try:
                result = verification_service.verify_reference(
                    selected["id"], source_name=source, actor_role=role
                )
            except verification_service.VerificationError as exc:
                st.error(f"核验未执行：{exc}")
            except Exception as exc:  # noqa: BLE001
                st.error(f"核验失败：{exc}")
            else:
                _flash(
                    "success" if result["status"] == "matched" else "warning",
                    f"核验完成：{result['status_label']}"
                    + (f"（{result.get('reason')}）" if result.get("reason") else ""),
                )
                st.rerun()

    _render_verification_state(state)
    _render_batch_panel(project_id, document["id"], role)
    _render_confirmation_panel(document["id"], selected, role)


def _render_batch_panel(project_id: int, document_id: int, role: str) -> None:
    """核验批次入口（G6）：显式开始 / 结束本轮；报告生成绝不创建批次。"""

    st.divider()
    st.subheader("核验批次（G6）")
    summary = batch_service.current_batch_summary(document_id, project_id=project_id)
    if summary["integrity_error"]:
        st.error(
            f"批次数据完整性异常：同一文档存在 {summary['current_count']} 条 is_current=1 的批次；"
            "报告门禁 G6 会判不通过，只能出草稿。"
        )
    batch = summary["batch"]
    if batch is None:
        st.info("当前没有进行中的核验批次。G6 只认当前批次；未开始时 G6 不通过。")
    else:
        counts = summary["counts"] or {}
        st.write(
            {
                "批次": batch["id"],
                "状态": batch_service.BATCH_STATUS_LABELS.get(
                    batch["batch_status"], batch["batch_status"]
                ),
                "总文献数（行内 / 重算）": f"{batch['total_refs']} / {counts.get('total_refs')}",
                "已完成（行内 / 重算）": f"{batch['done_refs']} / {counts.get('done_refs')}",
                "失败（行内 / 重算）": f"{batch['failed_refs']} / {counts.get('failed_refs')}",
                "未解决失败（行内 / 重算）": (
                    f"{batch['unresolved_failures']} / {counts.get('unresolved_failures')}"
                ),
            }
        )
        missing = counts.get("missing_seq_nos") or []
        if missing:
            st.caption(
                "尚缺当前内容成功记录的文献："
                + "、".join(f"#{item}" for item in missing[:20])
            )
        st.caption(
            "计数以核验记录实时重算为准；行内计数与重算值不一致时 G6 判不通过。"
            "失败记录不会写成 not_found，也不会回写 references.match_status。"
        )

    if _public_demo():
        st.info("公开演示模式（只读）：开始/结束核验批次已禁用；上方为演示数据中已保存的批次状态。")
        return

    col_start, col_finish = st.columns(2)
    if col_start.button("开始本轮核验", type="primary"):
        try:
            opened = batch_service.start_batch(project_id, actor_role=role)
        except batch_service.BatchError as exc:
            st.error(f"无法开始本轮核验：{exc}")
        else:
            st.success(
                f"已开始核验批次 #{opened['id']}（状态 {opened['batch_status']}）；"
                "旧批次的 is_current 已降级，字段未改写。"
            )
            st.rerun()
    if batch is not None and col_finish.button("结束本轮核验"):
        try:
            finished = batch_service.finish_batch(batch["id"])
        except batch_service.BatchError as exc:
            st.error(f"无法结束本轮核验：{exc}")
        else:
            st.success(
                f"批次 #{finished['id']} 已结束："
                f"{batch_service.BATCH_STATUS_LABELS.get(finished['batch_status'], finished['batch_status'])}"
            )
            st.rerun()


def _render_confirmation_panel(document_id: int, selected: dict, role: str) -> None:
    """D7 B 线：机器结论人工复核（与内容确认严格分开）。"""

    st.divider()
    st.subheader("机器结论人工复核（D7 B 线）")
    st.caption(
        "这一块确认的是**机器核验结论**是否成立，不改写机器匹配结果，"
        "也不会让未核验的文献变成已核验。学生自述复核与教师复核都会记录角色，"
        "二者不做权限收紧，只在文案上区分。"
    )
    st.warning(confirmation_service.NO_FINGERPRINT_DISCLOSURE)
    report = confirmation_service.projection_report(document_id)
    if report["mismatches"]:
        st.warning(
            f"投影与确认历史不一致 {len(report['mismatches'])} 条（只报告、不改数据）；"
            "修复方式只能是追加一条新的确认事件。"
        )
        st.dataframe(
            [
                {
                    "编号": item["seq_no"],
                    "当前投影": item["stored_status"],
                    "历史最新": item["expected_status"],
                    "最新事件": item["latest_event_id"],
                }
                for item in report["mismatches"]
            ],
            use_container_width=True,
            hide_index=True,
        )
    history = confirmation_service.confirmation_history(document_id).get(selected["id"]) or []
    if history:
        st.caption(f"该文献已有 {len(history)} 条人工复核事件（追加式，不可修改）。")
    if selected.get("match_status") == "not_found":
        st.info(confirmation_service.NOT_FOUND_DISCLOSURE)
        return

    if _public_demo():
        st.info("公开演示模式（只读）：记录人工复核结论（D7 B 线）已禁用；上方仅展示已有确认历史。")
        return

    with st.form(f"confirm_machine_{selected['id']}"):
        status = st.selectbox(
            "人工结论（对应机器结论）",
            options=list(confirmation_service.VALID_CONFIRMED_STATUSES),
            format_func=lambda value: verification_service.STATUS_LABELS.get(value, value),
        )
        reason = st.text_area("理由（至少 10 个字符）", height=80)
        label = st.text_input(
            "操作者标签（demo 身份必须包含“演示”，不要填真实姓名）",
            value="演示-学生" if role == "student" else "演示-教师",
        )
        role_label = st.radio(
            "复核主体",
            options=["student", "teacher"],
            format_func=lambda value: "学生自述复核" if value == "student" else "教师复核",
            horizontal=True,
        )
        submitted = st.form_submit_button("记录人工复核结论")
    if submitted:
        try:
            outcome = confirmation_service.confirm_reference(
                selected["id"],
                confirmed_status=status,
                reason=reason,
                actor_label=label,
                actor_role=role_label,
                actor_mode="demo",
                expected_updated_at=selected["updated_at"],
            )
        except confirmation_service.ConfirmationError as exc:
            st.error(f"人工复核未记录：{exc}")
        else:
            if outcome["created"]:
                st.success("已记录人工复核结论（同时更新投影，同一事务）。")
            else:
                st.info("结论与当前状态相同，已按幂等处理，未新增记录。")
            st.rerun()


def _render_verification_state(state: dict) -> None:
    status = state.get("status") or "unverified"
    label = state.get("status_label") or "待核验"
    latest_success = state.get("latest_success")
    latest_failure = state.get("latest_failure")

    if status == "matched":
        st.success(f"核验状态：{label}")
    elif status in ("query_failed",):
        st.error(f"核验状态：{label}")
    elif status in ("inconsistent",):
        st.error(f"核验状态：{label}（外部记录与本地内容存在冲突字段）")
    elif status in ("needs_review", "not_found", "insufficient_information"):
        st.warning(f"核验状态：{label}")
    else:
        st.info(f"核验状态：{label}")

    if latest_success:
        st.caption(
            f"来源：{latest_success.get('source_name')}｜"
            f"方式：{state.get('source_type_label') or latest_success.get('source_type')}｜"
            f"查询时间（UTC）：{latest_success.get('query_time')}｜"
            f"候选 {latest_success.get('candidate_count')} 条"
        )
        if latest_success.get("source_type") in {"local_cache", "demo_data"}:
            st.warning(
                "本次核验方式为"
                + str(
                    verification_service.SOURCE_TYPE_LABELS.get(
                        latest_success.get("source_type"), latest_success.get("source_type")
                    )
                )
                + "：不是本次实时查询结果，不等同于实时接口结论。"
            )
        candidates = latest_success.get("candidates") or []
        if candidates:
            st.markdown("**外部记录（候选）**")
            st.dataframe(
                view_models.verification_candidate_rows(candidates),
                use_container_width=True,
                hide_index=True,
            )
        if latest_success.get("candidates") and status == "not_found":
            st.caption("外部接口返回了记录但均未达到匹配条件，按“未找到可确认记录”处理。")

    if latest_failure:
        st.error(
            "最近一次查询失败："
            f"{latest_failure.get('error_message') or latest_failure.get('error_code')}"
            f"（代码 {latest_failure.get('error_code')}）"
        )
        st.caption("查询失败不会改动已有核验结论，也不会影响上传、解析与引用检查。")

    records = state.get("records") or []
    if records:
        with st.expander(f"核验历史（{len(records)} 条，区分当前内容与历史结果）"):
            st.dataframe(
                view_models.verification_history_rows(records),
                use_container_width=True,
                hide_index=True,
            )

    conflicts = state.get("conflicts") or []
    if conflicts:
        st.markdown("**冲突字段（未覆盖本地数据）**")
        st.dataframe(
            view_models.verification_conflict_rows(conflicts),
            use_container_width=True,
            hide_index=True,
        )

    source_conflict = state.get("source_conflict") or []
    if source_conflict:
        detail = "；".join(
            f"{item.get('source')}="
            f"{verification_service.STATUS_LABELS.get(item.get('status'), item.get('status'))}"
            for item in source_conflict
        )
        st.caption(f"跨来源结论冲突（已按“仅候选记录”处理，需人工确认）：{detail}")
