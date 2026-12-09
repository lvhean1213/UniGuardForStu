# Changelog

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
