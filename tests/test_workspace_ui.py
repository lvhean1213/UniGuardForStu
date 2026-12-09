from pathlib import Path

from streamlit.testing.v1 import AppTest

from uniguard.workspace import Workspace

APP=Path(__file__).resolve().parents[1]/'app.py'


def button(app,label):
    return next(b for b in app.button if b.label==label)


def text(app,label,value):
    next(t for t in app.text_input if t.label==label).set_value(value)


def setup(monkeypatch,tmp_path):
    path=tmp_path/'ui.sqlite3'
    monkeypatch.setenv('UNIGUARD_DB_PATH',str(path))
    return Workspace(path)


def test_ui_create_project_and_batch_persist(monkeypatch,tmp_path):
    ws=setup(monkeypatch,tmp_path)
    app=AppTest.from_file(str(APP),default_timeout=15).run()
    assert not app.exception
    text(app,'项目名称','UI 项目')
    text(app,'负责人','UI 用户')
    text(app,'项目总预算（元）','1000.00')
    button(app,'创建项目').click().run()
    assert not app.exception
    project=ws.list_projects()[0]
    app.selectbox(key='ws_project').select(project['id']).run()
    assert not app.exception
    text(app,'批次名称','UI 批次')
    button(app,'创建批次').click().run()
    assert not app.exception
    assert ws.list_batches(project['id'])[0]['name']=='UI 批次'
    fresh=AppTest.from_file(str(APP),default_timeout=15).run()
    assert project['id'] in fresh.selectbox(key='ws_project').options or 'UI 项目' in str(fresh.selectbox(key='ws_project').options)


def test_ui_existing_batch_audit_export_and_legacy_page(monkeypatch,tmp_path):
    ws=setup(monkeypatch,tmp_path)
    p=ws.create_project('Existing','Student','1000')
    b=ws.create_batch(p,'Batch',required=[])
    ids=ws.add_documents(b,[('发票.txt','电子发票\n发票金额：100\n发票号码：INV123'.encode())])
    ws.save_expense(b,category='差旅费',description='Travel',amount='100',expense_date='2026-12-09',invoice_id='INV123',document_id=ids[0])
    app=AppTest.from_file(str(APP),default_timeout=15).run()
    app.selectbox(key='ws_project').select(p).run()
    assert not app.exception
    button(app,'运行并保存智能预审').click().run()
    assert not app.exception
    assert len(ws.snapshot(b)['reviews'])==1
    button(app,'生成完整材料包 ZIP').click().run()
    assert not app.exception
    assert len(app.get('download_button'))>=2
    app.radio(key='workspace_mode').set_value('单次材料预审').run()
    assert not app.exception
    assert any(b.label=='开始预审' for b in app.button)


def test_ui_pdf_evidence_preview(monkeypatch,tmp_path):
    import fitz
    ws=setup(monkeypatch,tmp_path)
    p=ws.create_project('PDF','Student','100')
    b=ws.create_batch(p,'PDF batch',required=[])
    pdf=fitz.open()
    page=pdf.new_page()
    page.insert_text((72,72),'Invoice number: 12345678')
    ws.add_documents(b,[('invoice.pdf',pdf.tobytes())])
    pdf.close()
    app=AppTest.from_file(str(APP),default_timeout=15).run()
    app.selectbox(key='ws_project').select(p).run()
    button(app,'预览证据页').click().run()
    assert not app.exception
    assert app.get('image') or app.get('imgs')
