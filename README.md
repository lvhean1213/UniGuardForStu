# UniGuardForStu

**UniGuard** is an evidence-backed preflight assistant for university students and graduate researchers. It checks a bundle of documents before submission and helps identify missing materials, cross-document field conflicts, reimbursement arithmetic discrepancies, and date ranges that need human review.

> MVP 0.1 is a local-first prototype. It is not an official university, tax, financial, or audit approval system. It does not verify signatures or stamp authenticity, and it does not decide whether an expense is reimbursable under a particular institution's policy.

## MVP 0.1 capabilities

### SubmitGuard
- Upload PDF, DOCX, XLSX, CSV, TXT, Markdown, and common image files.
- Compare uploaded files with a user-provided required-document checklist.
- Extract labeled fields such as name, student ID, phone, graduation date, project ID/name, and selected amounts.
- Flag conflicts across documents with source file and page/paragraph/cell evidence locations.
- Detect byte-identical duplicate files.
- Read image dimensions and mark image content/signature/stamp checks for human review.

### ReimbursementGuard
- Reuse submission checks for reimbursement bundles.
- Recalculate a declared total from user-entered line-item amounts using Decimal arithmetic.
- Compare invoice and payment amounts when a pair is supplied.
- Compare conference and lodging date ranges; out-of-window lodging is sent for human review rather than automatically called non-compliant.
- Export an audit report as JSON or Markdown.

## Quick start

Requires Python 3.11 or newer.

```bash
git clone https://github.com/lvhean1213/UniGuardForStu.git
cd UniGuardForStu
python -m venv .venv
# Windows PowerShell: .venv\\Scripts\\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
streamlit run app.py
```

Open the local URL printed by Streamlit (usually http://localhost:8501).

## Tests

```bash
pytest
```

## Typical workflow

1. Select **材料提交预审** or **研究生报账预审**.
2. Upload the files for one submission bundle.
3. Edit the required-document checklist to match the actual school/department notice.
4. For reimbursement, optionally enter the declared total, line-item amounts, invoice/payment pair, and conference/lodging dates.
5. Click **开始预审**, inspect each finding and its evidence location, then export JSON or Markdown.

## Architecture

```text
PDF / DOCX / XLSX / CSV / TXT / Images
                 |
          Document Parsers
                 |
       Evidence + Field Extraction
                 |
          Deterministic Rules
          /               \\
   SubmitGuard        ReimbursementGuard
          \\               /
           Findings + Evidence
                  |
         PASS / WARNING / FAIL /
          NEEDS_HUMAN_REVIEW
                  |
        Streamlit UI + JSON/MD
```

The MVP uses deterministic code for file metadata, arithmetic, and date comparisons. LLM-based requirement interpretation is not required for this release.

## Supported formats and limitations

| Format | MVP behavior |
|---|---|
| PDF | Extract text by page using PyMuPDF; scanned PDFs may have no extractable text |
| DOCX | Extract paragraphs and tables |
| XLSX | Extract non-empty cells with sheet/cell coordinates |
| CSV/TXT/MD | Extract text by line |
| PNG/JPG/JPEG/WEBP | Read dimensions and metadata; OCR is not enabled |

Known limitations:
- Requirement matching is keyword-based and must be reviewed by the user.
- Field extraction is label-based; it does not infer unlabeled facts.
- Scanned PDFs and images need OCR in a later release.
- Signature and stamp presence/authenticity are not verified.
- School-specific reimbursement caps, eligible categories, and approval chains are not encoded by default.
- Invoice/payment differences and travel-date exceptions are flagged for human review, not treated as proof of misconduct.

## Privacy

- Run locally for sensitive student and finance documents.
- Do not commit real invoices, IDs, transcripts, bank details, API keys, or .env files.
- Use synthetic or redacted files in issues, pull requests, and demos.
- Uploaded files are processed in the running app session; this MVP does not persist them to a database.

## Roadmap

- V0.2: configurable Rule Packs (YAML/JSON), better Chinese field extraction, PDF page preview, optional OCR.
- V0.3: school-specific reimbursement rules with source citations and effective dates.
- V0.4: reusable student profile fields, batch report generation, and review workflow.
- Later: optional LLM-assisted requirement parsing with human confirmation and evaluation benchmarks.

## License

MIT.
