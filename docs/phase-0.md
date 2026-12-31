# Phase 0 audit

Branch `phase-0-audit`. Local checks only. There is no live FDMS or TaRMS connection. Keep real client data out of this build.

## Reproduction

Run `pytest -q tests/test_phase0.py --runxfail` to expose 31 failures and 3 passing controls. The original suite passed 220 tests. Normal pytest uses strict expected failures so an unexpected pass requires review. Remove the corresponding marker as each defect is fixed. No original expectation changed. The tests use synthetic data and a temporary database.

**Highest risks** — An omitted VAT amount can receive local approval, and a visitor with a workspace ID can read the ledger. Neither test measures production incidence.

| Finding | Evidence in tests/test_phase0.py |
| --- | --- |
| Confirmed gross-price error | `test_inclusive` reports expected subtotal 10.00 and VAT 1.55 against printed 8.66 and 1.34. The comparison in src/validator.py detects a gross line total when units are net. Equal unit extensions and printed totals leave gross units untreated. |
| Exclusive works in the control | `test_exclusive_and_wrong_tax_control` accepts the net case and rejects an overstated VAT amount even when the grand total balances. |
| Confirmed rounding and table gaps | `test_line_rounding` shows two 0.04 lines rounding separately to 0.02 tax versus 0.01 together. This is a product test, not a statutory tolerance. `test_tax_table` loses the printed VAT in a synthetic rate row. No per-rate table reaches validation. |
| Confirmed adjustment limitations | `test_adjustment` rejects negative discount and rounding rows on a sale at schema validation. `test_charge` drops standalone service charge, levy, tip and deposit amounts. These cases establish representation gaps only. Tax treatment remains open. |
| Mixed rates already partly supported | Existing test_validator.py cases including `test_mixed_summary_requires_exact_sum` cover standard with zero-rated or exempt lines. This does not establish support for arbitrary printed tax legends. |
| Confirmed tender confusion | `test_tender` treats numeric cash, card and change rows as goods. No structured split-payment reconciliation was found. No exchange rate is inferred. |
| Confirmed QR number mismatch | `test_distinct_numbers` compares global 42 with daily 1. Only the counter is stored. Check src/ingest.py duplicate keys, src/tarms.py aliases and the extraction prompt before changing this mapping. |
| Confirmed restrictive QR parser | `test_spec_example` rejects the published example. Recognition of the format does not establish trust in the host. |
| Partly confirmed registration gaps | `test_details` reads the supplier VAT number but loses buyer VAT and address. The validator does not require supplier VAT. It checks buyer name and TIN on tax invoices or when a workspace buyer is supplied. Registration status and exceptions need explicit handling before introducing flags. |
| Confirmed slip failures | `test_slip` loses the item, day-first timestamp, VAT and invoice identifier. The supplied three fragments contain no identifier, so the test adds an explicit synthetic INV # line. `test_two_lines` and `test_grouping` also fail. `test_existing_formats` passes for a separate value line, comma grouping and ZWG normalization. |
| Confirmed missing amounts become zero | `test_unknown` covers all three totals. The online prompt also explicitly requests zero. `test_omitted_vat_review` supplies high confidence to isolate validation. An exempt sale with no VAT line passes just like printed zero. This is a parser and validator reproduction, not an end-to-end OCR accuracy result. |
| Confirmed review and scanning gaps | `test_raw_review` and `test_confidence` find no retained transcription or field scores in the extracted model. `test_qr_retry` simulates a decoder miss and observes one attempt. |
| Confirmed anonymous access | `test_private_ledger` gets HTTP 200 without a bearer token. Existing test_tarms.py visitor tests also document open queue and history reads. Some operations already require the shared secret. |

## Scope of later phases

- **Capture** — src/extractor.py supports multi-page rendering and text extraction, EXIF orientation and offline selection. Dialog.tsx requires consent for external processing. No receipt-specific perspective correction or multipart assembly was evident. Unmeasured cases include faded paper, blur, skew, shadows, clipping, long slips, real A4 layouts and QR recovery rates.
- **Evaluation** — Existing samples and ground truth are synthetic. No real supplier set was supplied. Real accuracy, false approvals and false flags are unknown.
- **Interface** — Dialog.tsx already catches individual upload failures and continues the loop. It summarizes failures after processing. Receipt.tsx already supports adding and removing lines. Workspace.tsx includes search. Per-file retry, durable offline uploads, navigation persistence, correction suggestions, supplier follow-up, phone performance and accessibility have no acceptance result here.
- **Deployment** — src/api.py already rejects receipt files over 12 MiB. This does not test proxy or multipart limits. The README documents shared access and unencrypted storage. No live deployment, backup restoration, encryption, retention, log redaction, rate limiting or POTRAZ assessment was tested.

## Source checks and limits

1. [VAT Act, Chapter 23:12, s.20(4)](https://zimlii.org/akn/zw/act/2002/12/eng@2019-02-20) lists supplier name, address and registration number, recipient name and address, and recipient registration number if registered. Paragraph (g) includes tax-fraction presentation. This is a dated consolidation subject to exceptions. Later amendments and applicability to each document type remain unconfirmed.
2. [ZIMRA Notice 80 of 2024](https://zimra.co.zw/public-notices?download=4107), points 3–4, describes fiscal tax invoice particulars and the fdms.zimra.co.zw portal. [Notice 30 of 2025](https://zimra.co.zw/public-notices?download=4340:public-notice-30-of-2025-buyer-details-on-fdms-fiscal-tax-invoice), point 2, lists buyer details including VAT registration where applicable and addresses buyers without TINs. Neither supports automatically requiring a buyer VAT number on every slip.
3. [ZIMRA Fiscal Device Gateway API v7.2](https://zimra.co.zw/downloads/category/9-domestic-taxes?download=3807:fiscalisation-api-documentation), getConfig, receipt schema and §11, distinguishes daily receiptCounter from receiptGlobalNo. QR order is configured qrUrl, device ID, DDMMYYYY, ten-digit global number and 16 verification characters. The example uses invoice.zimra.co.zw. Current production host list, deployed specification version and supplier-specific printed labels remain unconfirmed. Do not follow arbitrary QR links.

The 2026 case uses the repository's configured rate. No independent rate, rounding safe harbour, levy classification or legal eligibility determination is asserted.
