# Synthetic reimbursement demo

These files are fictional examples for testing the MVP. They do not represent any university's financial rules and must not be used as real reimbursement evidence.

## Try it

1. Run `streamlit run app.py`.
2. Select **研究生报账预审**.
3. Upload the four `.txt` files in this folder.
4. Enter declared total `1480`, line items `1480`, invoice amount `1480`, and payment amount `1380`.
5. Enter conference dates `2026-10-12` to `2026-10-14` and lodging dates `2026-10-11` to `2026-10-15`.
6. Run the preflight. The app should flag the invoice/payment difference and ask for human review of lodging outside the conference dates.

The sample intentionally contains a discrepancy so users can see the review workflow.
