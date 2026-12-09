# UniGuardForStu

**UniGuard** is an evidence-backed preflight assistant for university students and graduate researchers. It reviews a bundle of documents before submission and helps identify missing materials, likely document types, cross-document field conflicts, reimbursement arithmetic discrepancies, and policy checks that require human review.

> V0.7 is a local-first prototype. It is not an official university, tax, financial, or audit approval system. It does not verify signature or stamp authenticity, and it does not determine whether an expense is reimbursable unless the user has configured and confirmed the applicable institutional rules.

## V0.7 capabilities

### Multi-project reimbursement workspace
- Persistent projects, optional category budgets, multiple batches, expense ledgers and source documents in a versioned SQLite database.
- Draft → submitted → approved → paid workflow with return/cancellation, explicit operator notes, revision-aware audits, and live budget/duplicate-invoice checks inside write transactions.
- Dashboards for available budget, in-flight reservations, reimbursed totals, batch status, categories and expense months.
- Persistent manual corrections, multiple confirmed invoice/payment pairs, immutable original bytes and audit/event history.
- ZIP export with original materials (optional), Excel/CSV ledger, checklist, reports, JSON history and SHA-256 manifest.
- Transactional schema migrations, online backup CLI, real Tesseract synthetic OCR evaluation and Streamlit interaction tests.
- Local/trusted shared workspace only: operator labels are not authentication; no roles, tenant isolation, bank payments or authoritative invoice verification.

**中文操作与部署文档：** [V0.7 使用说明](docs/v0.7-guide.md) · [数据库迁移与备份](docs/database-migrations.md) · [OCR 评测](docs/ocr-evaluation.md) · [测试与验证](docs/testing.md)

### SubmitGuard
- Upload PDF, DOCX, XLSX, CSV, TXT, Markdown, and common image files.
- Compare uploaded files with a user-provided required-document checklist.
- Extract labeled fields such as name, student ID, phone, graduation date, project ID/name, and selected amounts.
- Flag conflicts across documents with source file and page/paragraph/cell evidence locations.
- Detect byte-identical duplicate files.
- Heuristically classify common documents: invoice, payment proof, conference notice, reimbursement form, travel ticket, transcript, application form, award certificate, and identity document.
- Mark low-confidence classifications for human review.

### ReimbursementGuard
- V0.4: extract explicitly labeled Chinese invoice fields (发票号码、开票日期、价税合计、购买方、销售方、订单号) and payment order references.
- V0.4: group **multiple** invoices and payments only when their **explicit order identifiers match**. Show candidate group totals and mismatches with file evidence; never pair by amount or upload order alone.
- V0.4: flag duplicate invoice numbers/transaction IDs and prevent automatic summation of affected groups.
- V0.5: preprocess OCR inputs with grayscale, autocontrast and bounded upscaling; retry PDF pages with sparse native text layers to support mixed text/scanned documents.
- V0.5: display page-level OCR diagnostics (native text count, OCR text count, selected source and engine status) without presenting heuristic confidence as a probability.
- V0.5: let users correct extracted invoice/payment fields in the local Streamlit session, with original source evidence retained and downloadable corrected-field JSON/CSV.
- V0.5: let users explicitly select an invoice and payment proof, confirm their relationship after checking the originals, and compare the corrected amounts. The resulting finding always remains NEEDS_HUMAN_REVIEW.
- V0.5: export the user-provided reimbursement checklist as Markdown or CSV, with candidate filenames and missing-item prompts.
- V0.6: retain PDF evidence as page-level, line-level excerpts so extracted fields can be traced back to the source page.
- V0.6: search the PDF's native text layer for the exact evidence excerpt and draw highlights on an in-memory page preview; the uploaded PDF bytes are never changed.
- V0.6: clearly fall back to page-only preview when evidence came from OCR without saved word boxes, the PDF page has no searchable text layer, the excerpt is too long, or exact text search finds no match.

- Automatically extract explicitly labeled invoice, payment, reimbursement, meeting and hotel date fields from supported text-based files.
- Offer a candidate comparison for a single invoice/payment pair; for multiple documents, group only by an explicitly shared order ID and keep the result in human review.
- Flag name differences, claim-vs-invoice sums and lodging dates outside a meeting as **NEEDS_HUMAN_REVIEW**, with original file evidence.
- In the Streamlit report, choose a finding and preview the underlying PDF page or raster image locally. Other formats retain text/locator evidence.
- Reuse submission checks for reimbursement bundles.
- Recalculate a declared total from user-entered line-item amounts using Decimal arithmetic.
- Compare invoice and payment amounts when a pair is supplied.
- Compare conference and lodging date ranges; out-of-window lodging is sent for human review rather than automatically called non-compliant.
- Apply user-configured campus Rule Packs after they have been explicitly confirmed.
- Export audit reports as JSON or Markdown.

### Campus Rule Pack
- Load versioned YAML rules for required document types, required fields, and amount limits.
- Validate Rule Pack schema and reject unsupported rule types.
- Upload a school policy PDF/DOCX/TXT/Markdown file and extract candidate clauses using transparent keyword patterns.
- Download a draft YAML Rule Pack. Drafts default to `confirmed: false` and cannot enforce policy until a human reviews the source policy and changes it to `confirmed: true`.

### Optional OCR
- OCR can be attempted for scanned PDF pages and image uploads.
- Install the Python optional dependency and the external Tesseract executable plus the required language data.
- OCR output is evidence for review, not a guarantee of accurate recognition.

## Quick start

Requires Python 3.11 or newer.

```bash
git clone --branch feat/mvp-v0.7 https://github.com/lvhean1213/UniGuardForStu.git
cd UniGuardForStu
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
streamlit run app.py --server.address 127.0.0.1
```

Open the local URL printed by Streamlit (usually http://localhost:8501). The default page is the persistent project workspace. Select “单次材料预审” for the original session-only workflow. Set `UNIGUARD_DB_PATH` to a stable path (default `data/uniguard.sqlite3`). Database initialization/migration is automatic; `.env` files are not loaded automatically.

### Enable OCR (optional)

Install Tesseract on the operating system and install the Chinese and English language packs. Then:

```bash
pip install -e ".[dev,ocr]"
```

On Ubuntu/Debian, the system packages are commonly named `tesseract-ocr` and `tesseract-ocr-chi-sim`. The Tesseract executable must be available on PATH. If it is unavailable, UniGuard reports OCR as unavailable and continues without OCR text.

## Synthetic linkage benchmark

After installing the project dependencies, run:

```bash
python -m benchmark.evaluate_v0_4
```

The evaluator runs 12 manually labeled synthetic scenarios from
[`benchmark/scenarios_v0_4.json`](benchmark/scenarios_v0_4.json).
It reports **scenario-level finding-type** exact match, precision and recall.
These metrics are useful for reproducibility and regressions; **they do not
measure accuracy on real receipts, OCR scans, different schools, or invoices**.
Use `pytest` to run the full regression suite.

## Tests

```bash
pytest
```

GitHub Actions runs Python 3.11/3.12 tests, compile checks, migration CLI, wheel builds and the linkage benchmark on pushes to `main`/`feat/mvp-v0.7` and PRs targeting `main`/`feat/mvp-v0.6`. A separate job installs real Tesseract plus Chinese/English language data, gates synthetic OCR metrics, and uploads its JSON measurements.

## V0.3 example: automatic reimbursement reconciliation

The synthetic sample bundle is available at [examples/demo_reimbursement](examples/demo_reimbursement/).
Select **研究生报账预审**, upload the sample TXT files, and click **开始预审**.
V0.3 automatically reads labeled invoice/payment amounts, reimbursement claim and conference/hotel dates.
In this sample it flags a ¥100 invoice/payment difference and lodging outside the meeting window.
Review the **证据定位与文件预览** section to inspect a finding's source; for PDFs whose locator is `Page N`, the selected page is rendered locally.

**Important:** These are only candidates, not accounting approvals. One invoice plus one payment proof may still refer to different transactions, and invoice totals may include expenses that cannot be claimed. This version never labels a discrepancy as fraud or school-policy noncompliance.

## Typical workflow

1. Select **材料提交预审** or **研究生报账预审**.
2. Upload the files for one submission bundle.
3. Edit the required-document checklist to match the actual school/department notice.
4. Optionally upload an institutional policy document to draft candidate rules.
5. Review the candidate rules against the original policy. Do not enable a Rule Pack until it has been verified by a person familiar with the institution's current policy.
6. Optionally upload a previously reviewed YAML Rule Pack.
7. For reimbursement, optionally enter the declared total, line-item amounts, invoice/payment pair, and conference/lodging dates.
8. Click **开始预审** and inspect each finding and its evidence.
9. In reimbursement mode, correct OCR-extracted fields in the editable table; the original file and evidence excerpt remain unchanged.
10. If you have checked the original documents, manually select an invoice and payment proof, tick the explicit confirmation box, and generate a human-review amount comparison.
11. Export the corrected field table (JSON/CSV), reimbursement checklist (Markdown/CSV), and audit report (JSON/Markdown).

## Synthetic demo data

See [examples/demo_reimbursement](examples/demo_reimbursement/). The bundle is intentionally fictional and contains an invoice/payment amount mismatch and lodging dates outside the conference window so you can see the human-review workflow.

## Example Rule Pack

See [rules/examples/reimbursement_template.yaml](rules/examples/reimbursement_template.yaml). It is intentionally unconfirmed and contains illustrative placeholders, not a real university's reimbursement policy.

A Rule Pack uses `schema_version: 1` and must include `pack_id`, `name`, `institution`, `rules`, and a boolean `confirmed`. Supported rule types:

- `required_document`: require a recognized document category.
- `required_field`: check whether a labeled field was extracted from a recognized document.
- `amount_limit`: compare an extracted amount field with a configured upper limit.

## Architecture

```text
PDF / DOCX / XLSX / CSV / TXT / Images
                 |
          Document Parsers
       (optional Tesseract OCR)
                 |
       Evidence + Field Extraction
                 |
       Heuristic Document Classifier
                 |
          Deterministic Rules
          /               \\
   SubmitGuard        ReimbursementGuard
          \\               /
          Campus Rule Pack
                  |
         PASS / WARNING / FAIL /
          NEEDS_HUMAN_REVIEW
                  |
        Streamlit UI + JSON/MD
```

The MVP uses deterministic code for file metadata, arithmetic, and date comparisons. Document classification and policy clause extraction are transparent keyword heuristics. LLM-based requirement interpretation is not required or included in this release.

## Supported formats and limitations

| Format | MVP behavior |
|---|---|
| PDF | Extract text by page using PyMuPDF; scanned pages can optionally use OCR |
| DOCX | Extract paragraphs and tables |
| XLSX | Extract non-empty cells with sheet/cell coordinates |
| CSV/TXT/MD | Extract text by line |
| PNG/JPG/JPEG/WEBP | Read dimensions and optionally OCR text |

Known limitations:
- Requirement matching and document classification are heuristic; ambiguous results require human review.
- Policy candidate extraction is not a legal/policy interpretation system. It may miss clauses, misunderstand exceptions, or extract irrelevant statements.
- A draft Rule Pack is never active by default. A person must verify it against the source policy and set `confirmed: true`.
- Amount-limit checks only work when the configured field can be extracted. No school-specific rules are enabled by default.
- Multi-document groups require matching, explicitly labeled order numbers, but those numbers do not verify financial transactions. Multiple payments can include refunds or split charges and must be checked manually.
- Automatic reconciliation does **not** perform complete Chinese VAT invoice verification, bank transaction verification or authoritative linkage of multiple transactions.
- Field extraction is label-based; it does not infer unlabeled facts.
- OCR accuracy depends on scan quality, Tesseract installation, language data and document layout. Preprocessing and sparse-page fallback are usability improvements, not a guarantee of accurate extraction.
- PDF text highlights are generated only from exact searches in the native PDF text layer. OCR evidence without persisted word bounding boxes is shown at page level only; no coordinates are guessed.
- Evidence highlighting is a temporary raster preview. It does not alter, annotate, or replace the uploaded source PDF.
- In the project workspace, manual corrections and pairing history persist without changing source files; editing content invalidates the current audit. The legacy single-review page remains session-local.
- A user-confirmed invoice/payment pair records the user's explicit selection; it does not independently verify the relationship or transaction authenticity.
- Checklist matches are heuristic candidate filenames, not confirmation that a required document is complete or compliant.
- Signature and stamp presence/authenticity are not verified.
- Invoice/payment differences and travel-date exceptions are flagged for human review, not treated as proof of misconduct.

## Privacy

- Run locally for sensitive student and finance documents.
- Do not commit real invoices, IDs, transcripts, bank details, API keys, or `.env` files.
- Use synthetic or redacted files in issues, pull requests, and demos.
- Project workspace uploads, parsed text, corrected fields, reports and logs persist in the local SQLite database. Keep backups secure and do not expose the unauthenticated app publicly. The legacy single-review page remains session-only. Exported JSON/reports can contain personal data even if original attachments are omitted.

## Roadmap

- Real-world OCR evaluation on independently labeled, consented/redacted samples (not included in the synthetic CI benchmark).
- Authenticated multi-user roles, reusable student profile fields, and additional workflow integrations.
- Later: optional LLM-assisted requirement parsing with human confirmation, institution-specific rule versioning, and evaluation benchmarks.

## License

MIT.
