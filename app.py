import os

import streamlit as st

from uniguard.engine import audit_reimbursement, audit_submission
from uniguard.models import AuditStatus
from uniguard.parsers import DocumentParseError, parse_document, parse_many
from uniguard.policy_drafter import draft_rule_candidates, draft_rule_pack_yaml
from uniguard.reporting import report_as_json, report_as_markdown
from uniguard.rules import RulePackError, load_rule_pack

st.set_page_config(page_title="UniGuard | Campus Preflight", page_icon="🛡️", layout="wide")
st.title("🛡️ UniGuard")
st.caption("面向大学生与研究生的材料提交、科研报账预审助手 · MVP 0.2")
st.info(
    "当前版本支持材料清单、字段一致性、启发式材料分类、可配置规则包、金额与日期检查。"
    "规则包必须经人工对照学校现行制度确认；系统不验证公章真伪，也不替代学校财务审核。"
)

with st.sidebar:
    st.header("高校规则库")
    rule_pack_file = st.file_uploader(
        "加载规则包（YAML）", type=["yaml", "yml"], key="rule_pack_upload"
    )
    rule_pack = None
    if rule_pack_file:
        try:
            rule_pack = load_rule_pack(rule_pack_file.getvalue())
            if rule_pack.get("confirmed"):
                st.success(f"已加载：{rule_pack.get('name')}")
            else:
                st.warning("该规则包尚未人工确认，仅会提示待审核，不会执行其中的政策判断。")
        except RulePackError as exc:
            st.error(str(exc))

mode = st.sidebar.radio("检查场景", ["材料提交预审", "研究生报账预审"])
max_mb = int(os.getenv("UNIGUARD_MAX_UPLOAD_MB", "20"))
enable_ocr = st.checkbox(
    "尝试 OCR 识别扫描 PDF / 图片（需要安装 Tesseract 和中文语言包）",
    value=False,
)

st.subheader("一、待检查材料")
files = st.file_uploader(
    "上传本次要检查的材料",
    type=["pdf", "docx", "xlsx", "csv", "txt", "md", "png", "jpg", "jpeg", "webp"],
    accept_multiple_files=True,
    key="submission_files",
)
placeholder = (
    "申请表\n成绩单\n获奖证明"
    if mode == "材料提交预审"
    else "报销单\n发票\n付款凭证"
)
required = [
    item.strip()
    for item in st.text_area("必交材料清单（每行一项）", placeholder, key="required_docs").splitlines()
    if item.strip()
]

st.subheader("二、学校制度解析（可选）")
st.caption("上传财务制度或通知，系统只提取候选规则供你核对；不会把未经确认的文字直接当作学校政策。")
institution = st.text_input("学校 / 学院名称（用于规则包标注）", placeholder="例如：XX大学 XX学院")
policy_file = st.file_uploader(
    "上传学校制度文件", type=["pdf", "docx", "txt", "md"], key="policy_file"
)
if policy_file:
    try:
        policy_doc = parse_document(
            policy_file.name, policy_file.getvalue(), enable_ocr=enable_ocr
        )
        candidates = draft_rule_candidates(policy_doc.text, policy_file.name)
        if candidates:
            st.warning(f"提取到 {len(candidates)} 条候选规则，请逐条对照原文核验。")
            st.json(candidates)
            st.download_button(
                "下载候选规则包 YAML（默认未确认）",
                draft_rule_pack_yaml(
                    candidates, institution=institution, source_file=policy_file.name
                ),
                "uniguard_rule_pack_draft.yaml",
                "application/yaml",
                use_container_width=True,
            )
        else:
            st.info("暂未从可提取文本中发现支持的规则句式。扫描件可尝试启用 OCR，复杂条款仍需人工整理。")
    except DocumentParseError as exc:
        st.error(f"制度文件解析失败：{exc}")

args = {}
if mode == "研究生报账预审":
    st.subheader("三、金额与日期核验（可选）")
    left, right = st.columns(2)
    with left:
        total = st.text_input("报销单填写总额")
        amounts = st.text_input("逐项金额（逗号分隔）")
        invoice = st.text_input("发票金额")
    with right:
        payment = st.text_input("支付金额")
        conference_start = st.text_input("会议开始日期 YYYY-MM-DD")
        conference_end = st.text_input("会议结束日期 YYYY-MM-DD")
        stay_start = st.text_input("住宿开始日期 YYYY-MM-DD")
        stay_end = st.text_input("住宿结束日期 YYYY-MM-DD")
    args = {
        "declared_total": total or None,
        "item_amounts": [
            item.strip()
            for item in amounts.replace("，", ",").split(",")
            if item.strip()
        ],
        "invoice_payment_pairs": [(invoice, payment)] if invoice and payment else [],
        "conference_start": conference_start or None,
        "conference_end": conference_end or None,
        "stay_start": stay_start or None,
        "stay_end": stay_end or None,
    }

if st.button("开始预审", type="primary", disabled=not files, use_container_width=True):
    payload = []
    for uploaded in files:
        if len(uploaded.getvalue()) > max_mb * 1024 * 1024:
            st.error(f"{uploaded.name} 超过 {max_mb} MB 限制。")
            st.stop()
        payload.append((uploaded.name, uploaded.getvalue()))
    try:
        documents = parse_many(payload, enable_ocr=enable_ocr)
    except DocumentParseError as exc:
        st.error(str(exc))
        st.stop()

    if mode == "材料提交预审":
        report = audit_submission(documents, required, rule_pack=rule_pack)
    else:
        report = audit_reimbursement(
            documents, required_documents=required, rule_pack=rule_pack, **args
        )
    st.session_state["report"] = report

report = st.session_state.get("report")
if report:
    st.divider()
    labels = {
        AuditStatus.PASS: st.success,
        AuditStatus.WARNING: st.warning,
        AuditStatus.FAIL: st.error,
        AuditStatus.NEEDS_HUMAN_REVIEW: st.warning,
    }
    labels[report.status](f"总体状态：{report.status.value}")
    columns = st.columns(4)
    for column, status in zip(columns, AuditStatus):
        column.metric(status.value, report.counts[status.value])

    st.subheader("检查发现")
    for finding in report.findings:
        with st.expander(
            f"{finding.status.value} · {finding.title}",
            expanded=finding.status != AuditStatus.PASS,
        ):
            st.write(finding.detail)
            if finding.recommendation:
                st.caption("建议：" + finding.recommendation)
            for evidence in finding.evidence:
                st.code(
                    f"{evidence.file_name} / {evidence.locator}\n{evidence.excerpt}"
                )

    left, right = st.columns(2)
    left.download_button(
        "下载 JSON", report_as_json(report), "uniguard_report.json",
        "application/json", use_container_width=True,
    )
    right.download_button(
        "下载 Markdown", report_as_markdown(report), "uniguard_report.md",
        "text/markdown", use_container_width=True,
    )
