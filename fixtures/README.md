# Practice Desk Demo Fixtures Guide

Place or extract `UBI_SDE_Dense_Demo_Fixtures_Candidate.zip` at the repository parent (`../UBI_SDE_Dense_Demo_Fixtures`) or pass `--fixtures-dir` to `ingest_demo_fixtures.py`.

## Workspace Mapping
- `01_Juniper_Transit/` -> **Juniper Transit** (Firm A)
- `02_Meridian_Venue_Works/` -> **Meridian Venue Works** (Firm A)
- `03_Cedar_Fulfilment/` -> **Cedar Fulfilment** (Firm A)
- `04_OCR_And_Recovery/` -> OCR & recovery fixtures (`01_text_invoice.pdf`, `03_scanned_invoice.png`, `timber_invoice_handwritten_page.png`, `timber_invoice_handwritten_rotated.jpg`, `corrupted_invoice_expected_failure.pdf`)

None of these filenames, vendors, GSTINs, or answers are hard-coded in the backend or frontend.
