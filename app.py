import csv
import io
import json
import os

import streamlit as st

from uniguard.checklist import build_checklist, checklist_as_csv, checklist_as_markdown
from uniguard.engine import audit_reimbursement, audit_submission
from uniguard.evidence_viewer import render_evidence_preview
from uniguard.manual_review import confirm_invoice_payment_pair
from uniguard.models import AuditStatus, aggregate_status
from uniguard.reconciliation import extract_record
from uniguard.parsers import DocumentParseError, parse_document, parse_many
from uniguard.policy_drafter import draft_rule_candidates, draft_rule_pack_yaml
from uniguard.reporting import report_as_json, report_as_markdown
from uniguard.rules import RulePackError, load_rule_pack

st.set_page_config(page_title="UniGuard | Campus Preflight", page_icon="🛡️", layout="wide")
st.title("🛡️ UniGuard")
st.caption("面向大学生与研究生的材料提交、科研报账预审助手 · V0.7")
page = st.sidebar.radio("工作模式", ["项目报账工作台", "单次材料预审"], key="workspace_mode")
if page == "项目报账工作台":
    from uniguard.workspace_ui import render_workspace
    render_workspace()
    st.stop()

st.info(
    "当前版本支持材料清单、字段一致性、扫描件 OCR 辅助、票据字段人工修正及人工确认配对。"
    "所有自动识别与金额核对均为候选提示；规则包必须经人工确认，系统不替代学校财务审核。"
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
        "auto_reconcile": True,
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
    st.session_state["parsed_documents"] = documents
    st.session_state["required_documents"] = required
    st.session_state.pop("corrected_records", None)
    st.session_state.pop("corrected_invoice_fields", None)
    st.session_state.pop("manual_pair_confirmed", None)
    st.session_state.pop("manual_pair_invoice", None)
    st.session_state.pop("manual_pair_payment", None)
    st.session_state.pop("manual_pair_signature", None)
    if mode == "研究生报账预审":
        extracted = []
        for document_index, document in enumerate(documents, 1):
            record = extract_record(document)
            if record.category in {"invoice", "hotel_invoice", "payment_proof", "reimbursement_form", "conference_notice"}:
                amount_evidence = record.ev("amount")
                extracted.append({
                    "文件序号": document_index,
                    "来源文件": record.file_name,
                    "识别类型": record.category,
                    "金额": str(record.get("amount")) if record.get("amount") is not None else "",
                    "订单号": str(record.get("order_id") or ""),
                    "发票号码": str(record.get("invoice_id") or ""),
                    "开票日期": str(record.get("issue_date") or ""),
                    "购买方": str(record.get("buyer") or ""),
                    "销售方": str(record.get("seller") or ""),
                    "付款流水号": str(record.get("transaction_id") or ""),
                    "金额证据位置": amount_evidence[0].locator if amount_evidence else "",
                    "金额原文": amount_evidence[0].excerpt if amount_evidence else "",
                })
        st.session_state["extracted_records"] = extracted
    else:
        st.session_state["extracted_records"] = []
    st.session_state["report"] = report
    # Raw bytes are held only in this local Streamlit session to support evidence preview.
    st.session_state["preview_sources"] = {name: data for name, data in payload}
    st.session_state["duplicate_source_names"] = {name for name, _ in payload if sum(1 for other, _ in payload if other == name) > 1}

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

    if report.mode == "reimbursement":
        rows = st.session_state.get("extracted_records", [])
        if rows:
            st.subheader("票据字段人工复核")
            st.caption(
                "金额、订单号等字段可直接修正。文件名、识别类型及原始金额证据不可编辑；"
                "修正值只用于本次会话中的人工核对，不会改写原始文件。"
            )
            initial_rows = st.session_state.get("corrected_records", rows)
            edited = st.data_editor(
                initial_rows,
                key="corrected_invoice_fields",
                use_container_width=True,
                hide_index=True,
                disabled=["文件序号", "来源文件", "识别类型", "金额证据位置", "金额原文"],
                column_config={
                    "文件序号": st.column_config.NumberColumn("文件序号"),
                    "金额": st.column_config.TextColumn("金额（可修正）"),
                    "订单号": st.column_config.TextColumn("订单号（可修正）"),
                    "发票号码": st.column_config.TextColumn("发票号码（可修正）"),
                    "开票日期": st.column_config.TextColumn("开票日期（可修正）"),
                    "购买方": st.column_config.TextColumn("购买方（可修正）"),
                    "销售方": st.column_config.TextColumn("销售方（可修正）"),
                    "付款流水号": st.column_config.TextColumn("付款流水号（可修正）"),
                },
            )
            corrected = edited.fillna("").to_dict("records") if hasattr(edited, "to_dict") else edited
            st.session_state["corrected_records"] = corrected

            json_text = json.dumps(corrected, ensure_ascii=False, indent=2)
            csv_stream = io.StringIO(newline="")
            fieldnames = list(corrected[0].keys()) if corrected else []
            if fieldnames:
                writer = csv.DictWriter(csv_stream, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(corrected)
            export_left, export_right = st.columns(2)
            export_left.download_button(
                "下载修正后的字段 JSON", json_text, "uniguard_corrected_fields.json",
                "application/json", use_container_width=True,
            )
            export_right.download_button(
                "下载修正后的字段 CSV", "\ufeff" + csv_stream.getvalue(),
                "uniguard_corrected_fields.csv", "text/csv", use_container_width=True,
            )

            invoice_indices = [
                i for i, item in enumerate(corrected)
                if item.get("识别类型") in {"invoice", "hotel_invoice"}
            ]
            payment_indices = [
                i for i, item in enumerate(corrected)
                if item.get("识别类型") == "payment_proof"
            ]
            with st.expander("人工确认发票与付款凭证的对应关系", expanded=False):
                st.warning(
                    "系统不会自动决定两份材料属于同一笔交易。请先查看原始凭证，"
                    "再手动选择并勾选确认；即使金额一致，结果仍保留人工复核状态。"
                )
                if invoice_indices and payment_indices:
                    def pair_label(index):
                        item = corrected[index]
                        return (
                            f"#{item.get('文件序号')} {item.get('来源文件')} · 金额 {item.get('金额') or '未识别'}"
                            f" · 订单号 {item.get('订单号') or '未识别'}"
                        )

                    invoice_index = st.selectbox(
                        "选择发票", invoice_indices, format_func=pair_label,
                        key="manual_pair_invoice",
                    )
                    payment_index = st.selectbox(
                        "选择付款凭证", payment_indices, format_func=pair_label,
                        key="manual_pair_payment",
                    )
                    confirmed = st.checkbox(
                        "我已核对两份原始凭证，并确认它们属于同一笔交易",
                        key="manual_pair_confirmed",
                    )
                    pair_signature = json.dumps(
                        {
                            "invoice": corrected[invoice_index],
                            "payment": corrected[payment_index],
                            "confirmed": confirmed,
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                        default=str,
                    )
                    previous_signature = st.session_state.get("manual_pair_signature")
                    if previous_signature and previous_signature != pair_signature:
                        report.findings = [
                            item for item in report.findings
                            if not item.code.startswith("RG-MANUAL-PAIR-")
                        ]
                        report.status = aggregate_status(report.findings)
                        st.session_state["report"] = report
                        st.session_state.pop("manual_pair_signature", None)

                    if st.button("确认关联并核对金额", key="confirm_manual_pair"):
                        try:
                            finding = confirm_invoice_payment_pair(
                                corrected[invoice_index],
                                corrected[payment_index],
                                user_confirmed=confirmed,
                            )
                            report.findings = [
                                item for item in report.findings
                                if not item.code.startswith("RG-MANUAL-PAIR-")
                            ]
                            report.findings.append(finding)
                            report.status = aggregate_status(report.findings)
                            st.session_state["report"] = report
                            st.session_state["manual_pair_signature"] = pair_signature
                            st.success(f"{finding.title}：{finding.detail}")
                        except ValueError as exc:
                            st.error(str(exc))
                else:
                    st.info("至少需要识别出一份发票和一份付款凭证，才能进行人工配对核对。")
        else:
            st.info("当前未能识别出发票或付款凭证字段；请检查 OCR 状态或人工核对原件。")

        parsed_documents = st.session_state.get("parsed_documents", [])
        with st.expander("OCR 页面识别状态", expanded=False):
            any_ocr = False
            for document in parsed_documents:
                pages = document.metadata.get("ocr_pages", [])
                if pages:
                    any_ocr = True
                    st.caption(document.file_name)
                    st.dataframe(pages, use_container_width=True, hide_index=True)
                elif document.metadata.get("ocr_status"):
                    any_ocr = True
                    st.write(
                        f"{document.file_name}：{document.metadata.get('ocr_status')}"
                    )
            if not any_ocr:
                st.caption("当前文件未执行 OCR，或无需 OCR。")

        required_items = st.session_state.get("required_documents", [])
        checklist_rows = build_checklist(required_items, parsed_documents)
        with st.expander("报销材料清单导出", expanded=False):
            if checklist_rows:
                st.dataframe(checklist_rows, use_container_width=True, hide_index=True)
            else:
                st.info("尚未配置必交材料清单。")
            checklist_left, checklist_right = st.columns(2)
            checklist_left.download_button(
                "下载 Markdown 清单",
                checklist_as_markdown(required_items, parsed_documents),
                "uniguard_reimbursement_checklist.md",
                "text/markdown",
                use_container_width=True,
            )
            checklist_right.download_button(
                "下载 CSV 清单",
                checklist_as_csv(required_items, parsed_documents),
                "uniguard_reimbursement_checklist.csv",
                "text/csv",
                use_container_width=True,
            )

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

    st.subheader("证据定位与原文高亮")
    candidates = [(index, finding) for index, finding in enumerate(report.findings) if finding.evidence]
    if not candidates:
        st.caption("当前检查项没有可定位的文件证据。")
    else:
        choice = st.selectbox(
            "选择包含证据的检查项",
            options=list(range(len(candidates))),
            format_func=lambda index: f"{candidates[index][1].code} · {candidates[index][1].title}",
            key="evidence_finding_choice",
        )
        selected = candidates[choice][1]
        ev_index = st.selectbox(
            "选择证据来源",
            options=list(range(len(selected.evidence))),
            format_func=lambda index: (
                f"{selected.evidence[index].file_name} / {selected.evidence[index].locator}"
            ),
            key="evidence_source_choice",
        )
        evidence = selected.evidence[ev_index]
        st.code(f"{evidence.file_name} / {evidence.locator}\n{evidence.excerpt}")
        if evidence.file_name in st.session_state.get("duplicate_source_names", set()):
            st.warning("检测到重复文件名，无法唯一定位预览，请先为文件使用不同名称。")
        else:
            contents = st.session_state.get("preview_sources", {}).get(evidence.file_name)
            if contents:
                try:
                    preview = render_evidence_preview(evidence, contents)
                except (ValueError, RuntimeError, OSError) as exc:
                    st.warning(f"无法渲染该证据页面：{exc}")
                else:
                    if preview.image_png:
                        if preview.highlighted:
                            st.success(preview.message)
                        else:
                            st.info(preview.message)
                        st.image(
                            preview.image_png,
                            caption=f"{evidence.file_name} · {evidence.locator}",
                            use_container_width=True,
                        )
                    else:
                        st.caption(preview.message)
            else:
                st.caption("当前会话中未找到原始文件，无法生成可视化预览。")
