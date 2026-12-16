# Implementation status vs process document (v1.0 FIN-001…040, V3 blueprint)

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
| FIN-018 | GST management | 🟡 | output register (GSTR-1 basis), ITC flags. GSTR-2B import/recon ⬜ |
| FIN-019 | TDS/TCS | 🟡 | TDS receivable register, TDS payable on bills. Returns/certificates ⬜ |
| FIN-020 | Compliance calendar | ✅ | baseline (inactive until CA confirms), tasks, 30/15/7/3/1 reminders, evidence to close |
| FIN-021/022 | Export compliance & remittance | ⬜ | foreign AR blocked from INR receipts until built |
| FIN-023 | Forex gain/loss | ⬜ | |
| FIN-024…028 | Payroll, assets, accruals, budgets, profitability | ⬜ | |
| FIN-029 | Closing & MIS | 🟡 | TB, P&L, BS, ledger, day book, dashboard, period lock. Close checklist ⬜ |
| FIN-030 | AI finance agent | ⬜ | |
| FIN-031…040 | Intercompany, loans, cards, subscriptions, media budgets, commissions, doc governance, MSME, fraud, helpdesk | ⬜ | |

## Not yet decided / needs people
- Live TallyPrime POC: version, licence, ledger names, voucher types, bill-wise behaviour.
- CA sign-off: GST rules, compliance applicability, TDS sections, credit-note time limits.
- Approval thresholds per company.
- IRP/GSP provider for e-invoice API.
- Legacy approvals (proforma, reminders, client credit/finance, Tally mapping, AI bill review/approval) now take the actor from the login and enforce maker-checker where it applies.
