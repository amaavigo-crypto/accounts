// Plain words for system codes. Unknown codes fall back to "Sentence case".
const WORDS = {
  DRAFT: "Draft", PENDING_APPROVAL: "Waiting for approval", PENDING: "Waiting", APPROVED: "Approved", ISSUED: "Issued", REJECTED: "Sent back", CANCELLED: "Cancelled",
  OPEN: "Not paid", PARTIALLY_PAID: "Part paid", "PARTIALLY PAID": "Part paid", UNPAID: "Not paid", OVERDUE: "Late", PAID: "Paid",
  POSTED: "In the books", NOT_POSTED: "Not in the books", REVERSED: "Reversed", NOT_QUEUED: "Not sent to Tally", QUEUED: "Going to Tally", SENT: "Sent", VERIFIED: "Checked",
  UNCERTAIN: "Checking with Tally", FAILED: "Failed", REVIEW: "Needs a look", MATCHED: "Matched", SUGGESTED: "Match suggested", UNMATCHED: "No match yet",
  AMOUNT_MISMATCH: "Amount differs", PROBABLE: "Probably the same", MISSING_IN_BOOKS: "Not in your books", SUPERSEDED: "Replaced", NOT_PREPARED: "Not prepared", FILED: "Filed",
  NOT_STARTED: "Not started", CLOSED: "Done", ACTIVE: "Active", COMPLETED: "Completed", TERMINATED: "Ended early", PAUSED: "Paused", ENDED: "Ended", PLANNED: "Planned", BILLED: "Billed",
  CONVERTED: "Invoiced", RETIRED: "No longer used", UNMAPPED: "Not linked", NEEDS_EMAIL: "Email missing", SEND_FAILED: "Email failed", RESOLVED: "Fixed", DISMISSED: "Dismissed",
  INTRA: "Same state", INTER: "Other state", EXPORT_LUT: "Export, no GST (LUT)", EXPORT_IGST: "Export with IGST",
  TAX_INVOICE: "Invoice", CREDIT_NOTE: "Credit note", RECEIPT: "Money received", FOREX_RECEIPT: "Foreign payment", VENDOR_BILL: "Vendor bill", VENDOR_PAYMENT: "Vendor payment",
  ADVANCE_APPLICATION: "Advance used", MANUAL: "Manual", OPENING: "Opening balance", REVERSAL: "Reversal", JOURNAL: "Journal", CONTRACT: "Contract", ORDER: "Order", BUDGET: "Budget", PROFORMA: "Proforma",
  ADMIN: "Admin", SALES: "Sales", ACCOUNTS: "Accounts", FINANCE_REVIEWER: "Finance reviewer", APPROVER: "Approver", CA: "CA", AUDITOR: "Auditor (view only)",
  ASSET: "Asset", LIABILITY: "Liability", EQUITY: "Equity", INCOME: "Income", EXPENSE: "Expense", CREDIT_NOTES: "Credit notes",
  LOW: "Low", MEDIUM: "Medium", HIGH: "High", CRITICAL: "Urgent", BELOW_TARGET: "Below target", OVER: "Over budget", WARNING: "Close to limit", OK: "OK",
  BILL: "Bill", PAYMENT: "Payment", EXCESS_BILLING: "Billed too much", HALF_YEARLY: "Half-yearly", "MOCK IRN": "Test number only",
};
export const word = (code) => {
  if (code === null || code === undefined || code === "") return "-";
  const s = String(code);
  if (WORDS[s]) return WORDS[s];
  return /^[A-Z][A-Z0-9_ ]+$/.test(s) ? s[0] + s.slice(1).toLowerCase().replaceAll("_", " ") : s;
};

const ACTIONS = {
  TAX_INVOICE_DRAFTED: "Invoice created", TAX_INVOICE_EDITED: "Invoice edited", TAX_INVOICE_SUBMITTED: "Sent for approval", TAX_INVOICE_APPROVED: "Approved", TAX_INVOICE_REJECTED: "Sent back",
  TAX_INVOICE_ISSUED: "Issued and added to books", TAX_INVOICE_IRN_RECORDED: "E-invoice number added", EINVOICE_GENERATED: "E-invoice number received", EINVOICE_FAILED: "E-invoice request failed",
  EINVOICE_CANCELLED: "E-invoice cancelled", CREDIT_NOTE_DRAFTED: "Credit note prepared", CREDIT_NOTE_ISSUED: "Credit note issued", CREDIT_NOTE_REJECTED: "Credit note sent back",
  VENDOR_BILL_FROM_INVOICE: "Bill created from the uploaded file", BILL_POSTING_REQUESTED: "Sent for approval", BILL_POSTED: "Approved and added to books", PAYMENT_POSTING_REQUESTED: "Payment recorded, sent for approval",
  PAYMENT_POSTED: "Payment approved", POSTING_REJECTED: "Sent back", VENDOR_BILL_UNPOSTED: "Taken out of the books", VENDOR_PAYMENT_REMOVED: "Payment removed",
};
export const actionWord = (a) => ACTIONS[a] || word(a);

export const niceDate = (d) => (d ? new Date(`${String(d).slice(0, 10)}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }).replaceAll(" ", "\u00a0") : "-");
// The server stores UTC times without a zone.
export const niceTime = (d) => (d ? new Date(/Z|[+-]\d\d:\d\d$/.test(d) ? d : `${d}Z`).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }).replaceAll(" ", "\u00a0") : "-");
