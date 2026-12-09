from __future__ import annotations
import re
from collections import defaultdict
from .models import FieldValue, ParsedDocument
FIELD_LABELS={"姓名":("姓名","申请人","报销人","参会人","出行人","乘机人","旅客姓名"),"学号":("学号","学生学号"),"联系电话":("联系电话","手机号","手机号码"),"毕业时间":("毕业时间","预计毕业时间"),"项目名称":("项目名称","课题名称"),"项目编号":("项目编号","课题编号","经费编号"),"发票金额":("发票金额","价税合计","合计金额"),"支付金额":("支付金额","实付金额","付款金额"),"报销金额":("报销金额","申请报销金额"),"总金额":("总金额","费用合计","报销合计")}
def extract_fields(document: ParsedDocument):
    fields=defaultdict(list); labels={label:key for key,values in FIELD_LABELS.items() for label in values}
    for evidence in document.evidence_items:
        for label,canonical in labels.items():
            match=re.search(rf"(?:^|[\s|]){re.escape(label)}\s*[:：=＝]\s*([^|；;，,。]+)",evidence.excerpt)
            if match:
                value=re.sub(r"\s+","",match.group(1).strip(" ：:，,。;；"))
                if value and all(x.value!=value for x in fields[canonical]): fields[canonical].append(FieldValue(canonical,value,evidence))
    document.fields=dict(fields); return document.fields
def extract_all_fields(documents):
    for doc in documents: extract_fields(doc)
