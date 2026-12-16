# Amaavigo AI Bookkeeping & Accounts Automation

Multi-company bookkeeping for Amaavigo Digital Solutions LLP and Puratech Consultancy Solutions Pvt Ltd.
TallyPrime stays the official books; this system prepares, approves and verifies everything around it.

- `backend/` — FastAPI + SQLAlchemy + PostgreSQL
- `frontend/` — React (Vite)
- `connector/` — Windows-side Tally connector (outbound polling, no open ports)
- `docs/IMPLEMENTATION_STATUS.md` — what is built vs the process document (FIN-001…FIN-040)

## Core rules enforced in code

- Login required (JWT). Company access comes from the user's roles, not from the request.
- Maker-checker: the creator of an invoice, receipt, journal, credit note, bill posting or tax rule cannot approve it. Approval matrix by amount per company.
- Every journal balances, uses Decimal amounts, respects period locks and an idempotency key.
- Approved entries are immutable. Corrections are reversals or credit notes.
- Proforma never posts. Tax invoice → sales journal + AR open item + Tally outbox in one DB transaction.
- GST rates come only from CA-approved, effective-dated tax rules. No rule → calculation stops.
- Tally sync uses a transactional outbox. Timeouts become UNCERTAIN and are reconciled (lookup by reference) before any retry. Every voucher is read back and compared.
- Append-only audit log and a finance exception register.

## Run locally

```bash
# Postgres running locally, then:
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env            # set DATABASE_URL and JWT_SECRET
python -m app.init_db
python -m app.bootstrap --tenant "Amaavigo Group" --company "Amaavigo Digital Solutions LLP" --code AMA --email you@company.com
python -m app.bootstrap --tenant-id 1 --company "Puratech Consultancy Solutions Pvt Ltd" --code PUR --email you@company.com
uvicorn app.main:app --reload
python -m app.scheduler          # separate process: reminders, compliance, Tally sweep

cd ../frontend && npm install && npm run dev   # VITE_API_URL defaults to http://127.0.0.1:8000
```

Then in the app (or API): Settings → load defaults → fill company GST/PAN/state/Tally name →
CA approves GST rules → add service items → add users and roles.

## Vendor invoice reading (no AI)

Accounts Payable → Vendor invoice inbox. Upload many PDFs/photos at once; each is read in the background:
digital PDFs by PyMuPDF (exact text), scanned pages and photos by **Tesseract OCR**. Fields are found by fixed
rules (labels, GSTIN checksum, date/amount patterns, taxable + GST + round-off = total). The user reviews a
pre-filled bill form next to the page image, fixes anything highlighted, and saves → vendor bill.
"⌖ pick" lets the user draw a box on the page for a field; on save the system remembers where each vendor
prints its fields (zone template) so that vendor's next invoices read better. PAN, bank account, IFSC and
Aadhaar numbers are blacked out for users without a finance role.

Tesseract is needed only for scans/photos. Windows: install from https://github.com/UB-Mannheim/tesseract/wiki
(add to PATH or set `TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe` in `backend/.env`).
Linux: `apt install tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd` (the Dockerfile does this).
After pulling: `pip install -r requirements.txt` and `python -m app.init_db` (drops the old AI columns).

## Using Neon (managed Postgres)

1. Create a Neon project in a nearby region (Singapore/Mumbai). Turn on point-in-time recovery (paid plan) for real books.
2. Create two databases: `accounts` and `accounts_test` (or use a Neon branch for tests).
3. Copy the **direct** connection string (host without `-pooler`) and set it in `backend/.env`:
   `DATABASE_URL=postgresql+psycopg2://USER:PASSWORD@ep-xxxx.<region>.aws.neon.tech/accounts?sslmode=require`
4. Run `python -m app.init_db`, then the bootstrap commands as above.
5. Tests: `DATABASE_URL=<neon url ending in /accounts_test> pytest`. Tests refuse to run unless the DB name ends with `_test`.

Notes: the pooled (`-pooler`) endpoint runs PgBouncer in transaction mode; the journal and outbox code uses row locks and
multi-statement transactions, so stay on the direct host. The free tier suspends idle computes: the first request after
idle is slow (pool pre-ping reconnects automatically). The api and scheduler each hold up to `DB_POOL_SIZE + DB_MAX_OVERFLOW`
connections; keep the total under your plan's limit. Supabase works the same way (direct or session-pooler string, port 5432).

## Production (GoDaddy VPS)

```bash
export POSTGRES_PASSWORD=...      # strong
cp backend/.env.example backend/.env   # JWT_SECRET, CORS_ORIGINS, SMTP
docker compose up -d --build
docker compose exec api python -m app.bootstrap ...
```
Put Caddy/nginx with HTTPS in front of port 8000. Back up the `pgdata` volume (encrypted, off-server).

## Tests

```bash
cd backend && python -m pytest        # needs a Postgres test DB: DATABASE_URL=...accounts_test
```
Covers the document's UAT items: CGST/SGST and IGST invoices, export under LUT, one billing event → one invoice,
maker-checker, missing tax rule, e-invoice IRN gate, credit notes, TDS receipts, partial/over-allocation,
advances, balanced journals and reports, period lock, company isolation, AP posting with TDS, Tally
outbox verify / mismatch / uncertain / reject, connector against a fake Tally, bank reconciliation,
compliance evidence.

## Solo approval

A second person must approve every entry. A company with only one approver can switch on *Solo approval* (Settings → Company setup, ADMIN only).
It works only while nobody else could approve, is written to the audit log as SELF_APPROVED, and is listed per month for the CA in
Settings → Activity log → Self-approved. Tax rules always need a CA who did not create them.

After pulling this version run `python -m app.init_db` (adds `companies.solo_approval`).

## Roles

ADMIN, SALES, ACCOUNTS (preparer), FINANCE_REVIEWER, APPROVER, CA, AUDITOR (read-only).
