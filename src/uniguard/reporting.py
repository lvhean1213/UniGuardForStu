import json
from .models import AuditReport
def report_as_markdown(report: AuditReport):
    lines=["# UniGuard 预审报告","",f"- 模式：`{report.mode}`",f"- 总体状态：**{report.status.value}**",f"- 检查时间：{report.created_at}","","## 已检查文件"]
    lines += [f"- {name}" for name in report.files_checked] or ["- 无"]
    lines += ["","## 检查结果"]
    for item in report.findings:
        lines += [f"### [{item.status.value}] {item.title}",f"- 编号：`{item.code}`",f"- 说明：{item.detail}"]
        if item.recommendation: lines.append(f"- 建议：{item.recommendation}")
        for ev in item.evidence: lines.append(f"- 证据：`{ev.file_name}` / {ev.locator}：{ev.excerpt}")
        lines.append("")
    lines += ["---","本报告仅用于提交前辅助检查，不构成学校或财务部门正式审核结论。签字、印章真实性及费用政策适用性须人工确认。"]
    return "\n".join(lines)
def report_as_json(report: AuditReport): return json.dumps(report.to_dict(),ensure_ascii=False,indent=2)
