"""Exportable reimbursement material checklist helpers."""
from __future__ import annotations

import csv
import io

from .engine import matches_required_document
from .models import ParsedDocument


def build_checklist(
    required_documents: list[str], documents: list[ParsedDocument]
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for requirement in required_documents:
        name = requirement.strip()
        if not name:
            continue
        matched = [
            document.file_name
            for document in documents
            if matches_required_document(name, [document])
        ]
        rows.append({
            "必交材料": name,
            "检查状态": "已找到候选文件" if matched else "待补充",
            "候选文件": "；".join(matched),
            "说明": "候选匹配仍需人工确认材料内容及版本。" if matched else "当前上传材料中未找到匹配项。",
        })
    return rows


def checklist_as_markdown(
    required_documents: list[str], documents: list[ParsedDocument]
) -> str:
    rows = build_checklist(required_documents, documents)
    lines = [
        "# UniGuard 报销材料核对清单",
        "",
        "> 自动匹配仅用于提示；请人工核对文件内容、完整性、有效期和学校要求。",
        "",
        "| 必交材料 | 检查状态 | 候选文件 | 说明 |",
        "|---|---|---|---|",
    ]
    if rows:
        for row in rows:
            values = [row[key].replace("|", "\\|").replace("\\n", " ") for key in
                      ("必交材料", "检查状态", "候选文件", "说明")]
            lines.append("| " + " | ".join(values) + " |")
    else:
        lines.append("| 未配置 | 待补充 | | 尚未填写必交材料清单。 |")
    lines.extend(["", f"- 已上传文件数：{len(documents)}", ""])
    return "\\n".join(lines)


def checklist_as_csv(
    required_documents: list[str], documents: list[ParsedDocument]
) -> str:
    rows = build_checklist(required_documents, documents)
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(
        stream, fieldnames=["必交材料", "检查状态", "候选文件", "说明"]
    )
    writer.writeheader()
    writer.writerows(rows)
    return "\\ufeff" + stream.getvalue()
