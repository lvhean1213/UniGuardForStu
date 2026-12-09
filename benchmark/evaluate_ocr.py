"""OCR evaluation on generated scans or a local, consented manifest.

No external OCR service is used. Generated fixtures are synthetic and cannot
estimate real invoice accuracy. Run with --help for manifest and gate options.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import tempfile
import unicodedata
from pathlib import Path

from uniguard.parsers import parse_document
from uniguard.reconciliation import extract_record


def normalize(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', str(text))).casefold()


def edit_distance(expected, actual):
    previous = list(range(len(actual) + 1))
    for i, left in enumerate(expected, 1):
        current = [i]
        for j, right in enumerate(actual, 1):
            current.append(min(current[-1]+1, previous[j]+1, previous[j-1]+(left != right)))
        previous = current
    return previous[-1]


def evaluate(manifest: Path, *, lang='eng'):
    data = json.loads(manifest.read_text(encoding='utf-8'))
    if data.get('schema_version') != 1 or not isinstance(data.get('samples'), list) or not data['samples']:
        raise ValueError('Manifest requires schema_version=1 and nonempty samples')
    total_chars = total_errors = token_hits = token_total = field_hits = field_total = 0
    results = []
    identifiers = set()
    for sample in data['samples']:
        identifier = sample['id']
        if identifier in identifiers:
            raise ValueError('Duplicate sample id')
        identifiers.add(identifier)
        path = (manifest.parent / sample['file']).resolve()
        if not path.is_relative_to(manifest.parent.resolve()) or path.suffix.lower() not in {'.png','.jpg','.jpeg','.webp','.pdf'}:
            raise ValueError('Sample must be an image/PDF inside the manifest directory')
        expected = normalize(sample['expected_text'])
        if not expected:
            raise ValueError('Ground truth must not be empty')
        doc = parse_document(path.name, path.read_bytes(), enable_ocr=True, ocr_lang=lang)
        actual = normalize(doc.text)
        status = doc.metadata.get('ocr_status', [])
        statuses = status if isinstance(status, list) else [status]
        engine_ok = bool(statuses) and all(s in {'success', 'no_text_detected'} for s in statuses)
        errors = edit_distance(expected, actual)
        total_chars += len(expected)
        total_errors += errors
        tokens = sample.get('expected_tokens', [])
        hits = sum(normalize(t) in actual for t in tokens)
        token_total += len(tokens)
        token_hits += hits
        extracted = extract_record(doc)
        field_results = {key: normalize(extracted.get(key) if extracted.get(key) is not None else '') == normalize(value)
                         for key,value in sample.get('expected_fields', {}).items()}
        field_hits += sum(field_results.values())
        field_total += len(field_results)
        results.append({'id': identifier, 'file': sample['file'], 'engine_ok': engine_ok,
                        'ocr_status': statuses, 'character_error_rate': errors/len(expected),
                        'token_hits': hits, 'token_count': len(tokens), 'field_matches': field_results,
                        'recognized_text': doc.text})
    return {'schema_version': 1, 'dataset': data.get('name', manifest.name),
            'synthetic': data.get('synthetic', False), 'language': lang, 'samples': len(results),
            'engine_failures': sum(not r['engine_ok'] for r in results),
            'character_error_rate': total_errors/total_chars,
            'token_recall': token_hits/token_total if token_total else None,
            'field_accuracy': field_hits/field_total if field_total else None,
            'field_count': field_total, 'results': results,
            'normalization': 'Unicode NFKC, casefold, remove whitespace; CER is micro-averaged and may exceed 1.',
            'limitation': 'Synthetic scans are regression fixtures, not evidence of real-world invoice accuracy. Native text PDFs are rejected as OCR successes.'}


def generate_samples(directory: Path, *, bilingual=False):
    import fitz
    from PIL import Image, ImageEnhance, ImageFilter
    directory.mkdir(parents=True,exist_ok=True)
    definitions = [
        ('invoice_clean', 'INVOICE\nInvoice number: 87654321\nAmount: 128.50\nDate: 2026-12-09', ['87654321','128.50'], {}, 'clean'),
        ('payment_scan', 'PAYMENT RECEIPT\nOrder: 12345678\nAmount: 128.50\nDate: 2026-12-09', ['12345678','128.50'], {}, 'pdf'),
        ('invoice_dim', 'INVOICE\nInvoice number: 98765432\nAmount: 240.00', ['98765432','240.00'], {}, 'dim'),
        ('payment_blur', 'PAYMENT RECEIPT\nOrder: 23456789\nAmount: 320.75', ['23456789','320.75'], {}, 'blur'),
        ('invoice_rotated', 'INVOICE\nInvoice number: 76543210\nAmount: 86.20', ['76543210','86.20'], {}, 'rotate'),
    ]
    if bilingual:
        definitions.extend([
            ('发票_clean', '电子发票\n发票号码：87654321\n发票金额：128.50\n开票日期：2026-12-09', ['87654321','128.50'], {'invoice_id':'87654321','amount':'128.50'}, 'clean'),
            ('付款凭证_scan', '付款凭证\n支付金额：128.50\n订单号：12345678', ['12345678','128.50'], {'order_id':'12345678','amount':'128.50'}, 'pdf'),
        ])
    samples = []
    for name,text,tokens,fields,variant in definitions:
        pdf = fitz.open()
        page = pdf.new_page(width=620,height=260)
        page.insert_text((30,50),text,fontsize=22,fontname='china-s' if fields else 'helv',lineheight=1.65)
        pix = page.get_pixmap(matrix=fitz.Matrix(2,2),alpha=False)
        image = Image.open(io.BytesIO(pix.tobytes('png'))).convert('RGB')
        pdf.close()
        if variant == 'dim':
            image = ImageEnhance.Contrast(image).enhance(.45)
        elif variant == 'blur':
            image = image.filter(ImageFilter.GaussianBlur(.65))
        elif variant == 'rotate':
            image = image.rotate(1.2,expand=True,fillcolor='white')
        buffer = io.BytesIO()
        image.save(buffer,format='PNG')
        content = buffer.getvalue()
        suffix = '.png'
        if variant == 'pdf':
            scanned = fitz.open()
            page = scanned.new_page(width=620,height=260)
            page.insert_image(page.rect,stream=content)
            content = scanned.tobytes()
            scanned.close()
            suffix = '.pdf'
        file = name + suffix
        (directory/file).write_bytes(content)
        samples.append({'id':name,'file':file,'expected_text':text,'expected_tokens':tokens,'expected_fields':fields})
    manifest = directory/'manifest.json'
    manifest.write_text(json.dumps({'schema_version':1,'name':'UniGuard generated OCR scans','synthetic':True,'samples':samples},ensure_ascii=False,indent=2),encoding='utf-8')
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',type=Path,help='Local JSON manifest; see docs/ocr-evaluation.md')
    parser.add_argument('--lang',default='eng')
    parser.add_argument('--bilingual',action='store_true',help='Add Chinese synthetic fields; requires chi_sim+eng')
    parser.add_argument('--output',type=Path)
    parser.add_argument('--max-cer',type=float,default=0.15)
    parser.add_argument('--min-token-recall',type=float,default=0.9)
    parser.add_argument('--min-field-accuracy',type=float,default=0.8)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='uniguard-ocr-') as temp:
        manifest = args.manifest or generate_samples(Path(temp),bilingual=args.bilingual)
        report = evaluate(manifest,lang=args.lang)
    report['passed'] = (report['engine_failures']==0 and report['character_error_rate']<=args.max_cer
                        and (report['token_recall'] is None or report['token_recall']>=args.min_token_recall)
                        and (report['field_accuracy'] is None or report['field_accuracy']>=args.min_field_accuracy))
    report['thresholds'] = {'max_cer':args.max_cer,'min_token_recall':args.min_token_recall,'min_field_accuracy':args.min_field_accuracy}
    output = json.dumps(report,ensure_ascii=False,indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(output,encoding='utf-8')
    print(output)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
