import os
import streamlit as st
from uniguard.engine import audit_reimbursement,audit_submission
from uniguard.models import AuditStatus
from uniguard.parsers import DocumentParseError,parse_many
from uniguard.reporting import report_as_json,report_as_markdown
st.set_page_config(page_title="UniGuard | Campus Preflight",page_icon="🛡️",layout="wide")
st.title("🛡️ UniGuard")
st.caption("面向大学生与研究生的材料提交、科研报账预审助手 · MVP 0.1")
st.info("当前版本执行材料、字段、金额与日期检查；不验证公章真伪，也不替代学校财务审核。")
mode=st.sidebar.radio("检查场景",["材料提交预审","研究生报账预审"])
max_mb=int(os.getenv("UNIGUARD_MAX_UPLOAD_MB","20"))
files=st.file_uploader("上传本次要检查的材料",type=["pdf","docx","xlsx","csv","txt","md","png","jpg","jpeg","webp"],accept_multiple_files=True)
placeholder="申请表\n成绩单\n获奖证明" if mode=="材料提交预审" else "报销单\n发票\n付款凭证"
required=[x.strip() for x in st.text_area("必交材料清单（每行一项）",placeholder,value=placeholder).splitlines() if x.strip()]
args={}
if mode=="研究生报账预审":
    st.subheader("金额与日期核验（可选）"); c1,c2=st.columns(2)
    with c1:
        total=st.text_input("报销单填写总额"); amounts=st.text_input("逐项金额（逗号分隔）"); invoice=st.text_input("发票金额")
    with c2:
        payment=st.text_input("支付金额"); cs=st.text_input("会议开始日期 YYYY-MM-DD"); ce=st.text_input("会议结束日期 YYYY-MM-DD"); ss=st.text_input("住宿开始日期 YYYY-MM-DD"); se=st.text_input("住宿结束日期 YYYY-MM-DD")
    args={"declared_total":total or None,"item_amounts":[x.strip() for x in amounts.replace("，",",").split(",") if x.strip()],"invoice_payment_pairs":[(invoice,payment)] if invoice and payment else [],"conference_start":cs or None,"conference_end":ce or None,"stay_start":ss or None,"stay_end":se or None}
if st.button("开始预审",type="primary",disabled=not files,use_container_width=True):
    payload=[]
    for f in files:
        if len(f.getvalue())>max_mb*1024*1024: st.error(f"{f.name} 超过 {max_mb} MB 限制。"); st.stop()
        payload.append((f.name,f.getvalue()))
    try: docs=parse_many(payload)
    except DocumentParseError as exc: st.error(str(exc)); st.stop()
    report=audit_submission(docs,required) if mode=="材料提交预审" else audit_reimbursement(docs,required_documents=required,**args)
    st.session_state["report"]=report
report=st.session_state.get("report")
if report:
    st.divider(); labels={AuditStatus.PASS:st.success,AuditStatus.WARNING:st.warning,AuditStatus.FAIL:st.error,AuditStatus.NEEDS_HUMAN_REVIEW:st.warning}
    labels[report.status](f"总体状态：{report.status.value}")
    cols=st.columns(4)
    for col,status in zip(cols,AuditStatus): col.metric(status.value,report.counts[status.value])
    st.subheader("检查发现")
    for item in report.findings:
        with st.expander(f"{item.status.value} · {item.title}",expanded=item.status!=AuditStatus.PASS):
            st.write(item.detail)
            if item.recommendation: st.caption("建议："+item.recommendation)
            for ev in item.evidence: st.code(f"{ev.file_name} / {ev.locator}\n{ev.excerpt}")
    a,b=st.columns(2)
    a.download_button("下载 JSON",report_as_json(report),"uniguard_report.json","application/json",use_container_width=True)
    b.download_button("下载 Markdown",report_as_markdown(report),"uniguard_report.md","text/markdown",use_container_width=True)
