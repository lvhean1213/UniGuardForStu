"""Transactional multi-project reimbursement management (single trusted workspace)."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import asdict
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from .engine import audit_reimbursement
from .manual_review import confirm_invoice_payment_pair
from .models import AuditReport, AuditStatus, Evidence, FieldValue, Finding, ParsedDocument, aggregate_status
from .parsers import parse_document
from .reconciliation import extract_record
from .rules import load_rule_pack
from .storage import Database

COMMITTED = ('submitted', 'approved', 'paid')
TRANSITIONS = {
    'draft': {'submitted', 'cancelled'},
    'submitted': {'approved', 'rejected', 'cancelled'},
    'approved': {'paid', 'rejected', 'cancelled'},
    'rejected': {'draft', 'cancelled'},
    'paid': set(), 'cancelled': set(),
}
EDITABLE_FIELDS = {'amount', 'invoice_id', 'order_id', 'transaction_id', 'issue_date', 'buyer', 'seller', 'person'}


def now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


def uid():
    return uuid4().hex


def dumps(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def cents(value, *, positive=False):
    """Strict ledger input: never extract a substring or silently round money."""
    raw = str(value).strip()
    if not re.fullmatch(r'\d+(?:\.\d{1,2})?', raw):
        raise ValueError('金额必须为非负数字，最多两位小数（不含货币符号、逗号或公式）')
    try:
        amount = Decimal(raw) * 100
        if amount > 10**14 or (positive and amount <= 0):
            raise ValueError('金额超出支持范围或必须大于零')
        return int(amount)
    except InvalidOperation as exc:
        raise ValueError('无效金额') from exc


def money(value):
    return f'{Decimal(value) / 100:.2f}'


def required_text(value, label):
    value = str(value).strip()
    if not value or len(value) > 500:
        raise ValueError(f'{label}不能为空且不能超过 500 字符')
    return value


def document_from_dict(value):
    return ParsedDocument(
        value['file_name'], value['file_type'], value['text'],
        [Evidence(**ev) for ev in value['evidence_items']],
        {key: [FieldValue(v['field_name'], v['value'], Evidence(**v['evidence'])) for v in values]
         for key, values in value.get('fields', {}).items()},
        value.get('metadata', {}), value.get('sha256', ''),
    )


def report_from_dict(value):
    findings = [Finding(
        v['code'], AuditStatus(v['status']), v['title'], v['detail'],
        v.get('recommendation', ''), [Evidence(**ev) for ev in v.get('evidence', [])],
    ) for v in value['findings']]
    return AuditReport(value['mode'], AuditStatus(value['status']), findings, value['files_checked'], value['created_at'])


class Workspace:
    def __init__(self, path=None):
        self.db = Database(path)

    def _row(self, con, table, identifier):
        # table names are internal constants, never user input.
        row = con.execute(f'SELECT * FROM {table} WHERE id=?', (identifier,)).fetchone()
        if row is None:
            raise ValueError('记录不存在')
        return dict(row)

    def _event(self, con, project_id, batch_id, action, actor, detail):
        con.execute('INSERT INTO events(project_id,batch_id,action,actor,detail_json,created_at) VALUES(?,?,?,?,?,?)',
                    (project_id, batch_id, action, required_text(actor, '操作人'), dumps(detail), now()))

    def _editable(self, con, batch_id):
        batch = self._row(con, 'batches', batch_id)
        if batch['status'] != 'draft':
            raise ValueError('只有草稿批次可编辑；已退回批次需先重新打开')
        if self._row(con, 'projects', batch['project_id'])['archived']:
            raise ValueError('项目已归档')
        return batch

    def _touch(self, con, batch):
        con.execute('UPDATE batches SET revision=revision+1,updated_at=? WHERE id=?', (now(), batch['id']))

    def create_project(self, name, owner, budget, *, actor='local'):
        name, owner = required_text(name, '项目名称'), required_text(owner, '负责人')
        identifier, timestamp, amount = uid(), now(), cents(budget)
        with self.db.transaction(write=True) as con:
            con.execute('INSERT INTO projects VALUES(?,?,?,?,0,?,?)', (identifier, name, owner, amount, timestamp, timestamp))
            self._event(con, identifier, None, 'project.created', actor, {'name': name, 'budget_cents': amount})
        return identifier

    def list_projects(self, *, include_archived=True):
        with self.db.transaction() as con:
            return [dict(r) for r in con.execute('SELECT * FROM projects WHERE archived=0 OR ? ORDER BY created_at,id', (include_archived,))]

    def update_project(self, project_id, *, name, owner, budget, actor='local'):
        amount = cents(budget)
        name, owner = required_text(name, '项目名称'), required_text(owner, '负责人')
        with self.db.transaction(write=True) as con:
            old = self._row(con, 'projects', project_id)
            if old['archived']:
                raise ValueError('项目已归档')
            used = self._summary(con, project_id)['committed_cents']
            allocated = con.execute('SELECT COALESCE(SUM(limit_cents),0) FROM budgets WHERE project_id=?', (project_id,)).fetchone()[0]
            if amount < max(used, allocated):
                raise ValueError('总预算不能低于在途及已报销金额或分类预算合计')
            con.execute('UPDATE projects SET name=?,owner=?,budget_cents=?,updated_at=? WHERE id=?', (name, owner, amount, now(), project_id))
            self._event(con, project_id, None, 'project.updated', actor, {'before': old, 'name': name, 'owner': owner, 'budget_cents': amount})

    def archive_project(self, project_id, *, archived=True, actor='local'):
        with self.db.transaction(write=True) as con:
            self._row(con, 'projects', project_id)
            pending = con.execute("SELECT COUNT(*) FROM batches WHERE project_id=? AND status IN ('draft','submitted','approved','rejected')", (project_id,)).fetchone()[0]
            if archived and pending:
                raise ValueError('项目仍有未结束批次，不能归档')
            con.execute('UPDATE projects SET archived=?,updated_at=? WHERE id=?', (int(archived), now(), project_id))
            self._event(con, project_id, None, 'project.archived' if archived else 'project.reopened', actor, {})

    def set_budget(self, project_id, category, limit, *, actor='local'):
        category, amount = required_text(category, '预算分类'), cents(limit)
        with self.db.transaction(write=True) as con:
            project = self._row(con, 'projects', project_id)
            if project['archived']:
                raise ValueError('项目已归档')
            other = con.execute('SELECT COALESCE(SUM(limit_cents),0) FROM budgets WHERE project_id=? AND category!=?', (project_id, category)).fetchone()[0]
            spent = self._category_committed(con, project_id, category)
            if amount + other > project['budget_cents'] or amount < spent:
                raise ValueError('分类预算合计超出项目总预算，或低于该分类已占用金额')
            con.execute('INSERT INTO budgets VALUES(?,?,?) ON CONFLICT(project_id,category) DO UPDATE SET limit_cents=excluded.limit_cents', (project_id, category, amount))
            self._event(con, project_id, None, 'budget.updated', actor, {'category': category, 'limit_cents': amount})

    def create_batch(self, project_id, name, *, required=None, actor='local'):
        identifier, timestamp = uid(), now()
        name = required_text(name, '批次名称')
        required = self._requirements(required)
        with self.db.transaction(write=True) as con:
            if self._row(con, 'projects', project_id)['archived']:
                raise ValueError('项目已归档')
            con.execute('INSERT INTO batches(id,project_id,name,required_json,created_at,updated_at) VALUES(?,?,?,?,?,?)', (identifier, project_id, name, dumps(required), timestamp, timestamp))
            self._event(con, project_id, identifier, 'batch.created', actor, {'name': name, 'required': required})
        return identifier

    @staticmethod
    def _requirements(required):
        if required is None:
            return ['发票', '付款凭证', '报销单']
        if not isinstance(required, list) or any(not isinstance(x, str) for x in required):
            raise ValueError('材料清单必须为字符串列表')
        return list(dict.fromkeys(required_text(x, '材料名称') for x in required))

    def update_batch(self, batch_id, name, required, *, actor='local'):
        name, required = required_text(name, '批次名称'), self._requirements(required)
        with self.db.transaction(write=True) as con:
            batch = self._editable(con, batch_id)
            con.execute('UPDATE batches SET name=?,required_json=? WHERE id=?', (name, dumps(required), batch_id))
            self._touch(con, batch)
            self._event(con, batch['project_id'], batch_id, 'batch.updated', actor, {'name': name, 'required': required})

    def list_batches(self, project_id=None):
        with self.db.transaction() as con:
            return [dict(row) for row in con.execute('''SELECT b.*,COALESCE(SUM(e.amount_cents),0) AS total_cents
                FROM batches b LEFT JOIN expenses e ON e.batch_id=b.id
                WHERE (? IS NULL OR b.project_id=?) GROUP BY b.id ORDER BY b.created_at,b.id''', (project_id, project_id))]

    def add_documents(self, batch_id, files, *, enable_ocr=False, ocr_lang='chi_sim+eng', max_bytes=20*1024*1024, actor='local'):
        prepared = []
        for name, content in files:
            name = required_text(name, '文件名')
            if '/' in name or '\\' in name or any(ord(c) < 32 for c in name):
                raise ValueError('文件名不能包含路径或控制字符')
            if not isinstance(content, bytes) or len(content) > max_bytes:
                raise ValueError('文件内容无效或超过上传限制')
            doc = parse_document(name, content, enable_ocr=enable_ocr, ocr_lang=ocr_lang)
            prepared.append((uid(), name, content, doc))
        if not prepared:
            raise ValueError('请至少选择一份文件')
        try:
            with self.db.transaction(write=True) as con:
                batch = self._editable(con, batch_id)
                for identifier, name, content, doc in prepared:
                    con.execute('INSERT INTO documents VALUES(?,?,?,?,?,?,?)', (identifier, batch_id, name, doc.sha256, content, dumps(asdict(doc)), now()))
                self._touch(con, batch)
                self._event(con, batch['project_id'], batch_id, 'documents.added', actor, {'files': [{'id': i, 'name': n, 'sha256': d.sha256} for i,n,_,d in prepared]})
        except sqlite3.IntegrityError as exc:
            raise ValueError('批次内文件名或内容重复；本次上传未保存') from exc
        return [item[0] for item in prepared]

    def remove_document(self, batch_id, document_id, *, actor='local'):
        with self.db.transaction(write=True) as con:
            batch = self._editable(con, batch_id)
            doc = self._row(con, 'documents', document_id)
            if doc['batch_id'] != batch_id:
                raise ValueError('材料不属于当前批次')
            if con.execute('SELECT 1 FROM expenses WHERE document_id=?', (document_id,)).fetchone():
                raise ValueError('材料已关联费用，请先修改或移除费用')
            con.execute('DELETE FROM pairs WHERE invoice_document_id=? OR payment_document_id=?', (document_id, document_id))
            con.execute('DELETE FROM corrections WHERE document_id=?', (document_id,))
            con.execute('DELETE FROM documents WHERE id=?', (document_id,))
            self._touch(con, batch)
            self._event(con, batch['project_id'], batch_id, 'document.removed', actor, {'id': document_id, 'name': doc['name'], 'sha256': doc['sha256']})

    def save_expense(self, batch_id, *, category, description, amount, expense_date, invoice_id='', document_id=None, expense_id=None, actor='local'):
        amount = cents(amount, positive=True)
        category, description = required_text(category, '费用分类'), required_text(description, '费用说明')
        expense_date = date.fromisoformat(str(expense_date)).isoformat()
        invoice_id = str(invoice_id).strip().upper()
        if len(invoice_id) > 100:
            raise ValueError('发票号码过长')
        identifier = expense_id or uid()
        with self.db.transaction(write=True) as con:
            batch = self._editable(con, batch_id)
            if document_id and self._row(con, 'documents', document_id)['batch_id'] != batch_id:
                raise ValueError('不能关联其他批次的材料')
            if expense_id and self._row(con, 'expenses', expense_id)['batch_id'] != batch_id:
                raise ValueError('费用不属于当前批次')
            con.execute('''INSERT INTO expenses VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                category=excluded.category,description=excluded.description,amount_cents=excluded.amount_cents,
                expense_date=excluded.expense_date,invoice_id=excluded.invoice_id,document_id=excluded.document_id''',
                (identifier, batch_id, category, description, amount, expense_date, invoice_id, document_id))
            self._touch(con, batch)
            self._event(con, batch['project_id'], batch_id, 'expense.updated' if expense_id else 'expense.created', actor,
                        {'id': identifier, 'category': category, 'amount_cents': amount, 'invoice_id': invoice_id, 'document_id': document_id})
        return identifier

    def remove_expense(self, batch_id, expense_id, *, actor='local'):
        with self.db.transaction(write=True) as con:
            batch = self._editable(con, batch_id)
            expense = self._row(con, 'expenses', expense_id)
            if expense['batch_id'] != batch_id:
                raise ValueError('费用不属于当前批次')
            con.execute('DELETE FROM expenses WHERE id=?', (expense_id,))
            self._touch(con, batch)
            self._event(con, batch['project_id'], batch_id, 'expense.removed', actor, expense)

    def correct_document(self, batch_id, document_id, values, *, actor, reason):
        if not isinstance(values, dict) or set(values) - EDITABLE_FIELDS:
            raise ValueError('包含不支持的修正字段')
        values = {k: str(v).strip() for k, v in values.items()}
        if values.get('amount'):
            values['amount'] = money(cents(values['amount']))
        if values.get('issue_date'):
            date.fromisoformat(values['issue_date'])
        reason = required_text(reason, '修正原因')
        with self.db.transaction(write=True) as con:
            batch = self._editable(con, batch_id)
            if self._row(con, 'documents', document_id)['batch_id'] != batch_id:
                raise ValueError('材料不属于当前批次')
            previous = con.execute('SELECT values_json FROM corrections WHERE document_id=?', (document_id,)).fetchone()
            con.execute('INSERT INTO corrections VALUES(?,?,?,?,?) ON CONFLICT(document_id) DO UPDATE SET values_json=excluded.values_json,actor=excluded.actor,reason=excluded.reason,updated_at=excluded.updated_at',
                        (document_id, dumps(values), actor, reason, now()))
            # Confirmations are invalidated when either source changes.
            con.execute('DELETE FROM pairs WHERE invoice_document_id=? OR payment_document_id=?', (document_id, document_id))
            self._touch(con, batch)
            self._event(con, batch['project_id'], batch_id, 'document.corrected', actor, {'document_id': document_id, 'before': json.loads(previous[0]) if previous else {}, 'after': values, 'reason': reason})

    def _record(self, con, doc):
        parsed = document_from_dict(json.loads(doc['parsed_json']))
        record = extract_record(parsed)
        values = {k: str(v.value) for k, v in record.values.items()}
        correction = con.execute('SELECT * FROM corrections WHERE document_id=?', (doc['id'],)).fetchone()
        if correction:
            values.update(json.loads(correction['values_json']))
        ev = record.ev('amount')
        return {'document_id': doc['id'], 'category': record.category, 'values': values,
                'corrected': bool(correction), 'original': {k: str(v.value) for k,v in record.values.items()},
                'evidence': [asdict(e) for e in ev]}

    def confirm_pair(self, batch_id, invoice_id, payment_id, *, actor, confirmed=False):
        with self.db.transaction(write=True) as con:
            batch = self._editable(con, batch_id)
            docs = [self._row(con, 'documents', i) for i in (invoice_id, payment_id)]
            if any(d['batch_id'] != batch_id for d in docs):
                raise ValueError('配对材料必须属于当前批次')
            records = [self._record(con, d) for d in docs]
            if records[0]['category'] not in {'invoice','hotel_invoice'} or records[1]['category'] != 'payment_proof':
                raise ValueError('请选择一份发票和一份付款凭证')
            candidates = []
            for doc, record in zip(docs, records):
                ev = record['evidence'][0] if record['evidence'] else {}
                candidates.append({'文件序号': doc['id'], '来源文件': doc['name'], '金额': record['values'].get('amount',''),
                                   '订单号': record['values'].get('order_id',''), '金额证据位置': ev.get('locator',''), '金额原文': ev.get('excerpt','')})
            finding = confirm_invoice_payment_pair(*candidates, user_confirmed=confirmed)
            if any(r['corrected'] for r in records):
                finding.detail += ' 本次比较使用人工修正字段；所附原文证据保留原始值。'
            if con.execute('SELECT 1 FROM pairs WHERE batch_id=? AND (invoice_document_id=? OR payment_document_id=?)', (batch_id, invoice_id, payment_id)).fetchone():
                raise ValueError('该材料已配对，请先撤销原配对')
            identifier = uid()
            con.execute('INSERT INTO pairs VALUES(?,?,?,?,?,?,?)', (identifier, batch_id, invoice_id, payment_id, dumps(asdict(finding)), actor, now()))
            self._touch(con, batch)
            self._event(con, batch['project_id'], batch_id, 'pair.confirmed', actor, {'id': identifier, 'invoice': invoice_id, 'payment': payment_id, 'finding': asdict(finding)})
        return identifier

    def remove_pair(self, batch_id, pair_id, *, actor='local'):
        with self.db.transaction(write=True) as con:
            batch = self._editable(con, batch_id)
            pair = self._row(con, 'pairs', pair_id)
            if pair['batch_id'] != batch_id:
                raise ValueError('配对不属于当前批次')
            con.execute('DELETE FROM pairs WHERE id=?', (pair_id,))
            self._touch(con, batch)
            self._event(con, batch['project_id'], batch_id, 'pair.removed', actor, pair)

    def _category_committed(self, con, project_id, category, exclude=None):
        return con.execute("""SELECT COALESCE(SUM(e.amount_cents),0) FROM expenses e JOIN batches b ON e.batch_id=b.id
            WHERE b.project_id=? AND e.category=? AND b.status IN ('submitted','approved','paid') AND (? IS NULL OR b.id!=?)""",
                           (project_id, category, exclude, exclude)).fetchone()[0]

    def _summary(self, con, project_id=None):
        projects = [dict(r) for r in con.execute('SELECT * FROM projects WHERE (? IS NULL OR id=?)', (project_id, project_id))]
        status = {s: 0 for s in TRANSITIONS}
        counts = dict.fromkeys(TRANSITIONS, 0)
        for row in con.execute('''SELECT b.status,COUNT(DISTINCT b.id) AS n,COALESCE(SUM(e.amount_cents),0) AS amount
            FROM batches b LEFT JOIN expenses e ON e.batch_id=b.id WHERE (? IS NULL OR b.project_id=?) GROUP BY b.status''', (project_id, project_id)):
            status[row['status']], counts[row['status']] = row['amount'], row['n']
        budget = sum(p['budget_cents'] for p in projects)
        committed = sum(status[s] for s in COMMITTED)
        return {'project_count': len(projects), 'budget_cents': budget, 'committed_cents': committed,
                'reserved_cents': status['submitted']+status['approved'], 'paid_cents': status['paid'],
                'available_cents': budget-committed, 'status_cents': status, 'status_counts': counts}

    def dashboard(self, project_id=None):
        with self.db.transaction() as con:
            if project_id:
                self._row(con, 'projects', project_id)
            result = self._summary(con, project_id)
            result['categories'] = [dict(r) for r in con.execute('''SELECT e.category,b.status,SUM(e.amount_cents) AS amount_cents
                FROM expenses e JOIN batches b ON b.id=e.batch_id WHERE (? IS NULL OR b.project_id=?)
                GROUP BY e.category,b.status ORDER BY e.category,b.status''', (project_id, project_id))]
            result['months'] = [dict(r) for r in con.execute("""SELECT substr(e.expense_date,1,7) AS month,b.status,SUM(e.amount_cents) AS amount_cents
                FROM expenses e JOIN batches b ON b.id=e.batch_id WHERE (? IS NULL OR b.project_id=?)
                GROUP BY month,b.status ORDER BY month,b.status""", (project_id, project_id))]
            result['budgets'] = [dict(r) for r in con.execute('SELECT * FROM budgets WHERE (? IS NULL OR project_id=?) ORDER BY category', (project_id, project_id))]
            for b in result['budgets']:
                b['committed_cents'] = self._category_committed(con, b['project_id'], b['category'])
                b['available_cents'] = b['limit_cents']-b['committed_cents']
            return result

    def _checks(self, con, batch):
        findings = []
        def add(code, status, title, detail):
            findings.append(Finding(code, status, title, detail))
        expenses = [dict(r) for r in con.execute('SELECT * FROM expenses WHERE batch_id=?', (batch['id'],))]
        total = sum(e['amount_cents'] for e in expenses)
        if not expenses:
            add('WS-EMPTY', AuditStatus.FAIL, '缺少费用明细', '请添加至少一条费用后重新审核。')
        project = self._row(con, 'projects', batch['project_id'])
        committed = con.execute("""SELECT COALESCE(SUM(e.amount_cents),0) FROM expenses e JOIN batches b ON b.id=e.batch_id
            WHERE b.project_id=? AND b.id!=? AND b.status IN ('submitted','approved','paid')""", (project['id'], batch['id'])).fetchone()[0]
        if total + committed > project['budget_cents']:
            add('WS-BUDGET', AuditStatus.FAIL, '超出项目可用预算', f'本批次 {money(total)}；其他占用 {money(committed)}；总预算 {money(project["budget_cents"])}。')
        for category in {e['category'] for e in expenses}:
            limit = con.execute('SELECT limit_cents FROM budgets WHERE project_id=? AND category=?', (project['id'], category)).fetchone()
            subtotal = sum(e['amount_cents'] for e in expenses if e['category'] == category)
            if limit and subtotal+self._category_committed(con, project['id'], category, batch['id']) > limit[0]:
                add('WS-CATEGORY-BUDGET', AuditStatus.FAIL, '超出分类预算', category)
        # Compare a unified identity index: an OCR number in one batch must
        # also match a manually entered ledger number in another batch.
        active_invoice_ids = {}
        active_hashes = set()
        for row in con.execute("""SELECT e.invoice_id,b.name FROM expenses e JOIN batches b ON b.id=e.batch_id
                WHERE b.id!=? AND b.status IN ('submitted','approved','paid') AND e.invoice_id!=''""", (batch['id'],)):
            active_invoice_ids[row['invoice_id']] = row['name']
        for row in con.execute("""SELECT d.*,b.name AS batch_name FROM documents d JOIN batches b ON b.id=d.batch_id
                WHERE b.id!=? AND b.status IN ('submitted','approved','paid')""", (batch['id'],)):
            active_hashes.add(row['sha256'])
            record = self._record(con, row)
            if record['category'] in {'invoice', 'hotel_invoice'}:
                for source in ('original', 'values'):
                    invoice = record[source].get('invoice_id', '').strip().upper()
                    if invoice:
                        active_invoice_ids[invoice] = row['batch_name']
        seen = set()
        for expense in expenses:
            invoice = expense['invoice_id']
            if not invoice:
                add('WS-INVOICE-MISSING', AuditStatus.NEEDS_HUMAN_REVIEW, '费用未登记发票号码', expense['description'])
            elif invoice in seen:
                add('WS-INVOICE-DUPLICATE', AuditStatus.FAIL, '批次内发票号码重复', invoice)
            else:
                seen.add(invoice)
                if invoice in active_invoice_ids:
                    add('WS-INVOICE-DUPLICATE', AuditStatus.FAIL, '发票已在其他批次占用', f'{invoice}；批次：{active_invoice_ids[invoice]}')
            if not expense['document_id']:
                add('WS-SOURCE-MISSING', AuditStatus.NEEDS_HUMAN_REVIEW, '费用未关联原始材料', expense['description'])
            else:
                doc = self._row(con, 'documents', expense['document_id'])
                record = self._record(con, doc)
                try:
                    extracted = cents(record['values'].get('amount', ''))
                    if extracted != expense['amount_cents']:
                        add('WS-SOURCE-AMOUNT', AuditStatus.NEEDS_HUMAN_REVIEW, '费用金额与材料字段不一致', f'{doc["name"]}：费用 {money(expense["amount_cents"])}；材料 {money(extracted)}')
                except ValueError:
                    add('WS-SOURCE-UNKNOWN', AuditStatus.NEEDS_HUMAN_REVIEW, '材料金额无法核对', doc['name'])
                extracted_id = record['values'].get('invoice_id', '').strip().upper()
                if extracted_id and extracted_id != invoice:
                    add('WS-SOURCE-INVOICE', AuditStatus.NEEDS_HUMAN_REVIEW, '登记号码与材料发票号码不一致', doc['name'])
        # Check original invoice fields as well as user-entered ledger IDs.
        document_invoices = set()
        for doc in con.execute('SELECT * FROM documents WHERE batch_id=?', (batch['id'],)):
            record = self._record(con, doc)
            if record['category'] not in {'invoice', 'hotel_invoice'}:
                continue
            original_id = record['original'].get('invoice_id', '').strip().upper()
            corrected_id = record['values'].get('invoice_id', '').strip().upper()
            for inv in {original_id, corrected_id} - {''}:
                if inv in document_invoices:
                    add('WS-DOCUMENT-INVOICE', AuditStatus.FAIL, '上传发票号码重复', inv)
                document_invoices.add(inv)
                if inv in active_invoice_ids:
                    add('WS-DOCUMENT-INVOICE', AuditStatus.FAIL, '原始发票已在其他批次使用', inv)
            if doc['sha256'] in active_hashes:
                add('WS-DOCUMENT-DUPLICATE', AuditStatus.FAIL, '原始发票文件已在其他批次使用', doc['name'])
        return findings

    def audit_batch(self, batch_id, *, rule_pack=None, actor='local'):
        if rule_pack is not None:
            rule_pack = load_rule_pack(dumps(rule_pack))
        with self.db.transaction(write=True) as con:
            batch = self._row(con, 'batches', batch_id)
            if batch['status'] in {'paid','cancelled'}:
                raise ValueError('已结束批次不能重新审核')
            docs = [document_from_dict(json.loads(r['parsed_json'])) for r in con.execute('SELECT * FROM documents WHERE batch_id=? ORDER BY created_at,id', (batch_id,))]
            amounts = [money(r[0]) for r in con.execute('SELECT amount_cents FROM expenses WHERE batch_id=?', (batch_id,))]
            report = audit_reimbursement(docs, required_documents=json.loads(batch['required_json']), item_amounts=amounts,
                                        declared_total=money(sum(cents(a) for a in amounts)), auto_reconcile=True, rule_pack=rule_pack)
            report.findings.extend(self._checks(con, batch))
            for row in con.execute('SELECT finding_json FROM pairs WHERE batch_id=?', (batch_id,)):
                value = json.loads(row[0])
                report.findings.append(Finding(value['code'], AuditStatus(value['status']), value['title'], value['detail'], value['recommendation'], [Evidence(**e) for e in value['evidence']]))
            if con.execute('SELECT 1 FROM corrections c JOIN documents d ON d.id=c.document_id WHERE d.batch_id=?', (batch_id,)).fetchone():
                report.findings.append(Finding('WS-CORRECTIONS', AuditStatus.NEEDS_HUMAN_REVIEW, '存在人工修正字段', '原始文本预审保留原值；费用核对和人工配对采用修正值。请核对修正原因及操作记录。'))
            report.status = aggregate_status(report.findings)
            identifier = uid()
            con.execute('INSERT INTO reviews VALUES(?,?,?,?,?,?)', (identifier, batch_id, batch['revision'], dumps(report.to_dict()), dumps(rule_pack) if rule_pack is not None else None, now()))
            self._event(con, batch['project_id'], batch_id, 'batch.audited', actor, {'review_id': identifier, 'revision': batch['revision'], 'status': report.status.value})
            return report

    def transition(self, batch_id, target, *, actor, note='', expected_revision=None):
        actor = required_text(actor, '操作人')
        with self.db.transaction(write=True) as con:
            batch = self._row(con, 'batches', batch_id)
            if expected_revision is not None and batch['revision'] != expected_revision:
                raise ValueError('批次已被其他会话更新，请刷新后重试')
            if target not in TRANSITIONS[batch['status']]:
                raise ValueError(f'不允许从 {batch["status"]} 转为 {target}')
            if self._row(con, 'projects', batch['project_id'])['archived']:
                raise ValueError('项目已归档')
            if target in {'approved','paid','rejected','cancelled'}:
                note = required_text(note, '处理说明')
            if target in {'submitted','approved','paid'}:
                review = con.execute('SELECT * FROM reviews WHERE batch_id=? AND revision=? ORDER BY created_at DESC,id DESC LIMIT 1', (batch_id, batch['revision'])).fetchone()
                if not review:
                    raise ValueError('缺少当前版本的预审报告，请重新审核')
                if json.loads(review['report_json'])['status'] == AuditStatus.FAIL.value:
                    raise ValueError('预审存在失败项，请修正后重新审核')
                blockers = [f for f in self._checks(con, batch) if f.status == AuditStatus.FAIL]
                if blockers:
                    raise ValueError('；'.join(f.title + '：' + f.detail for f in blockers))
            # No money mutation: all balances derive from each batch's current status.
            con.execute('UPDATE batches SET status=?,updated_at=? WHERE id=?', (target, now(), batch_id))
            self._event(con, batch['project_id'], batch_id, 'batch.transition', actor, {'from': batch['status'], 'to': target, 'note': note, 'revision': batch['revision']})

    def snapshot(self, batch_id):
        with self.db.transaction() as con:
            batch = self._row(con, 'batches', batch_id)
            documents = [dict(r) for r in con.execute('SELECT * FROM documents WHERE batch_id=? ORDER BY created_at,id', (batch_id,))]
            for doc in documents:
                if hashlib.sha256(doc['content']).hexdigest() != doc['sha256']:
                    raise ValueError('材料校验失败，文件内容可能已损坏')
                doc['record'] = self._record(con, doc)
            reviews = [dict(r) for r in con.execute('SELECT * FROM reviews WHERE batch_id=? ORDER BY created_at,id', (batch_id,))]
            return {'schema_version': 2, 'project': self._row(con, 'projects', batch['project_id']), 'batch': batch,
                    'documents': documents,
                    'expenses': [dict(r) for r in con.execute('SELECT * FROM expenses WHERE batch_id=? ORDER BY expense_date,id', (batch_id,))],
                    'pairs': [dict(r) for r in con.execute('SELECT * FROM pairs WHERE batch_id=? ORDER BY created_at,id', (batch_id,))],
                    'reviews': reviews,
                    'review_current': bool(reviews and reviews[-1]['revision'] == batch['revision']),
                    'events': [dict(r) for r in con.execute('SELECT * FROM events WHERE batch_id=? OR (project_id=? AND batch_id IS NULL) ORDER BY id', (batch_id, batch['project_id']))]}
