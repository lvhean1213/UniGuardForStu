# Changelog

## 0.7.0
- Added a multi-project, multi-batch Streamlit workspace with project/category budgets, expense editing, status lifecycle and dashboards.
- Added SQLite persistence for original materials, parsed evidence, manual corrections, multiple confirmed pairs, audit versions and operator events.
- Added atomic budget reservations and global duplicate invoice guards on submission/confirmation/payment; returns/cancellations release reservations.
- Added revision-aware preflight, original/corrected field checks and explicit human status notes.
- Added ZIP export with original files, XLSX/CSV, checklist, all review history and SHA-256 manifests; spreadsheet formula escaping.
- Added transactional versioned database migrations, online backup/status CLI and rollback/upgrade/concurrency tests.
- Added generated English/Chinese OCR scan evaluation, CER/token/field metrics and CI gates with real Tesseract.
- Fixed OCR amount extraction when Tesseract inserts whitespace around decimal/group separators, retaining original evidence.
- Extended CI to Python 3.11/3.12, Streamlit UI tests, wheel builds and downloadable test/OCR results.
- Preserved the original single-review page and V0.6 exact native-PDF evidence highlighting.
- Added usage, migration, backup, OCR and testing documentation. No authentication or authoritative financial approval is implied.

## 0.6.0
- Added line-level PDF evidence excerpts while preserving page locators and explicit OCR provenance.
- Added exact-text highlighting for matching native PDF text in an in-memory page preview.
- Added page-only fallback for OCR evidence without saved word boxes, image-only/scanned PDFs, long excerpts, out-of-range pages and unmatched text.
- Kept original uploaded PDF bytes immutable; preview annotations are never written back to source files.
- Added regression tests for exact highlights, OCR/page-only fallbacks, strict locators, unmatched text and source immutability.

## 0.5.0
- Added grayscale, autocontrast and bounded upscaling preprocessing before Tesseract OCR.
- Added OCR fallback for PDF pages with sparse native text layers, including mixed text/scanned pages.
- Added per-page OCR diagnostics with native/OCR character counts and selected text source; no uncalibrated confidence score is presented.
- Added editable invoice/payment field review in Streamlit while preserving original source evidence and uploaded files.
- Added explicit user-confirmed invoice/payment pairing and amount comparison; every result remains NEEDS_HUMAN_REVIEW.
- Added downloadable corrected-field JSON/CSV and reimbursement checklist Markdown/CSV exports.
- Added tests for OCR fallback, preprocessing, checklist exports, and manual pairing safeguards.

## 0.4.0
- Added explicitly labeled Chinese invoice number, issue date, buyer, seller, order ID and amount extraction.
- Added conservative candidate grouping of multiple invoices and payments sharing the same explicit order number.
- Detects duplicate invoice numbers or payment transaction IDs and blocks automatic summation for such groups.
- Reports unlinked documents and missing amounts instead of guessing transaction relationships.
- Prevents automatic claim-total comparison when duplicate invoice numbers are present.
- Added a local Streamlit extracted-fields view and a fully synthetic, reproducible finding-type benchmark.
- Findings are review aids, not official invoice or reimbursement verification.

## 0.3.0
- Added conservative extraction of labeled names, amounts and dates from invoice, payment, reimbursement and conference files.
- Added candidate invoice/payment reconciliation with original evidence locations; ambiguous links and differences require human review.
- Added claim amount versus invoice-total comparison and conference/hotel date checks when enough fields are present.
- Added on-demand local PDF page and raster image preview in Streamlit, tied to findings.
- Added synthetic regression tests; no external AI service is needed.

## 0.2.0
- Added heuristic document type classification for common student and reimbursement files.
- Added versioned YAML campus Rule Packs with schema validation.
- Rule Packs remain inactive until explicitly marked `confirmed: true`.
- Added policy text candidate extraction and downloadable draft Rule Pack generation.
- Added optional OCR for scanned PDFs and images (requires Tesseract binary and language data).
- Added GitHub Actions workflow to run pytest on pushes and pull requests.

## 0.1.0
- Added local Streamlit UI for submission and reimbursement preflight.
- Added PDF, DOCX, XLSX, CSV, text, and image metadata parsers.
- Added required-document, duplicate-file, field consistency, arithmetic, and date-window checks.
- Added evidence locators and JSON/Markdown report export.
- Added initial unit tests.
