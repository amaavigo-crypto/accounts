"""Starter chart of accounts and DRAFT tax rules.

Tax rules are created as DRAFT on purpose: a CA must review and approve
them before any calculation can use them.
"""
from datetime import date

# code, name, type, tally group, system_role, is_bank
DEFAULT_ACCOUNTS = [
    ("1100", "Sundry Debtors Control", "ASSET", "Sundry Debtors", "RECEIVABLE", False),
    ("1200", "Bank Account", "ASSET", "Bank Accounts", None, True),
    ("1300", "TDS Receivable", "ASSET", "Duties & Taxes", "TDS_RECEIVABLE", False),
    ("1310", "Input CGST", "ASSET", "Duties & Taxes", "INPUT_CGST", False),
    ("1311", "Input SGST", "ASSET", "Duties & Taxes", "INPUT_SGST", False),
    ("1312", "Input IGST", "ASSET", "Duties & Taxes", "INPUT_IGST", False),
    ("1900", "Suspense Account", "ASSET", "Suspense A/c", "SUSPENSE", False),
    ("2100", "Sundry Creditors Control", "LIABILITY", "Sundry Creditors", "PAYABLE", False),
    ("2200", "Customer Advances", "LIABILITY", "Current Liabilities", "CUSTOMER_ADVANCE", False),
    ("2300", "Output CGST", "LIABILITY", "Duties & Taxes", "OUTPUT_CGST", False),
    ("2301", "Output SGST", "LIABILITY", "Duties & Taxes", "OUTPUT_SGST", False),
    ("2302", "Output IGST", "LIABILITY", "Duties & Taxes", "OUTPUT_IGST", False),
    ("2310", "TDS Payable", "LIABILITY", "Duties & Taxes", "TDS_PAYABLE", False),
    ("3000", "Opening Balance Equity", "EQUITY", "Capital Account", "OPENING_BALANCE_EQUITY", False),
    ("4000", "Service Revenue", "INCOME", "Sales Accounts", None, False),
    ("4900", "Exchange Gain", "INCOME", "Indirect Incomes", "FOREX_GAIN", False),
    ("5000", "Direct Project Expenses", "EXPENSE", "Direct Expenses", None, False),
    ("6000", "General & Administrative Expenses", "EXPENSE", "Indirect Expenses", None, False),
    ("6100", "Bank Charges", "EXPENSE", "Indirect Expenses", "BANK_CHARGES", False),
    ("6200", "Exchange Loss", "EXPENSE", "Indirect Expenses", "FOREX_LOSS", False),
    ("6900", "Round Off", "EXPENSE", "Indirect Expenses", "ROUND_OFF", False),
]

DEFAULT_TAX_RULES = [
    ("GST", "GST0", "GST nil / zero-rated", "0", None),
    ("GST", "GST5", "GST 5%", "5", None),
    ("GST", "GST12", "GST 12%", "12", None),
    ("GST", "GST18", "GST 18% (standard rate for most services)", "18", None),
    ("GST", "GST28", "GST 28%", "28", None),
]

DEFAULT_RULES_EFFECTIVE_FROM = date(2017, 7, 1)
