# PaperProof 0.1 — 论文引用一致性检查（Streamlit 单入口）

import logging

import streamlit as st

import config
from database import db
from ui import views

logger = logging.getLogger(__name__)

st.set_page_config(
    page_title="PaperProof｜论文证据核验与审查复核平台",
    page_icon="📄",
    layout="wide",
)

# 自带只读演示：没有任何显式 PAPERPROOF_* 运行配置时，自动使用随仓库分发的演示库
# 与演示存储根，并进入只读公开演示模式（不创建目录、不连接正式库/正式 storage）。
if config.should_enter_bundled_demo():
    config.enter_bundled_demo_mode()

# 安全闸门：必须在创建任何目录、打开任何连接之前判定数据库与 storage 全子树。
# 未显式配置独立环境（或未显式确认正式数据）时直接给可读指引并停止，不静默回落。
try:
    startup_env = db.assert_runtime_environment_allowed("应用启动")
    config.ensure_directories()
except (db.DatabaseConfigurationError, config.StorageConfigurationError) as exc:
    logger.error("PaperProof 启动被拒绝：%s", exc)
    views.render_startup_configuration_blocked(str(exc), db.runtime_environment_status())
    st.stop()

# 启动预检：数据库不存在 / 版本落后 / 缺列时给出可操作提示，避免运行时 no such column。
db_status = db.probe_database()
if not db_status["ready"]:
    views.render_startup_blocked(db_status)
    st.stop()

real_db_active = (
    startup_env.get("db_identity") == db.DB_REAL
    and startup_env.get("real_db_acknowledged") is True
)
real_storage_active = (
    startup_env.get("storage_identity") == config.STORAGE_REAL
    and startup_env.get("real_storage_acknowledged") is True
)
if real_db_active:
    logger.warning(
        "PaperProof 正在操作正式数据库（%s=1 已显式确认）：%s",
        config.ALLOW_REAL_DB_ENV,
        startup_env.get("db_path"),
    )
if real_storage_active:
    logger.warning(
        "PaperProof 正在操作正式 storage（%s=1 已显式确认）：%s",
        config.ALLOW_REAL_STORAGE_ENV,
        startup_env.get("storage_dir"),
    )

st.sidebar.markdown("## PaperProof")
st.sidebar.caption("PaperProof 0.4")

public_demo = config.public_demo_enabled()
if public_demo:
    st.sidebar.warning("公开演示模式（只读）：写操作已禁用")

if "nav_page" not in st.session_state:
    st.session_state["nav_page"] = views.PAGES[0]

page = st.sidebar.radio("导航", views.PAGES, key="nav_page")

project_id = None
if page in views.PROJECT_PAGES:
    project_id = views.render_project_picker()
    views.render_create_project()

if public_demo:
    role = "student"
    st.sidebar.caption("公开演示模式：仅浏览、查看报告与下载已有报告；演示身份切换已禁用。")
else:
    role_label = st.sidebar.radio("演示身份（未认证）", ["学生", "教师"], horizontal=True)
    role = "student" if role_label == "学生" else "teacher"
    st.sidebar.caption("比赛演示模式：无登录、无用户隔离；教师身份仅用于记录操作角色。")
with st.sidebar.expander("运行环境"):
    st.caption(f"数据库：{db_status['path']}")
    st.caption(f"user_version：{db_status['user_version']}")
    st.caption(f"数据库身份：{startup_env.get('db_identity')}")
    st.caption(f"存储根：{startup_env.get('storage_dir')}")
    st.caption(f"存储身份：{startup_env.get('storage_identity')}")
    st.caption(
        "正式数据显式确认："
        f"数据库={startup_env.get('real_db_acknowledged')}"
        f"（{config.ALLOW_REAL_DB_ENV}） / "
        f"存储={startup_env.get('real_storage_acknowledged')}"
        f"（{config.ALLOW_REAL_STORAGE_ENV}）"
    )

if real_db_active or real_storage_active:
    targets = []
    if real_db_active:
        targets.append(f"正式数据库 {startup_env.get('db_path')}")
    if real_storage_active:
        targets.append(f"正式 storage {startup_env.get('storage_dir')}")
    st.warning(
        "警告：当前正在操作正式数据（"
        + "；".join(targets)
        + "）。已通过显式环境开关确认；这不是常规演示模式，请确认操作范围。"
    )

if page == "首页":
    views.render_home()
elif page == "反馈":
    views.render_feedback_page(project_id)
else:
    if project_id is None:
        st.title(page)
        st.info("请先在左侧创建或选择项目。")
        st.stop()
    if page == "论文上传":
        views.render_upload_page(project_id, role)
    elif page == "解析结果":
        views.render_parse_page(project_id)
    elif page == "引用一致性检查":
        views.render_check_page(project_id)
    elif page == "文献编辑与核验":
        views.render_reference_edit_page(project_id, role)
    elif page == "待核验问题（学生）":
        views.render_student_findings_page(project_id, role)
    elif page == "教师复核":
        views.render_teacher_review_page(project_id, role)
    elif page == "证据报告":
        views.render_report_page(project_id)
    else:
        views.render_result_page(project_id)
