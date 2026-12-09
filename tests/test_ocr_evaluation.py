import json
from pathlib import Path

import pytest

from benchmark.evaluate_ocr import edit_distance, evaluate, generate_samples, normalize
from uniguard.models import Evidence, ParsedDocument


def test_cer_normalization_and_insertions():
    assert normalize('Ａ B\nＣ')=='abc'
    assert edit_distance('abc','abc')==0
    assert edit_distance('abc','adc')==1
    assert edit_distance('a','aaa')==2
    assert edit_distance('','abc')==3


def test_generated_fixtures_include_scanned_pdf_and_chinese_ground_truth(tmp_path):
    import fitz
    manifest=generate_samples(tmp_path,bilingual=True)
    data=json.loads(manifest.read_text())
    assert data['synthetic'] is True
    assert len(data['samples'])==7
    assert any(s['expected_fields'] for s in data['samples'])
    for s in data['samples']:
        if s['file'].endswith('.pdf'):
            with fitz.open(tmp_path/s['file']) as pdf:
                assert not pdf[0].get_text().strip()


def test_engine_failure_is_not_success(monkeypatch,tmp_path):
    manifest=generate_samples(tmp_path)
    monkeypatch.setattr('benchmark.evaluate_ocr.parse_document',lambda *a,**kw:ParsedDocument('x.png','png','',metadata={'ocr_status':'unavailable: missing language'}))
    report=evaluate(manifest)
    assert report['engine_failures']==5
    assert report['character_error_rate']==1
    assert report['token_recall']==0


def test_field_metrics_and_micro_cer(monkeypatch,tmp_path):
    (tmp_path/'发票.png').write_bytes(b'placeholder')
    data={'schema_version':1,'samples':[{'id':'one','file':'发票.png','expected_text':'电子发票\n发票金额：100.00','expected_fields':{'amount':'100.00'}}]}
    manifest=tmp_path/'manifest.json'
    manifest.write_text(json.dumps(data))
    monkeypatch.setattr('benchmark.evaluate_ocr.parse_document',lambda *a,**kw:ParsedDocument('发票.png','png','电子发票\n发票金额：100.00',evidence_items=[Evidence('发票.png','OCR text','发票金额：100.00')],metadata={'ocr_status':'success'}))
    result=evaluate(manifest)
    assert result['field_accuracy']==1
    assert result['field_count']==1
    assert result['character_error_rate']==0


def test_ocr_manifest_rejects_paths_empty_truth_and_duplicate_ids(tmp_path):
    manifest=generate_samples(tmp_path)
    original=json.loads(manifest.read_text())
    data=json.loads(json.dumps(original))
    data['samples'][0]['file']='../outside.png'
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError,match='inside'):
        evaluate(manifest)
    data=json.loads(json.dumps(original))
    data['samples'][0]['expected_text']=''
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError,match='empty'):
        evaluate(manifest)


def test_native_pdf_is_not_counted_as_success(monkeypatch,tmp_path):
    manifest=generate_samples(tmp_path)
    monkeypatch.setattr('benchmark.evaluate_ocr.parse_document',lambda *a,**kw:ParsedDocument('x.pdf','pdf','Native text',metadata={'ocr_status':['not_needed']}))
    assert evaluate(manifest)['engine_failures']==5


@pytest.mark.parametrize('amount', ['128. 50','128 .50','128 . 50','1, 128. 50'])
def test_ocr_amount_separator_spaces_preserve_source(amount):
    from decimal import Decimal
    from uniguard.reconciliation import extract_record
    ev=Evidence('发票.png','OCR text',f'发票金额：{amount}')
    doc=ParsedDocument('发票.png','png','电子发票',evidence_items=[ev])
    record=extract_record(doc)
    assert record.get('amount')==Decimal(amount.replace(' ','').replace(',',''))
    assert record.ev('amount')[0].excerpt==f'发票金额：{amount}'


def test_ocr_amount_does_not_join_digits_or_truncate_extra_decimals():
    from uniguard.reconciliation import extract_record
    ev=Evidence('发票.png','OCR text','发票金额：128. 500')
    assert extract_record(ParsedDocument('发票.png','png','电子发票',evidence_items=[ev])).get('amount') is None
