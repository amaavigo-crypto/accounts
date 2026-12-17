# Implementation status vs process document (v1.0 FIN-001…040, V3 blueprint)

## Where each module is in the new menu

| Menu | Pages | Old screens they replace |
|---|---|---|
| Home (`/`, `/problems`) | To-do list for the logged-in person, money summary, exceptions | Finance Dashboard, Exceptions |
| Sales | Invoices + credit notes + e-invoice, Owed to you + reminders, Money received + advances, Clients + onboarding, Proforma, Contracts and repeat billing, Foreign payments | Tax Invoices, Accounts Receivable, Receipts, Client Management, Client Onboarding, Proforma, Contracts & Billing, Forex |
| Purchases | Bills (details, booking, payment on one page), Upload, Vendors | Accounts Payable, Bills → Books, Vendor Management |
| Bank | Statement import and matching | Bank Reconciliation |
| Tax | Due dates, GST credit check, TDS | Compliance, GSTR-2B, TDS Returns |
| Reports | Reports, Budgets, Journals | Reports, Budgets, Journals |
| Settings | Company setup, Tally, Activity log, Old screens | Setup, Tally Sync, Audit |

New pages: `frontend/src/app`. Menu and role visibility: `frontend/src/app/menu.js`. Plain words for system codes: `frontend/src/app/words.js`.
Old screens still work at their old addresses, linked from Settings → Old screens.

Legend: ✅ built and tested · 🟡 partial · ⬜ not started

| ID | Module | Status | Where / notes |
|---|---|---|---|
| — | Auth, roles, audit, exception register | ✅ | `app/core`; login screen + company switcher in the UI |
| — | Frontend for new modules | ✅ | `frontend/src/finance`: dashboard, tax invoices, receipts, bills→books, journals, reports, bank rec, compliance, Tally sync, exceptions/audit, setup |
| FIN-001 / ACC-001 | Company & finance configuration | ✅ | `foundation`: legal/tax fields, GSTIN/PAN/TAN validation, periods, numbering, readiness check |
| FIN-002 / ACC-002 | Chart of accounts & Tally ledger mapping | ✅ | `foundation/accounts`; system-role mapping; Tally ledger names. Pull from Tally ⬜ |
| ACC-003 | Service / SAC master | ✅ | `foundation/services` |
| ACC-004 | Approval matrix, number series, period locks | ✅ | |
| ACC-005 | Opening balances | ✅ | `POST /api/ledger/opening-balances`. Bulk import of open invoices 🟡 (use AR invoice import) |
| FIN-003 | Client master & KYC | 🟡 | pre-existing module; now authenticated. GST portal verification ⬜ |
| FIN-004 | Vendor master & KYC | 🟡 | PAN/state/Tally ledger added. MSME, bank verification workflow ⬜ |
| FIN-005 | Proposal / contract / order | ⬜ | |
| FIN-006 | Proforma | ✅ | pre-existing; never posts; marked CONVERTED when invoiced |
| FIN-007 / AR-007 | GST tax invoice | ✅ | `tax_invoices`: intra/inter/export LUT/IGST, rule engine, numbering, PDF, immutable |
| AR-008 | E-invoice | 🟡 | applicability + IRN gate + manual IRN capture. Direct IRP/GSP API ⬜ (needs GSP credentials) |
| FIN-008 / AR-009 | Recurring & milestone billing | 🟡 | idempotent `billing_event_key`. Schedule engine ⬜ |
| FIN-009 / AR-011 | Collections & reminders | ✅ | pre-existing reminder drafts; ageing report |
| FIN-010 / AR-012/013/006 | Receipts, TDS receivable, advances | ✅ | `receipts` |
| FIN-011 / AR-014 | Credit notes | ✅ | proportional tax, limits, GST time-limit flag. Debit notes / refunds ⬜ |
| AR-016 | Disputes | ⬜ | |
| FIN-012 | Purchase authorization | ⬜ | |
| FIN-013 | Vendor bill processing | ✅ | No AI. Multi-file upload (PDF/PNG/JPG/TIFF, 50 pages), PyMuPDF text + Tesseract OCR, rule-based fields with GSTIN checksum and arithmetic reconciliation, per-vendor zone templates (drawn + learned), masking of PAN/bank/IFSC/Aadhaar for non-finance roles, review form → vendor bill; posting via Bills → Books |
| FIN-014 | Accounts payable | ✅ | `payables_posting`: bill + payment journals with input GST and TDS payable |
| FIN-015 | Employee reimbursements | ⬜ | |
| FIN-016 | Bank reconciliation | ✅ | CSV import, dedupe, deterministic suggestions, reviewer confirm. Bank API ⬜ |
| FIN-017 | Tally integration engine | 🟡 | outbox, XML, connector, read-back, reconcile-before-retry; tested against fake Tally only. **Live Tally POC pending** |
| FIN-018 | GST management | 🟡 | output register (GSTR-1 basis), ITC flags. GSTR-2B JSON import + matching to vendor bills (matched / amount mismatch / probable / missing, ITC at risk) ✅; never claims ITC, the CA decides |
| FIN-019 | TDS/TCS | 🟡 | **Challans now post to the books** (Dr TDS payable, Dr interest/penalty, Cr bank; pending approval; `POST /api/tds/challans` with `bank_account_id`, or `/challans/{id}/post` for older ones). TDS receivable register, TDS payable on bills, quarterly deduction vs challan summary, 26Q data CSV, FILED status gated on full deposit ✅. The FVU file / TRACES filing and Form 16A ⬜ (done on the government utility) |
| FIN-020 | Compliance calendar | ✅ | baseline (inactive until CA confirms), tasks, 30/15/7/3/1 reminders, evidence to close |
| FIN-021/022 | Export compliance & remittance | 🟡 | foreign remittance receipts (maker-checker, FIRC tracking, bank charges), LUT validity check ✅. Purpose-code rules / FEMA realisation deadlines ⬜ |
| FIN-023 | Forex gain/loss | 🟡 | realised gain/loss posted on settlement (final settlement leaves no residue); year-end revaluation is a REPORT only, nothing posted |
| FIN-024…028 | Payroll, assets, accruals, budgets, profitability | 🟡 | Budgets (approved, vs actual, overspend alerts) ✅; contracts/orders and recurring billing (draft invoices only) ✅. Payroll, fixed assets, accruals, profitability ⬜ |
| FIN-E | Direct e-invoice (IRP) | 🟡 | payload v1.1, IRN generate/cancel, timeout reconciliation via lookup. **MOCK mode tested; LIVE adapter NOT tested against a real GSP** (needs GSP credentials). Manual IRN entry still works |
| FIN-029 | Closing & MIS | 🟡 | TB, P&L, BS, ledger, day book, dashboard, period lock. Close checklist ⬜ |
| FIN-030 | AI finance agent | ⬜ | |
| FIN-031…040 | Intercompany, loans, cards, subscriptions, media budgets, commissions, doc governance, MSME, fraud, helpdesk | ⬜ | |

## Not yet decided / needs people
- Live TallyPrime POC: version, licence, ledger names, voucher types, bill-wise behaviour.
- CA sign-off: GST rules, compliance applicability, TDS sections, credit-note time limits.
- Approval thresholds per company.
- IRP/GSP provider for e-invoice API: choose one, set the IRP_* variables, and test LIVE with a sandbox account before use. Endpoint paths and field names in `provider.py` follow the NIC schema but are unverified against a real GSP.
- Legacy approvals (proforma, reminders, client credit/finance, Tally mapping, AI bill review/approval) now take the actor from the login and enforce maker-checker where it applies.


## Module links added after the cross-module review (sahil-3)

| Gap | Fix | Where |
|---|---|---|
| TDS challans never cleared TDS payable | Challan posts a journal (Dr TDS payable + interest/penalty expense, Cr bank). Reversing it unposts the challan | `tds/routes.py`, `STATUTORY_PENALTY` role |
| No ITC check, no GST payment | `GET /api/gstr2b/itc-reconciliation` (books vs GSTR-2B vs matched, per head); `GET /gst-settlement/suggestion`; `POST /gst-settlement` books Dr output GST, Cr input GST, Cr bank. Each head capped at what the ledger holds | `gstr2b/routes.py` |
| Compliance tasks blind to filings | `GET /api/compliance/tasks` has `linked` (TDS return/token, TDS challans, GSTR-2B upload, GST payment, PF/ESI payments). `POST /tasks/{id}/use-linked` copies the reference into the task. It never changes status | `compliance/routes.py` |
| Bank lines with no book entry stayed unmatched | `POST /api/banking/lines/{id}/post` (bank charges, suspense, or any account). Another person approves; the line then shows as a suggested match to confirm | `banking/routes.py` |
| Legacy AP payment could sit outside the books | Legacy `POST /api/payables/bills/{id}/payments` takes optional `bank_account_id` and sends the posting for approval; without it, an exception is raised. `GET /api/payables-posting/unposted-payments`. The exception closes when the payment is posted | `accounts_payable/routes.py`, `payables_posting/routes.py` |
| No payroll in the books | New `payroll` module: `POST /api/payroll/journal` (month totals from the HR system, idempotent on `source_reference`), `/salary-payment`, `/statutory-payment` (PF/ESI/PT/TDS/LWF), `GET /summary`. New account roles and default accounts (2320-2326, 6300, 6310-6312, 6400). Payments are capped at what is payable | `payroll/routes.py` |

Not done: merging legacy AR invoices with tax invoices (a data decision), and screens for the new endpoints.
Existing companies: run `python -m app.init_db` (adds `tds_challans.journal_id`), then Settings, load defaults (adds the new accounts). Readiness does not require the new account roles.
