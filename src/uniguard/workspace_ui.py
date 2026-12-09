"""Streamlit workspace views; business invariants live in Workspace."""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import date

import pandas as pd
import streamlit as st

from .evidence_viewer import render_evidence_preview
from .models import Evidence
from .rules import load_rule_pack
from .workspace import TRANSITIONS, Workspace, money, report_from_dict
from .workspace_export import export_batch

STATUS = {'draft':'草稿','submitted':'已提交','approved':'已确认','paid':'已报销','rejected':'已退回','cancelled':'已取消'}


def perform(action):
    try:
        action()
        st.session_state['workspace_notice'] = '已保存。'
        st.rerun()
    except (ValueError, sqlite3.Error, OSError) as exc:
        st.error(str(exc))


def show_dashboard(workspace, project_id=None):
    stats = workspace.dashboard(project_id)
    for column, label, key in zip(st.columns(4), ['总预算','在途占用','已报销','可用预算'],
                                  ['budget_cents','reserved_cents','paid_cents','available_cents']):
        column.metric(label, '¥' + money(stats[key]))
    st.caption('在途占用 = 已提交 + 已确认。草稿、退回和取消不占预算；已报销只计一次。所有金额单位为人民币。')
    if stats['budgets']:
        st.dataframe([{'分类': b['category'], '预算': money(b['limit_cents']), '已占用': money(b['committed_cents']), '可用': money(b['available_cents'])} for b in stats['budgets']], hide_index=True, use_container_width=True)
    left, right = st.columns(2)
    with left:
        st.markdown('**批次状态**')
        st.bar_chart(pd.DataFrame([{'状态': STATUS[k], '批次数': v} for k,v in stats['status_counts'].items()]).set_index('状态'))
    with right:
        st.markdown('**按费用月份汇总**')
        rows = [{'月份': r['month'], '状态': STATUS[r['status']], '金额': r['amount_cents']/100} for r in stats['months']]
        if rows:
            frame = pd.DataFrame(rows).pivot_table(index='月份',columns='状态',values='金额',aggfunc='sum',fill_value=0)
            st.bar_chart(frame)
        else:
            st.info('添加费用后显示月度统计。')
    if stats['categories']:
        st.markdown('**分类费用汇总**')
        st.dataframe([{'分类':r['category'],'状态':STATUS[r['status']],'金额':money(r['amount_cents'])} for r in stats['categories']],hide_index=True)


def render_workspace():
    st.caption('多项目 · 多批次 · 预算跟踪 · 材料与预审记录自动保存')
    st.info('此工作台用于本地单用户或可信团队共享使用。操作人是记录标签，不是登录身份；请仅在可信设备或受访问控制的环境运行。')
    try:
        workspace = Workspace()
    except (ValueError, sqlite3.Error, OSError) as exc:
        st.error(f'无法打开数据：{exc}')
        return
    actor = st.sidebar.text_input('操作人', value='local', key='ws_actor')
    if st.session_state.get('workspace_notice'):
        st.success(st.session_state.pop('workspace_notice'))
    projects = workspace.list_projects()
    labels = {p['id']: f'{p["name"]} · {p["owner"]} · {p["id"][:6]}' + ('（已归档）' if p['archived'] else '') for p in projects}
    project_id = st.sidebar.selectbox('当前项目', [None]+list(labels), format_func=lambda x: labels.get(x,'全部项目 / 新建项目'), key='ws_project')
    with st.expander('新建项目', expanded=not projects):
        with st.form('ws_new_project', clear_on_submit=True):
            name = st.text_input('项目名称')
            owner = st.text_input('负责人')
            budget = st.text_input('项目总预算（元）', value='0.00')
            if st.form_submit_button('创建项目'):
                perform(lambda: workspace.create_project(name,owner,budget,actor=actor))
    if not project_id:
        st.subheader('全部项目概览')
        show_dashboard(workspace)
        if projects:
            st.dataframe([{'项目':p['name'],'负责人':p['owner'],'总预算':money(p['budget_cents']),'归档':bool(p['archived'])} for p in projects],hide_index=True)
        return
    project = next(p for p in projects if p['id']==project_id)
    st.subheader(project['name'])
    overview, settings, batches = st.tabs(['统计仪表盘','项目与预算','报账批次'])
    with overview:
        show_dashboard(workspace, project_id)
    with settings:
        with st.form(f'project_{project_id}'):
            name = st.text_input('项目名称',value=project['name'])
            owner = st.text_input('负责人',value=project['owner'])
            budget = st.text_input('项目总预算（元）',value=money(project['budget_cents']))
            if st.form_submit_button('保存项目',disabled=bool(project['archived'])):
                perform(lambda: workspace.update_project(project_id,name=name,owner=owner,budget=budget,actor=actor))
        st.caption('可选分类预算：所有分类限额合计不得超过总预算。未设置限额的分类仍受项目总预算约束。')
        with st.form(f'budget_{project_id}'):
            category = st.text_input('预算分类',placeholder='差旅费 / 会议费 / 材料费')
            limit = st.text_input('分类限额（元）',value='0.00')
            if st.form_submit_button('保存分类预算',disabled=bool(project['archived'])):
                perform(lambda: workspace.set_budget(project_id,category,limit,actor=actor))
        if st.button('重新打开项目' if project['archived'] else '归档项目', key=f'archive_{project_id}'):
            perform(lambda: workspace.archive_project(project_id,archived=not project['archived'],actor=actor))
    with batches:
        with st.expander('新建报账批次'):
            with st.form(f'new_batch_{project_id}', clear_on_submit=True):
                name = st.text_input('批次名称',placeholder='12 月会议差旅')
                required = st.text_area('必交材料（每行一项）',value='发票\n付款凭证\n报销单')
                if st.form_submit_button('创建批次',disabled=bool(project['archived'])):
                    perform(lambda: workspace.create_batch(project_id,name,required=[s.strip() for s in required.splitlines() if s.strip()],actor=actor))
        rows = workspace.list_batches(project_id)
        if not rows:
            st.info('创建批次后即可上传材料、录入明细和预审。')
            return
        statuses = st.multiselect('筛选批次状态',list(STATUS),default=list(STATUS),format_func=lambda x: STATUS[x],key=f'filter_{project_id}')
        visible = [b for b in rows if b['status'] in statuses]
        if not visible:
            st.info('没有符合条件的批次。')
            return
        st.dataframe([{'批次':b['name'],'状态':STATUS[b['status']],'金额':money(b['total_cents']),'版本':b['revision']} for b in visible],hide_index=True)
        batch_names = {b['id']:f'{b["name"]} · {STATUS[b["status"]]} · {b["id"][:6]}' for b in visible}
        batch_id = st.selectbox('当前批次',list(batch_names),format_func=batch_names.get,key=f'batch_{project_id}')
        render_batch(workspace,batch_id,actor)


def render_batch(workspace, batch_id, actor):
    snap = workspace.snapshot(batch_id)
    batch = snap['batch']
    editable = batch['status']=='draft' and not snap['project']['archived']
    prefix = f'{batch_id}_{batch["revision"]}'
    st.markdown(f'**{batch["name"]}** · {STATUS[batch["status"]]} · 内容版本 {batch["revision"]}')
    materials, ledger, review, history = st.tabs(['材料与复核','费用明细','智能预审与流转','历史与导出'])
    docs = {d['id']:d for d in snap['documents']}
    with materials:
        with st.form(f'meta_{prefix}'):
            name = st.text_input('批次名称',value=batch['name'])
            required = st.text_area('必交材料（每行一项）',value='\n'.join(json.loads(batch['required_json'])))
            if st.form_submit_button('保存批次信息',disabled=not editable):
                perform(lambda:workspace.update_batch(batch_id,name,[s.strip() for s in required.splitlines() if s.strip()],actor=actor))
        with st.form(f'upload_{prefix}',clear_on_submit=True):
            files = st.file_uploader('上传并保存材料',type=['pdf','docx','xlsx','csv','txt','md','png','jpg','jpeg','webp'],accept_multiple_files=True)
            ocr = st.checkbox('扫描件启用 OCR',value=False)
            if st.form_submit_button('保存材料',disabled=not editable):
                perform(lambda:workspace.add_documents(batch_id,[(f.name,f.getvalue()) for f in files],enable_ocr=ocr,max_bytes=int(os.getenv('UNIGUARD_MAX_UPLOAD_MB','20'))*1024*1024,actor=actor))
        if docs:
            selected = st.selectbox('查看材料',list(docs),format_func=lambda i:docs[i]['name'],key=f'doc_{prefix}')
            doc = docs[selected]
            st.download_button('下载原始材料',doc['content'],doc['name'],key=f'raw_{selected}')
            parsed = json.loads(doc['parsed_json'])
            with st.expander('提取文本、来源与 OCR 诊断'):
                st.text(parsed['text'] or '未提取到文本，请启用 OCR 或人工核验。')
                st.json(parsed['metadata'])
                st.json(doc['record'])
            evidence = parsed['evidence_items']
            if evidence:
                ev_index = st.selectbox('证据片段',range(len(evidence)),format_func=lambda i:f'{evidence[i]["locator"]} · {evidence[i]["excerpt"][:70]}',key=f'ev_{prefix}_{selected}')
                ev = Evidence(**evidence[ev_index])
                st.write(ev.excerpt)
                if doc['name'].lower().endswith(('.pdf','.png','.jpg','.jpeg','.webp')) and st.button('预览证据页',key=f'preview_{prefix}_{selected}'):
                    preview = render_evidence_preview(ev,doc['content'])
                    if preview.image_png:
                        st.image(preview.image_png,caption=preview.message)
                    else:
                        st.info(preview.message)
            values = doc['record']['values']
            with st.expander('修正票据字段（保留原始材料和修正记录）'):
                with st.form(f'correction_{prefix}_{selected}'):
                    corrected = {key:st.text_input(label,value=values.get(key,'')) for key,label in [('amount','金额'),('invoice_id','发票号码'),('order_id','订单号'),('transaction_id','付款流水号'),('issue_date','开票日期'),('buyer','购买方'),('seller','销售方')]}
                    reason = st.text_input('修正原因')
                    if st.form_submit_button('保存修正',disabled=not editable):
                        perform(lambda:workspace.correct_document(batch_id,selected,corrected,actor=actor,reason=reason))
            if st.button('移除此材料',disabled=not editable,key=f'remove_doc_{prefix}_{selected}'):
                perform(lambda:workspace.remove_document(batch_id,selected,actor=actor))
        invoices = [i for i,d in docs.items() if d['record']['category'] in {'invoice','hotel_invoice'}]
        payments = [i for i,d in docs.items() if d['record']['category']=='payment_proof']
        if invoices and payments:
            with st.form(f'pair_{prefix}'):
                inv = st.selectbox('配对发票',invoices,format_func=lambda i:docs[i]['name'])
                pay = st.selectbox('配对付款凭证',payments,format_func=lambda i:docs[i]['name'])
                confirmed = st.checkbox('我已核对原始材料，确认属于同一笔交易')
                if st.form_submit_button('保存人工配对',disabled=not editable):
                    perform(lambda:workspace.confirm_pair(batch_id,inv,pay,actor=actor,confirmed=confirmed))
        for pair in snap['pairs']:
            finding = json.loads(pair['finding_json'])
            st.info(finding['detail'])
            if st.button('撤销配对',key=f'unpair_{pair["id"]}',disabled=not editable):
                perform(lambda pair=pair:workspace.remove_pair(batch_id,pair['id'],actor=actor))
    with ledger:
        st.metric('本批次金额','¥'+money(sum(e['amount_cents'] for e in snap['expenses'])))
        entries = {e['id']:e for e in snap['expenses']}
        if entries:
            st.dataframe([{'说明':e['description'],'分类':e['category'],'金额':money(e['amount_cents']),'日期':e['expense_date'],'发票号码':e['invoice_id']} for e in entries.values()],hide_index=True)
        edit_id = st.selectbox('编辑费用或新增',[None]+list(entries),format_func=lambda i:'新增费用' if i is None else f'{entries[i]["description"]} · {i[:6]}',key=f'edit_{prefix}')
        entry = entries.get(edit_id,{})
        with st.form(f'expense_{prefix}_{edit_id}',clear_on_submit=edit_id is None):
            category = st.text_input('费用分类',value=entry.get('category','差旅费'))
            description = st.text_input('费用说明',value=entry.get('description',''))
            amount = st.text_input('金额（元）',value=money(entry['amount_cents']) if entry else '')
            expense_date = st.date_input('费用日期',value=date.fromisoformat(entry['expense_date']) if entry else date.today())
            invoice_id = st.text_input('发票号码',value=entry.get('invoice_id',''))
            options = [None]+list(docs)
            document_id = st.selectbox('关联材料',options,index=options.index(entry.get('document_id')),format_func=lambda i:'未关联' if i is None else docs[i]['name'])
            if st.form_submit_button('保存费用',disabled=not editable):
                perform(lambda:workspace.save_expense(batch_id,category=category,description=description,amount=amount,expense_date=expense_date,invoice_id=invoice_id,document_id=document_id,expense_id=edit_id,actor=actor))
        if edit_id and st.button('删除此费用',disabled=not editable,key=f'delete_expense_{prefix}'):
            perform(lambda:workspace.remove_expense(batch_id,edit_id,actor=actor))
    with review:
        st.caption('预审会检查材料、金额、预算、跨批次重复发票和证据。人工修正不会覆盖原始文本。提交只登记流程状态，不发送给学校。')
        rule_file = st.file_uploader('本批次学校规则包（可选 YAML）',type=['yaml','yml'],key=f'rules_{prefix}')
        if st.button('运行并保存智能预审',type='primary',disabled=batch['status'] in {'paid','cancelled'},key=f'audit_{prefix}'):
            def audit():
                rules = load_rule_pack(rule_file.getvalue()) if rule_file else None
                workspace.audit_batch(batch_id,rule_pack=rules,actor=actor)
            perform(audit)
        if snap['reviews']:
            report = report_from_dict(json.loads(snap['reviews'][-1]['report_json']))
            if not snap['review_current']:
                st.warning('材料或费用已修改，当前报告已过期，请重新预审。')
            st.write(f'最近预审：{report.status.value}')
            for finding in report.findings:
                with st.expander(f'[{finding.status.value}] {finding.title}'):
                    st.write(finding.detail)
                    st.write(finding.recommendation)
                    for ev in finding.evidence:
                        st.write(f'{ev.file_name} / {ev.locator}：{ev.excerpt}')
        targets = [s for s in ['submitted','approved','paid','draft','rejected','cancelled'] if s in TRANSITIONS[batch['status']]]
        if targets:
            with st.form(f'transition_{prefix}_{batch["status"]}'):
                target = st.selectbox('下一状态',targets,format_func=STATUS.get)
                note = st.text_area('处理说明（确认、报销、退回、取消时必填）')
                st.caption('“已确认”和“已报销”由操作人根据实际处理结果登记，系统不会自动批准或付款。')
                if st.form_submit_button('保存状态变更'):
                    perform(lambda:workspace.transition(batch_id,target,actor=actor,note=note,expected_revision=batch['revision']))
    with history:
        st.write(f'共 {len(snap["reviews"])} 次预审、{len(snap["events"])} 条操作记录')
        for item in reversed(snap['reviews']):
            with st.expander(f'预审版本 {item["revision"]} · {item["created_at"]}'):
                st.json(json.loads(item['report_json']))
        st.dataframe(snap['events'],hide_index=True,use_container_width=True)
        include_originals = st.checkbox('导出包包含原始材料',value=True,key=f'originals_{prefix}')
        if st.button('生成完整材料包 ZIP',key=f'export_{prefix}'):
            try:
                data = export_batch(workspace,batch_id,include_originals=include_originals)
                st.download_button('下载批次材料包',data,f'uniguard_{batch_id[:8]}.zip','application/zip',key=f'zip_{prefix}')
            except (ValueError,OSError) as exc:
                st.error(str(exc))
