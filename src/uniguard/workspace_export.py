"""Self-contained batch export with immutable source bytes and safe spreadsheet cells."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import zipfile

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

from .checklist import build_checklist, checklist_as_markdown
from .reporting import report_as_markdown
from .workspace import document_from_dict, money, report_from_dict


def safe_cell(value):
    if value is None:
        return ''
    text = ILLEGAL_CHARACTERS_RE.sub('', str(value))
    if text.lstrip().startswith(('=', '+', '-', '@')) or text.startswith(('\t', '\r', '\n')):
        return "'" + text
    return text


def rows_csv(rows, fields):
    output = io.StringIO(newline='')
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    for row in rows:
        writer.writerow({k: safe_cell(row.get(k, '')) for k in fields})
    return ('\ufeff' + output.getvalue()).encode('utf-8')


def export_batch(workspace, batch_id, *, include_originals=True):
    snapshot = workspace.snapshot(batch_id)
    docs = [document_from_dict(json.loads(d['parsed_json'])) for d in snapshot['documents']]
    checklist = build_checklist(json.loads(snapshot['batch']['required_json']), docs)
    expenses = [{**e, 'amount': money(e['amount_cents'])} for e in snapshot['expenses']]
    fields = ['id','category','description','amount','expense_date','invoice_id','document_id']
    output = io.BytesIO()
    manifest = []
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        def put(path, value):
            data = value.encode('utf-8') if isinstance(value, str) else value
            archive.writestr(path, data)
            manifest.append({'path': path, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)})
        for doc in snapshot['documents']:
            content = doc.pop('content')
            if include_originals:
                safe_name = re.sub(r'[^\w.\-\u4e00-\u9fff]', '_', doc['name'])[:150]
                doc['archive_path'] = f'materials/{doc["id"]}_{safe_name}'
                put(doc['archive_path'], content)
        put('batch.json', json.dumps(snapshot, ensure_ascii=False, indent=2))
        put('expenses.csv', rows_csv(expenses, fields))
        put('checklist.csv', rows_csv(checklist, ['必交材料','检查状态','候选文件','说明']))
        put('checklist.md', checklist_as_markdown(json.loads(snapshot['batch']['required_json']), docs))
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = '费用明细'
        sheet.append(fields)
        for expense in expenses:
            sheet.append([safe_cell(expense.get(k, '')) for k in fields])
        sheet.freeze_panes = 'A2'
        sheet.auto_filter.ref = sheet.dimensions
        for name, rows in [('材料清单', checklist), ('操作记录', snapshot['events'])]:
            sheet = workbook.create_sheet(name)
            if rows:
                headers = list(rows[0])
                sheet.append(headers)
                for row in rows:
                    sheet.append([safe_cell(row.get(k,'')) for k in headers])
                sheet.freeze_panes = 'A2'
        workbook_data = io.BytesIO()
        workbook.save(workbook_data)
        put('batch.xlsx', workbook_data.getvalue())
        if snapshot['reviews']:
            latest = snapshot['reviews'][-1]
            report = report_from_dict(json.loads(latest['report_json']))
            prefix = '' if snapshot['review_current'] else '> 注意：此报告已过期，批次内容已变更，必须重新预审。\n\n'
            put('review.md', prefix + report_as_markdown(report))
        put('README.txt', 'UniGuard V0.7 批次材料包\n'
            f'批次：{snapshot["batch"]["name"]}\n状态：{snapshot["batch"]["status"]}\n'
            f'当前内容版本：{snapshot["batch"]["revision"]}\n报告对应当前版本：{snapshot["review_current"]}\n'
            f'包含原始材料：{include_originals}\n'
            '金额币种为人民币，整数分保存在 batch.json。分类/月份统计依据费用日期。\n'
            '自动审核为辅助预审；approved/paid 为操作人登记状态，不代表系统验证财务真实性。\n'
            'batch.json 包含原始解析、修正字段、配对、多次预审和操作记录。\n'
            'manifest.json 提供文件完整性校验，非数字签名。\n')
        archive.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2))
    return output.getvalue()
