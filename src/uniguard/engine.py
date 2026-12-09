from __future__ import annotations
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from .extraction import extract_all_fields
from .models import AuditReport, AuditStatus, Finding, ParsedDocument, aggregate_status
KEYWORDS={"发票":("发票","invoice","电子票据"),"付款凭证":("付款","支付记录","银行回单","支付凭证","payment"),"会议通知":("会议通知","邀请函","参会通知","conference notice"),"报销单":("报销单","费用报销","reimbursement form"),"行程单":("行程单","机票","火车票","高铁票","itinerary"),"成绩单":("成绩单","成绩证明","transcript"),"申请表":("申请表","申请书","application form"),"获奖证明":("获奖证明","获奖证书","award certificate")}
def _matches(req,docs):
    req=req.strip().lower()
    for doc in docs:
        hay=f"{doc.file_name}\n{doc.text}".lower()
        if req in hay: return True
        for canonical,words in KEYWORDS.items():
            if canonical.lower() in req and any(w.lower() in hay for w in words): return True
            if any(w.lower() in req for w in words) and any(w.lower() in hay for w in words): return True
    return False
def audit_submission(documents: list[ParsedDocument], required_documents: list[str]|None=None):
    findings=[]
    if not documents: findings.append(Finding("SG-INPUT-001",AuditStatus.FAIL,"未上传材料","请至少上传一份待检查文件。"))
    else:
        missing=[x for x in (required_documents or []) if x.strip() and not _matches(x,documents)]
        findings.append(Finding("SG-MISSING-001" if missing else "SG-MISSING-000",AuditStatus.FAIL if missing else AuditStatus.PASS,"缺少必需材料" if missing else "必需材料清单检查通过","未识别到："+"、".join(missing) if missing else f"已检查 {len(required_documents or [])} 项要求。", "请补充文件或修订材料名称。" if missing else ""))
        hashes={}
        for doc in documents:
            if doc.sha256: hashes.setdefault(doc.sha256,[]).append(doc.file_name)
        for names in hashes.values():
            if len(names)>1: findings.append(Finding("SG-DUPLICATE-001",AuditStatus.WARNING,"发现重复文件","、".join(names)))
        extract_all_fields(documents); seen={}
        for doc in documents:
            for field,values in doc.fields.items():
                for value in values: seen.setdefault(field,[]).append((doc,value))
        for field,values in seen.items():
            if len({v.value for _,v in values})>1:
                findings.append(Finding("SG-CONSISTENCY-001",AuditStatus.WARNING,f"跨文件字段不一致：{field}","；".join(f"{d.file_name}（{v.evidence.locator}）：{v.value}" for d,v in values),"请核对原始信息并统一文件。",[v.evidence for _,v in values]))
        if not any(x.code=="SG-CONSISTENCY-001" for x in findings): findings.append(Finding("SG-CONSISTENCY-000",AuditStatus.PASS,"跨文件字段一致性检查通过","当前支持的标签字段中未发现明确冲突。"))
        for doc in documents:
            if doc.file_type in {"png","jpg","jpeg","webp"}:
                findings.append(Finding("SG-IMAGE-001",AuditStatus.NEEDS_HUMAN_REVIEW,f"图片内容需要人工核验：{doc.file_name}",f"尺寸 {doc.metadata.get('width')} × {doc.metadata.get('height')} px；当前不验证图片文字、签字或印章真实性。"))
    return AuditReport("submission",aggregate_status(findings),findings,[d.file_name for d in documents])
def parse_money(value):
    cleaned=re.sub(r"[¥￥元人民币\s,，]","",str(value)); match=re.search(r"-?\d+(?:\.\d{1,2})?",cleaned)
    if not match: raise ValueError(f"无法识别金额：{value}")
    try: return Decimal(match.group()).quantize(Decimal("0.01"))
    except InvalidOperation as exc: raise ValueError(f"无效金额：{value}") from exc
def audit_reimbursement(documents,*,required_documents=None,declared_total=None,item_amounts=None,invoice_payment_pairs=None,conference_start=None,conference_end=None,stay_start=None,stay_end=None):
    base=audit_submission(documents,required_documents); findings=list(base.findings)
    if declared_total not in (None,""):
        if item_amounts:
            try:
                total=parse_money(declared_total); calculated=sum((parse_money(x) for x in item_amounts),Decimal("0.00"))
                mismatch=total!=calculated
                findings.append(Finding("RG-AMOUNT-001" if mismatch else "RG-AMOUNT-000",AuditStatus.FAIL if mismatch else AuditStatus.PASS,"报销总金额与明细合计不一致" if mismatch else "报销金额加总检查通过",f"填写：¥{total:.2f}；明细：¥{calculated:.2f}；差额：¥{total-calculated:.2f}。"))
            except ValueError as exc: findings.append(Finding("RG-AMOUNT-002",AuditStatus.NEEDS_HUMAN_REVIEW,"金额无法解析",str(exc)))
        else: findings.append(Finding("RG-AMOUNT-003",AuditStatus.WARNING,"尚未提供报销明细金额","无法执行自动加总。"))
    for i,(invoice,payment) in enumerate(invoice_payment_pairs or [],1):
        try:
            a,b=parse_money(invoice),parse_money(payment); same=a==b
            findings.append(Finding("RG-PAYMENT-000" if same else "RG-PAYMENT-001",AuditStatus.PASS if same else AuditStatus.NEEDS_HUMAN_REVIEW,f"第 {i} 笔发票与支付金额核验",f"发票：¥{a:.2f}；支付：¥{b:.2f}。"+("" if same else "请核对优惠、分笔支付或退款。")))
        except ValueError as exc: findings.append(Finding("RG-PAYMENT-002",AuditStatus.NEEDS_HUMAN_REVIEW,"发票/支付金额无法核验",str(exc)))
    try:
        cs,ce,ss,se=[date.fromisoformat(x) if isinstance(x,str) and x else x for x in (conference_start,conference_end,stay_start,stay_end)]
        if all((cs,ce,ss,se)):
            invalid=ce<cs or se<ss; outside=ss<cs or se>ce
            status=AuditStatus.FAIL if invalid else AuditStatus.NEEDS_HUMAN_REVIEW if outside else AuditStatus.PASS
            findings.append(Finding("RG-DATE-002" if invalid else "RG-DATE-001" if outside else "RG-DATE-000",status,"差旅日期范围核验",f"会议：{cs} 至 {ce}；住宿：{ss} 至 {se}。"+("日期区间无效。" if invalid else "住宿超出会议日期范围，请依据学校制度人工确认。" if outside else "住宿日期处于会议日期范围内。")))
    except (ValueError,TypeError) as exc: findings.append(Finding("RG-DATE-003",AuditStatus.NEEDS_HUMAN_REVIEW,"日期格式无法识别",str(exc)))
    return AuditReport("reimbursement",aggregate_status(findings),findings,[d.file_name for d in documents])
