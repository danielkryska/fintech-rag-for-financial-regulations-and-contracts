# Manual upload checklist

Checks the processing pipeline by hand through the Files UI. These files are outside the golden
set: they verify behaviour, not retrieval scores. Every committed fixture is synthetic. No real
person, account, credential, or private document belongs here.

## Regenerate the committed set

From the repository root:

```bash
make fixtures
```

or from `backend/`:

```bash
poetry run python scripts/fixtures/generate_all.py
```

All four generators are deterministic, so a regeneration produces byte-identical files. The
scripts live in `backend/scripts/fixtures/` and write to `backend/tests/fixtures/manual/pdfs/`.

## Prerequisites

1. `make up` and `make tf-apply` have completed; the local API URL is exported as
   `VITE_API_BASE_URL`.
2. The UI runs at <http://localhost:5173>.
3. Sign in as `rita` (`/acme/geneva`, `user` and `records-admin`). Only a records-admin can upload
   and retry.
4. Open **Files** (`/files`) in a second tab to watch status changes. The page polls every 10
   seconds while any visible file is non-final.

## Upload path through the UI

1. Open **Upload** (`/upload`).
2. Choose the fixture file, keep the ACL group defaulted to `/acme/geneva`, pick a document class,
   and submit.
3. Return to **Files**. The card shows the status badge, the current step, the attempt count, and,
   for a quarantine, the reason. Refresh is not needed; the poll updates the card.
4. For a quarantined card, press **Retry** and record what happens.

The API also accepts the same upload with `POST /documents`, a presigned `PUT`, then
`POST /documents/{docId}/retry`, but the UI is the supported manual path.

## Committed synthetic fixtures

| # | Fixture | Upload as | Make script | Expected end state | Reason code | Retry expectation |
| --- | --- | --- | --- | --- | --- | --- |
| M3 | `m3-scanned-no-text.pdf` | `rita` | `make_scanned.py` (Pillow, image-only pages) | `QUARANTINED` | `OCR_REQUIRED_V1` | Retry re-runs `EXTRACT`; the file returns to `QUARANTINED` with the same reason and `attempts` increases. |
| M4 | `m4-encrypted-password.pdf` | `rita` | `make_encrypted.py` (pypdf, RC4-128, password `synthetic-user-password`) | `QUARANTINED` | `PDF_ENCRYPTED` | Retry re-runs `EXTRACT`; the file returns to `QUARANTINED` with the same reason and `attempts` increases. |
| M5 | `m5-docx-renamed.pdf` | `rita` | `make_fake_pdf.py` (minimal DOCX written under a `.pdf` name) | `QUARANTINED` | `UNSUPPORTED_FORMAT_V1` (`%PDF-` check at registration) | Retry is rejected with `409 CONFLICT`: a registration failure has no `rag-temp-meta` record, so the card stays `QUARANTINED`. The UI shows the error banner. |
| M6 | `m6-pii-synthetic.pdf` | `rita` | `make_pii_pdf.py` (hand-built text PDF) | `PROCESSED` in C2 | none | Not needed. C2 redaction is a pass-through, so the processed chunks still contain the invented names and identifiers. C3 replaces them with placeholders and this row's expected end state becomes "placeholders only". |

The invented values in M6 use the reserved `example.test` domain and non-routable phone ranges.
Names: Anna Beispiel, Jean Dupont, Mario Rossi, Jan Nowak. IBAN `CH00 0000 1111 2222 3333 4`,
AHV `756.0000.0000.00`.

## Public or golden uploads (not committed)

Per `ARCHITECTURE.md` section 8.3, M1 and M2 are supplied by the operator from the golden set or a
public source (a FinanceBench filing and a public regulation with numbered articles). They are not
copied into the repository: licensing, size, and provenance stay with the operator. Upload either
one as `rita` and expect `PROCESSED` / `INDEXED` with cited answers. No private document is ever
used for these checks.

## Result log

Fill in one row per run. Record the final status and reason shown in the UI.

| # | Date | Run by | Final status | Reason code | Retry result | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| M3 | | | | | | |
| M4 | | | | | | |
| M5 | | | | | | |
| M6 | | | | | | |
| M1 | | | | | | |
| M2 | | | | | | |
