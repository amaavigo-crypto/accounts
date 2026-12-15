"""Baseline calendar from the process document (section 24). Planning
examples only: every obligation is created INACTIVE and must be confirmed by
the CA/CS for each company (applicability, frequency, current due dates)."""

COMMON = [
    ("GSTR1_M", "GSTR-1 (monthly)", "GSTN", {"type": "MONTHLY", "day": 11, "offset_months": 1}, False, "https://www.gst.gov.in"),
    ("GSTR3B_M", "GSTR-3B (monthly)", "GSTN", {"type": "MONTHLY", "day": 20, "offset_months": 1}, True, "https://www.gst.gov.in"),
    ("GSTR1_Q", "GSTR-1 (quarterly, QRMP)", "GSTN", {"type": "FIXED", "dates": [[7, 13], [10, 13], [1, 13], [4, 13]]}, False, "https://www.gst.gov.in"),
    ("GSTR3B_Q", "GSTR-3B (quarterly, QRMP - Maharashtra)", "GSTN", {"type": "FIXED", "dates": [[7, 22], [10, 22], [1, 22], [4, 22]]}, True, "https://www.gst.gov.in"),
    ("GSTR9", "GST annual return", "GSTN", {"type": "FIXED", "dates": [[12, 31]]}, False, "https://www.gst.gov.in"),
    ("TDS_DEPOSIT", "TDS deposit (check March special rule)", "Income Tax", {"type": "MONTHLY", "day": 7, "offset_months": 1}, True, "https://www.incometax.gov.in"),
    ("TDS_RETURN_Q", "Quarterly TDS return", "Income Tax", {"type": "FIXED", "dates": [[7, 31], [10, 31], [1, 31], [5, 31]]}, False, "https://www.incometax.gov.in"),
    ("ADVANCE_TAX", "Advance income tax instalment", "Income Tax", {"type": "FIXED", "dates": [[6, 15], [9, 15], [12, 15], [3, 15]]}, True, "https://www.incometax.gov.in"),
    ("EPF", "EPF remittance", "EPFO", {"type": "MONTHLY", "day": 15, "offset_months": 1}, True, "https://www.epfindia.gov.in"),
    ("ESI", "ESI remittance", "ESIC", {"type": "MONTHLY", "day": 15, "offset_months": 1}, True, "https://www.esic.gov.in"),
    ("LUT", "GST LUT renewal for exports", "GSTN", {"type": "FIXED", "dates": [[3, 31]]}, False, "https://www.gst.gov.in"),
]

LLP = [
    ("LLP_FORM11", "LLP Form 11 annual return", "MCA", {"type": "FIXED", "dates": [[5, 30]]}, False, "https://www.mca.gov.in"),
    ("LLP_FORM8", "LLP Form 8 statement of account & solvency", "MCA", {"type": "FIXED", "dates": [[10, 30]]}, False, "https://www.mca.gov.in"),
]

PVT_LTD = [
    ("DPT3", "DPT-3 return of deposits", "MCA", {"type": "FIXED", "dates": [[6, 30]]}, False, "https://www.mca.gov.in"),
    ("DIR3_KYC", "DIR-3 KYC of directors", "MCA", {"type": "FIXED", "dates": [[9, 30]]}, False, "https://www.mca.gov.in"),
    ("MSME1", "MSME Form I (half-yearly)", "MCA", {"type": "FIXED", "dates": [[4, 30], [10, 31]]}, False, "https://www.mca.gov.in"),
]
