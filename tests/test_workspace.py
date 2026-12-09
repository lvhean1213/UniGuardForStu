from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import io
import json
import sqlite3
import zipfile

import pytest
from openpyxl import load_workbook

from uniguard.storage import Database, MIGRATIONS, SCHEMA_VERSION
from uniguard.workspace import Workspace, cents, money
from uniguard.workspace_export import export_batch, safe_cell


@pytest.fixture
def ws(tmp_path):
    return Workspace(tmp_path/'workspace.sqlite3')


def claim(ws, project=None, amount='100.00', invoice='INV0001', *, name='Batch', required=None):
    project = project or ws.create_project('科研项目','学生','1000.00')
    batch = ws.create_batch(project,name,required=[] if required is None else required)
    invoice_doc = f'电子发票\n发票金额：{amount}\n发票号码：{invoice}\n订单号：ORD-{invoice}'.encode()
    payment_doc = f'付款凭证\n支付金额：{amount}\n订单号：ORD-{invoice}'.encode()
    ids = ws.add_documents(batch,[('发票.txt',invoice_doc),('付款凭证.txt',payment_doc)])
    expense = ws.save_expense(batch,category='差旅费',description='出差',amount=amount,expense_date='2026-12-09',invoice_id=invoice,document_id=ids[0])
    return project,batch,ids,expense


def submit(ws,batch):
    assert ws.audit_batch(batch).status.value != 'FAIL'
    ws.transition(batch,'submitted',actor='学生')


@pytest.mark.parametrize('value',['-1','NaN','Infinity','1e3','1.001','12abc','100元','1,000','',True,'+1','.5','0.001',10**15])
def test_ledger_money_rejects_ambiguous_inputs(value):
    with pytest.raises(ValueError):
        cents(value)


@pytest.mark.parametrize('value,expected',[('0',0),('0.01',1),('1.20',120),('1000.99',100099)])
def test_exact_cents(value,expected):
    assert cents(value)==expected
    assert cents(money(expected))==expected


def test_lifecycle_budget_persistence_and_no_double_count(ws):
    p,b,_,_ = claim(ws)
    ws.set_budget(p,'差旅费','500')
    assert ws.dashboard(p)['available_cents']==100000
    submit(ws,b)
    assert ws.dashboard(p)['reserved_cents']==10000
    ws.transition(b,'approved',actor='财务',note='线下核验通过')
    assert ws.dashboard(p)['committed_cents']==10000
    ws.transition(b,'paid',actor='财务',note='已确认到账')
    reopened = Workspace(ws.db.path)
    stats = reopened.dashboard(p)
    assert (stats['paid_cents'],stats['reserved_cents'],stats['available_cents'])==(10000,0,90000)
    assert stats['budgets'][0]['available_cents']==40000
    assert stats['months']==[{'month':'2026-12','status':'paid','amount_cents':10000}]
    assert stats['status_counts']['paid']==1
    assert len(reopened.snapshot(b)['reviews'])==1
    with pytest.raises(ValueError):
        ws.transition(b,'paid',actor='财务',note='重复')
    with pytest.raises(ValueError):
        ws.transition(b,'draft',actor='财务')


def test_return_edit_reaudit_and_cancel_release(ws):
    p,b,_,expense = claim(ws)
    submit(ws,b)
    ws.transition(b,'rejected',actor='财务',note='补充材料')
    assert ws.dashboard(p)['committed_cents']==0
    with pytest.raises(ValueError):
        ws.remove_expense(b,expense)
    ws.transition(b,'draft',actor='学生')
    ws.remove_expense(b,expense)
    assert not ws.snapshot(b)['review_current']
    with pytest.raises(ValueError,match='重新审核'):
        ws.transition(b,'submitted',actor='学生')
    assert ws.audit_batch(b).status.value=='FAIL'
    ws.transition(b,'cancelled',actor='学生',note='撤回')
    assert ws.dashboard(p)['available_cents']==100000


def test_project_edit_archive_and_reopen(ws):
    p,b,_,_ = claim(ws)
    with pytest.raises(ValueError,match='未结束'):
        ws.archive_project(p)
    ws.update_project(p,name='New',owner='New owner',budget='1200')
    ws.transition(b,'cancelled',actor='x',note='cancel')
    ws.archive_project(p)
    assert not ws.list_projects(include_archived=False)
    for action in [lambda:ws.create_batch(p,'bad'),lambda:ws.set_budget(p,'x','1'),lambda:ws.update_project(p,name='x',owner='x',budget='1')]:
        with pytest.raises(ValueError,match='归档'):
            action()
    ws.archive_project(p,archived=False)
    assert ws.list_projects()[0]['name']=='New'


def test_total_and_category_budget_limits(ws):
    p,b,_,_ = claim(ws,amount='100')
    ws.set_budget(p,'差旅费','50')
    assert 'WS-CATEGORY-BUDGET' in {f.code for f in ws.audit_batch(b).findings}
    with pytest.raises(ValueError,match='失败'):
        ws.transition(b,'submitted',actor='x')
    ws.set_budget(p,'差旅费','100')
    submit(ws,b)
    with pytest.raises(ValueError):
        ws.set_budget(p,'差旅费','99.99')
    with pytest.raises(ValueError):
        ws.set_budget(p,'材料费','901')
    with pytest.raises(ValueError):
        ws.update_project(p,name='x',owner='x',budget='99')
    ws.update_project(p,name='x',owner='x',budget='100')
    _,second,_,_=claim(ws,p,amount='1',invoice='INV0002')
    codes={f.code for f in ws.audit_batch(second).findings}
    assert 'WS-BUDGET' in codes


def test_project_isolation_and_global_invoice_detection(ws):
    p,b,ids,_=claim(ws)
    p2,b2,_,_=claim(ws,invoice='INV0002')
    assert len(ws.list_batches(p))==1
    assert len(ws.list_batches(p2))==1
    with pytest.raises(ValueError,match='其他批次'):
        ws.save_expense(b2,category='x',description='x',amount='1',expense_date='2026-12-01',document_id=ids[0])
    submit(ws,b)
    _,duplicate,_,_=claim(ws,p2,invoice='INV0001',name='重复')
    codes = {f.code for f in ws.audit_batch(duplicate).findings}
    assert {'WS-INVOICE-DUPLICATE','WS-DOCUMENT-INVOICE','WS-DOCUMENT-DUPLICATE'} <= codes
    assert ws.dashboard(p2)['committed_cents']==0


def test_material_identity_blocks_changed_ledger_id(ws):
    _,b,_,_=claim(ws)
    submit(ws,b)
    _,other,ids,e=claim(ws,invoice='INV0001')
    ws.save_expense(other,expense_id=e,category='差旅费',description='x',amount='100',expense_date='2026-12-09',invoice_id='ALTERED',document_id=ids[0])
    assert 'WS-DOCUMENT-INVOICE' in {f.code for f in ws.audit_batch(other).findings}


def test_upload_atomic_duplicate_path_and_corrupt_content(ws):
    _,b,ids,_=claim(ws)
    before=ws.snapshot(b)
    for files in [[('new.txt',b'new'),('发票.txt',b'duplicate name')],[('../bad.txt',b'x')],[('bad.pdf',b'not a pdf')],[('empty.txt',b'')]]:
        with pytest.raises(ValueError):
            ws.add_documents(b,files)
        assert len(ws.snapshot(b)['documents'])==2
        assert ws.snapshot(b)['batch']['revision']==before['batch']['revision']
    with pytest.raises(ValueError,match='上传限制'):
        ws.add_documents(b,[('too_big.txt',b'1234')],max_bytes=3)
    with pytest.raises(ValueError):
        ws.add_documents(b,[('same_content.txt',before['documents'][0]['content'])])
    with ws.db.transaction(write=True) as con:
        con.execute('UPDATE documents SET content=? WHERE id=?',(b'tampered',ids[0]))
    with pytest.raises(ValueError,match='校验失败'):
        ws.snapshot(b)


def test_remove_document_relationships_and_expense_edit(ws):
    _,b,ids,e=claim(ws)
    with pytest.raises(ValueError,match='已关联'):
        ws.remove_document(b,ids[0])
    ws.save_expense(b,expense_id=e,category='会议费',description='conference',amount='80.25',expense_date='2026-11-01')
    ws.remove_document(b,ids[0])
    snap=ws.snapshot(b)
    assert snap['expenses'][0]['amount_cents']==8025
    assert len(snap['documents'])==1
    ws.remove_expense(b,e)
    assert not ws.snapshot(b)['expenses']


def test_corrections_and_multiple_pair_history(ws):
    _,b,ids,_=claim(ws)
    original=ws.snapshot(b)['documents'][0]['content']
    with pytest.raises(ValueError,match='确认'):
        ws.confirm_pair(b,*ids,actor='user',confirmed=False)
    pair=ws.confirm_pair(b,*ids,actor='user',confirmed=True)
    with pytest.raises(ValueError,match='已配对'):
        ws.confirm_pair(b,*ids,actor='user',confirmed=True)
    ws.audit_batch(b)
    ws.correct_document(b,ids[0],{'amount':'99.50'},actor='user',reason='核对原件')
    snap=ws.snapshot(b)
    assert not snap['pairs'] and not snap['review_current']
    assert snap['documents'][0]['content']==original
    assert snap['documents'][0]['record']['original']['amount']=='100.00'
    assert snap['documents'][0]['record']['values']['amount']=='99.50'
    pair=ws.confirm_pair(b,*ids,actor='user',confirmed=True)
    finding=json.loads(ws.snapshot(b)['pairs'][0]['finding_json'])
    assert finding['code']=='RG-MANUAL-PAIR-DIFF'
    assert '人工修正' in finding['detail']
    assert finding['status']=='NEEDS_HUMAN_REVIEW'
    ws.remove_pair(b,pair)
    assert len([e for e in ws.snapshot(b)['events'] if e['action']=='pair.confirmed'])==2
    with pytest.raises(ValueError):
        ws.correct_document(b,ids[0],{'sha256':'bad'},actor='user',reason='bad')
    with pytest.raises(ValueError):
        ws.correct_document(b,ids[0],{'amount':'NaN'},actor='user',reason='bad')


def test_multiple_pairs_persist_across_restart(ws):
    _,b,ids,_=claim(ws)
    ids2=ws.add_documents(b,[('发票2.txt','电子发票\n发票金额：20\n发票号码：INV0020'.encode()),('付款2.txt','付款凭证\n支付金额：20'.encode())])
    ws.confirm_pair(b,*ids,actor='x',confirmed=True)
    ws.confirm_pair(b,*ids2,actor='x',confirmed=True)
    assert len(Workspace(ws.db.path).snapshot(b)['pairs'])==2
    with pytest.raises(ValueError,match='发票'):
        ws.confirm_pair(b,ids[1],ids[0],actor='x',confirmed=True)


def test_missing_documents_failed_report_and_stale_review(ws):
    _,b,_,_=claim(ws,required=['报销单'])
    assert ws.audit_batch(b).status.value=='FAIL'
    with pytest.raises(ValueError,match='失败'):
        ws.transition(b,'submitted',actor='x')
    ws.update_batch(b,'Fixed',[])
    with pytest.raises(ValueError,match='重新审核'):
        ws.transition(b,'submitted',actor='x')
    submit(ws,b)
    for action in [lambda:ws.add_documents(b,[('x.txt',b'x')]),lambda:ws.update_batch(b,'bad',[])]:
        with pytest.raises(ValueError,match='草稿'):
            action()
    with pytest.raises(ValueError,match='说明'):
        ws.transition(b,'approved',actor='x')


def test_missing_source_and_invalid_expense_fields(ws):
    _,b,ids,_=claim(ws)
    with pytest.raises(ValueError):
        ws.save_expense(b,category='x',description='x',amount='0',expense_date='2026-12-09')
    with pytest.raises(ValueError):
        ws.save_expense(b,category='x',description='x',amount='1',expense_date='2026-02-30')
    ws.save_expense(b,category='x',description='unlinked',amount='1',expense_date='2026-12-01')
    codes={f.code for f in ws.audit_batch(b).findings}
    assert {'WS-INVOICE-MISSING','WS-SOURCE-MISSING'} <= codes


def test_concurrent_submit_cannot_overspend(ws):
    p=ws.create_project('small','owner','150')
    _,b1,_,_=claim(ws,p,amount='100',invoice='INV0001')
    _,b2,_,_=claim(ws,p,amount='100',invoice='INV0002')
    ws.audit_batch(b1)
    ws.audit_batch(b2)
    def attempt(b):
        try:
            Workspace(ws.db.path).transition(b,'submitted',actor='parallel')
            return True
        except ValueError:
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes=list(pool.map(attempt,[b1,b2]))
    assert sorted(outcomes)==[False,True]
    assert ws.dashboard(p)['committed_cents']==10000


def test_live_duplicate_guard_after_two_prechecks(ws):
    p,b1,_,_=claim(ws)
    _,b2,_,_=claim(ws,p)
    ws.audit_batch(b1)
    ws.audit_batch(b2)
    ws.transition(b1,'submitted',actor='x')
    with pytest.raises(ValueError,match='其他批次'):
        ws.transition(b2,'submitted',actor='x')


def test_optimistic_revision_guard_and_invalid_state(ws):
    _,b,_,_=claim(ws)
    revision=ws.snapshot(b)['batch']['revision']
    ws.update_batch(b,'rename',[])
    ws.audit_batch(b)
    with pytest.raises(ValueError,match='其他会话'):
        ws.transition(b,'submitted',actor='x',expected_revision=revision)
    with pytest.raises(ValueError,match='不允许'):
        ws.transition(b,'paid',actor='x',note='bad')
    with pytest.raises(ValueError,match='操作人'):
        ws.transition(b,'submitted',actor='')


def test_rules_snapshot_and_unconfirmed_remain_review(ws):
    _,b,_,_=claim(ws)
    pack={'schema_version':1,'pack_id':'demo','name':'Demo','institution':'Demo','confirmed':False,'rules':[]}
    report=ws.audit_batch(b,rule_pack=pack)
    assert 'RULEPACK-UNCONFIRMED' in {f.code for f in report.findings}
    assert json.loads(ws.snapshot(b)['reviews'][-1]['rules_json'])==pack
    with pytest.raises(ValueError):
        ws.audit_batch(b,rule_pack={'bad':True})


def test_export_contains_sources_reports_history_safe_spreadsheets(ws):
    _,b,ids,e=claim(ws)
    ws.save_expense(b,expense_id=e,category='差旅费',description='=HYPERLINK("evil")',amount='100',expense_date='2026-12-09',invoice_id='INV0001',document_id=ids[0])
    ws.audit_batch(b)
    data=export_batch(ws,b)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert {'batch.json','batch.xlsx','expenses.csv','checklist.md','review.md','manifest.json'} <= set(archive.namelist())
        for item in json.loads(archive.read('manifest.json')):
            assert hashlib.sha256(archive.read(item['path'])).hexdigest()==item['sha256']
        snapshot=json.loads(archive.read('batch.json'))
        for doc in snapshot['documents']:
            assert hashlib.sha256(archive.read(doc['archive_path'])).hexdigest()==doc['sha256']
            assert 'content' not in doc
        workbook=load_workbook(io.BytesIO(archive.read('batch.xlsx')))
        assert workbook['费用明细']['C2'].data_type=='s'
        assert workbook['费用明细']['C2'].value.startswith("'=")
        assert "'=HYPERLINK" in archive.read('expenses.csv').decode('utf-8-sig')
    ws.update_batch(b,'Changed',[])
    with zipfile.ZipFile(io.BytesIO(export_batch(ws,b,include_originals=False))) as archive:
        assert not any(p.startswith('materials/') for p in archive.namelist())
        assert '已过期' in archive.read('review.md').decode()


@pytest.mark.parametrize('value',['=1+1',' +CMD','-cmd','@SUM(A1)','\tformula'])
def test_spreadsheet_formula_escaping(value):
    assert safe_cell(value).startswith("'")


def test_migrations_upgrade_idempotent_foreign_keys_backup(tmp_path):
    path=tmp_path/'old.db'
    con=sqlite3.connect(path)
    for sql in MIGRATIONS[1]:
        con.execute(sql)
    con.execute("INSERT INTO projects VALUES('p','Existing','owner',12345,0,'t','t')")
    con.execute('PRAGMA user_version=1')
    con.commit()
    con.close()
    db=Database(path)
    Database(path)
    with db.transaction() as con:
        assert con.execute('PRAGMA user_version').fetchone()[0]==SCHEMA_VERSION
        assert con.execute('SELECT budget_cents FROM projects').fetchone()[0]==12345
        assert con.execute('PRAGMA foreign_keys').fetchone()[0]==1
        assert con.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    backup=db.backup(tmp_path/'backup.db')
    assert Workspace(backup).list_projects()[0]['name']=='Existing'
    with pytest.raises(ValueError):
        db.backup(backup)


def test_migration_failure_rolls_back_and_future_version_rejected(tmp_path,monkeypatch):
    path=tmp_path/'broken.db'
    monkeypatch.setitem(MIGRATIONS,2,MIGRATIONS[2]+['THIS IS INVALID SQL'])
    with pytest.raises(sqlite3.OperationalError):
        Database(path)
    with sqlite3.connect(path) as con:
        assert con.execute('PRAGMA user_version').fetchone()[0]==0
        assert con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0]==0
        con.execute('PRAGMA user_version=999')
    with pytest.raises(ValueError,match='newer'):
        Database(path)


def test_transactions_roll_back_on_error_and_invalid_actor(ws):
    with pytest.raises(ValueError):
        ws.create_project('test','owner','100',actor='')
    assert not ws.list_projects()
    p=ws.create_project('ok','owner','100')
    with pytest.raises(ValueError):
        ws.create_batch(p,'bad',required='not a list')
    assert not ws.list_batches(p)


@pytest.mark.parametrize('previous_has_extracted_id',[True,False])
def test_invoice_duplicates_match_ledger_to_extracted_fields(ws,previous_has_extracted_id):
    p,b,ids,e=claim(ws,invoice='SHARED123')
    if previous_has_extracted_id:
        ws.save_expense(b,expense_id=e,category='差旅费',description='x',amount='100',expense_date='2026-12-09',invoice_id='',document_id=ids[0])
    else:
        ws.remove_expense(b,e)
        ws.remove_document(b,ids[0])
        ws.save_expense(b,category='差旅费',description='x',amount='100',expense_date='2026-12-09',invoice_id='SHARED123')
    submit(ws,b)
    _,second,docs,expense=claim(ws,p,invoice='NEW123' if previous_has_extracted_id else 'SHARED123')
    ws.save_expense(second,expense_id=expense,category='差旅费',description='x',amount='100',expense_date='2026-12-09',invoice_id='SHARED123' if previous_has_extracted_id else 'DIFFERENT',document_id=docs[0])
    codes={f.code for f in ws.audit_batch(second).findings}
    assert ('WS-INVOICE-DUPLICATE' if previous_has_extracted_id else 'WS-DOCUMENT-INVOICE') in codes


def test_storage_cli_status_backup_before_migration(tmp_path,monkeypatch,capsys):
    from uniguard.storage import main
    path=tmp_path/'old.sqlite3'
    with sqlite3.connect(path) as con:
        for sql in MIGRATIONS[1]:
            con.execute(sql)
        con.execute('PRAGMA user_version=1')
    backup=tmp_path/'backup.sqlite3'
    for args in [['status'],['backup','--output',str(backup)]]:
        monkeypatch.setattr('sys.argv',['storage','--db',str(path)]+args)
        main()
    with sqlite3.connect(backup) as con:
        assert con.execute('PRAGMA user_version').fetchone()[0]==1
    monkeypatch.setattr('sys.argv',['storage','--db',str(path),'migrate'])
    main()
    assert 'schema_version=2' in capsys.readouterr().out
    for args in [['status'],['backup']]:
        monkeypatch.setattr('sys.argv',['storage','--db',str(tmp_path/'missing.db')]+args)
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code==2
