"""Vendor invoice reading without AI: text PDFs, multi-page, scans (Tesseract), batches,
masking, zone templates and bill creation."""
import io
from datetime import date, timedelta
from decimal import Decimal

import fitz
import pytest
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.database import SessionLocal
from app.modules.invoice_processing.fields import find_gstins, gstin_check_char, gstin_valid, money_tokens, parse_dates
from app.modules.invoice_processing.ocr import tesseract_available
from app.modules.vendor_management.models import Vendor

H = A4[1]
TODAY = date.today()
INV_DATE = TODAY - timedelta(days=10)


def gstin(prefix14):
    return prefix14 + gstin_check_char(prefix14)


V_MH = gstin("27AAACS1234B1Z")      # same state as company (27)
V_KA = gstin("29AAACK5678C1Z")      # Karnataka -> IGST
BUYER = "27ABCDE1234F1Z5"


@pytest.fixture(autouse=True)
def inline(monkeypatch):
    monkeypatch.setenv("INVOICE_PROCESS_INLINE", "1")


def pdf(pages):
    """pages: list of list of (x, y_from_top, text, size)."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    for items in pages:
        for x, y, text, size in items:
            c.setFont("Helvetica-Bold" if size > 14 else "Helvetica", size)
            c.drawString(x, H - y, text)
        c.showPage()
    c.save()
    return buf.getvalue()


def simple_invoice(inv_no="SCS/2026/0042", taxable="10,000.00", tax="900.00", total="11,800.00", d=INV_DATE):
    return pdf([[
        (40, 50, "SPARK CLOUD SERVICES PVT LTD", 20),
        (40, 75, f"GSTIN: {V_MH}   PAN: AAACS1234B", 10),
        (250, 110, "TAX INVOICE", 14),
        (40, 140, f"Invoice No: {inv_no}", 10),
        (330, 140, f"Invoice Date: {d.strftime('%d-%b-%Y')}", 10),
        (40, 160, f"Bill To: Amaavigo Digital Solutions LLP  GSTIN: {BUYER}", 10),
        (330, 180, f"Due Date: {(d + timedelta(days=30)).strftime('%d/%m/%Y')}", 10),
        (40, 220, "Description        SAC        Qty    Rate         Amount", 10),
        (40, 240, f"Cloud hosting      998315     1      {taxable}    {taxable}", 10),
        (300, 290, "Taxable Value", 10), (470, 290, taxable, 10),
        (300, 310, "CGST @ 9%", 10), (470, 310, tax, 10),
        (300, 330, "SGST @ 9%", 10), (470, 330, tax, 10),
        (300, 355, "Grand Total", 11), (470, 355, total, 11),
        (40, 390, "Amount in words: Rupees Eleven Thousand Eight Hundred Only", 9),
        (40, 420, "Bank: HDFC Bank A/c No 50100123456789 IFSC HDFC0001234", 9),
    ]])


def long_invoice():
    page1 = [(40, 50, "KAVERI DATA SYSTEMS", 20), (40, 75, f"GSTIN {V_KA}", 10),
             (40, 110, "Invoice # KDS-7781", 10), (330, 110, f"Dated {INV_DATE.strftime('%d.%m.%Y')}", 10),
             (40, 130, f"Buyer GSTIN {BUYER}", 10), (40, 150, "Payment terms: Net 45 days", 10)]
    rows = [(40, 200 + i * 18, f"Item {i + 1:02d}  Consulting hours     {400 + i}.00", 9) for i in range(30)]
    page2 = [(40, 40, "continued...", 9)] + [(40, 60 + i * 18, f"Item {i + 31:02d}  Support hours     {300 + i}.00", 9) for i in range(30)]
    page2 += [(300, 640, "Total c/f", 10), (470, 640, "8,000.00", 10)]
    page3 = [(300, 100, "Sub Total", 10), (470, 100, "12,345.60", 10),
             (300, 120, "IGST 18%", 10), (470, 120, "2,222.21", 10),
             (300, 140, "Round Off", 10), (470, 140, "0.19", 10),
             (300, 165, "Total Amount Payable", 11), (470, 165, "14,568.00", 11)]
    return pdf([page1 + rows, page2, page3])


def table_invoice():
    return pdf([[
        (40, 50, "SPARK CLOUD SERVICES PVT LTD", 20), (40, 75, f"GSTIN: {V_MH}", 10),
        (40, 110, "Bill No: B-901", 10), (330, 110, f"Date: {INV_DATE.strftime('%d/%m/%Y')}", 10),
        (40, 300, "HSN/SAC", 9), (120, 300, "Taxable Value", 9), (230, 300, "CGST", 9), (320, 300, "SGST", 9), (420, 300, "Grand Total", 9),
        (40, 320, "998315", 9), (120, 320, "5,000.00", 9), (230, 320, "450.00", 9), (320, 320, "450.00", 9), (420, 320, "5,900.00", 9),
    ]])


def odd_layout(ref, amount_taxable, tax, total):
    """Labels the rules do not know: needs the learned template."""
    return pdf([[
        (40, 50, "SPARK CLOUD SERVICES PVT LTD", 20), (40, 75, f"GSTIN: {V_MH}", 10),
        (40, 110, "Doc Ref:", 10), (110, 110, ref, 10),
        (330, 110, f"Raised on {INV_DATE.strftime('%d-%m-%Y')}", 10),
        (300, 300, "Value", 10), (470, 300, amount_taxable, 10),
        (300, 320, "Central", 10), (470, 320, tax, 10),
        (300, 340, "State", 10), (470, 340, tax, 10),
        (300, 365, "Payable", 10), (470, 365, total, 10),
    ]])


def add_vendor(env, name, g, company_id=None):
    db = SessionLocal()
    v = Vendor(tenant_id=env.tenant_id, company_id=company_id or env.company_id, name=name, gstin=g)
    db.add(v)
    db.commit()
    vid = v.id
    db.close()
    return vid


def upload(env, files, who="acct@x.com", status=200):
    r = env.c.post("/api/invoice-processing/upload", params={"tenant_id": env.tenant_id, "company_id": env.company_id},
                   headers={"Authorization": f"Bearer {env.tokens[who]}"},
                   files=[("files", (n, b, m)) for n, b, m in files])
    assert r.status_code == status, r.text
    return r.json()


def fields_of(env, doc_id, who="acct@x.com"):
    return env.ok("GET", who, f"/api/invoice-processing/{doc_id}")


def val(d, k):
    return d["fields"][k]["value"]


# ---------------------------------------------------------------- unit

def test_gstin_checksum_and_ocr_repair():
    assert gstin_valid(V_MH) and not gstin_valid(V_MH[:-1] + ("A" if V_MH[-1] != "A" else "B"))
    ocr_garbled = "GSTIN : 2 7AAACS1234B1Z" + V_MH[-1]           # split by OCR
    assert find_gstins(ocr_garbled)[0] == (V_MH, True)
    assert find_gstins(V_MH.replace("0", "O").replace("1234", "I234"))[0][0] == V_MH


def test_dates_and_money_parsing():
    assert [d for _, d in parse_dates("Dated 05-Dec-2026 due 04/01/2027")] == [date(2026, 12, 5), date(2027, 1, 4)]
    toks = [v for _, v, _ in money_tokens("CGST @ 9% 1,23,456.70 on INV-001 (-)0.40")]
    assert Decimal("123456.70") in toks and Decimal("-0.40") in toks and Decimal("9") not in toks and Decimal("1") not in toks


# ---------------------------------------------------------------- end to end

def test_text_pdf_prefills_bill_form(env):
    vid = add_vendor(env, "Spark Cloud Services", V_MH)
    res = upload(env, [("spark.pdf", simple_invoice(), "application/pdf")])
    doc = fields_of(env, res["accepted"][0]["id"])
    assert doc["automation_status"] == "READY" and doc["extraction_method"] == "TEXT"
    assert val(doc, "vendor_id") == vid and val(doc, "vendor_gstin") == V_MH
    assert val(doc, "invoice_number") == "SCS/2026/0042"
    assert val(doc, "invoice_date") == INV_DATE.isoformat()
    assert val(doc, "due_date") == (INV_DATE + timedelta(days=30)).isoformat()
    assert (val(doc, "taxable_amount"), val(doc, "cgst_amount"), val(doc, "sgst_amount"), val(doc, "grand_total")) == \
        ("10000.00", "900.00", "900.00", "11800.00")
    assert doc["fields"]["grand_total"]["confidence"] == "high"
    assert doc["validation"]["issues"] == []
    assert any("addressed to this company" in c for c in doc["validation"]["checks_passed"])


def test_long_multipage_invoice_igst_round_off_and_terms(env):
    add_vendor(env, "Kaveri Data Systems", V_KA)
    res = upload(env, [("kaveri.pdf", long_invoice(), "application/pdf")])
    doc = fields_of(env, res["accepted"][0]["id"])
    assert doc["page_count"] == 3
    assert val(doc, "invoice_number") == "KDS-7781"
    assert val(doc, "taxable_amount") == "12345.60" and val(doc, "igst_amount") == "2222.21"
    assert val(doc, "round_off") == "0.19" and val(doc, "grand_total") == "14568.00"
    assert val(doc, "due_date") == (INV_DATE + timedelta(days=45)).isoformat()


def test_table_columns_are_read(env):
    add_vendor(env, "Spark Cloud Services", V_MH)
    doc = fields_of(env, upload(env, [("t.pdf", table_invoice(), "application/pdf")])["accepted"][0]["id"])
    assert val(doc, "invoice_number") == "B-901"
    assert (val(doc, "taxable_amount"), val(doc, "cgst_amount"), val(doc, "grand_total")) == ("5000.00", "450.00", "5900.00")


@pytest.mark.skipif(not tesseract_available(), reason="Tesseract not installed")
def test_scanned_image_uses_ocr(env):
    add_vendor(env, "Spark Cloud Services", V_MH)
    with fitz.open(stream=simple_invoice(), filetype="pdf") as p:
        png = p[0].get_pixmap(dpi=200).tobytes("png")
    doc = fields_of(env, upload(env, [("scan.png", png, "image/png")])["accepted"][0]["id"])
    assert doc["extraction_method"] == "OCR"
    assert val(doc, "vendor_gstin") == V_MH
    assert val(doc, "grand_total") == "11800.00"
    assert val(doc, "invoice_number") == "SCS/2026/0042"


def test_batch_upload_rejects_bad_and_duplicate_files(env):
    good = simple_invoice()
    res = upload(env, [("a.pdf", good, "application/pdf"), ("b.pdf", good, "application/pdf"),
                       ("c.pdf", b"not a pdf", "application/pdf"), ("d.docx", b"PK..", "application/octet-stream"),
                       ("e.pdf", long_invoice(), "application/pdf")])
    assert len(res["accepted"]) == 2
    reasons = {r["filename"]: r["reason"] for r in res["rejected"]}
    assert "twice" in reasons["b.pdf"] and "match" in reasons["c.pdf"] and "Only PDF" in reasons["d.docx"]
    again = upload(env, [("a-again.pdf", good, "application/pdf")])
    assert again["accepted"] == [] and "Already uploaded" in again["rejected"][0]["reason"]
    upload(env, [("x.pdf", good, "application/pdf")], who="audit@x.com", status=403)


def test_masking_for_non_finance_roles(env):
    db = SessionLocal()
    from app.core.models import User, UserCompanyRole
    u = db.query(User).filter(User.email == "audit@x.com").one()
    db.add(UserCompanyRole(user_id=u.id, company_id=env.company_id, role="SALES"))
    db.commit(); db.close()
    doc_id = upload(env, [("spark.pdf", simple_invoice(), "application/pdf")])["accepted"][0]["id"]
    text = env.ok("GET", "audit@x.com", f"/api/invoice-processing/{doc_id}/text")["text"]
    assert "50100123456789" not in text and "XXXXXXXXXX6789" in text
    assert "HDFC0001234" not in text and "AAACS1234B" not in text.replace(V_MH, "")
    assert V_MH in text                                             # GSTIN stays visible
    assert fields_of(env, doc_id, "audit@x.com")["masked"] is True
    assert fields_of(env, doc_id, "acct@x.com")["masked"] is False
    assert env.get("audit@x.com", f"/api/invoice-processing/{doc_id}/file").status_code == 403
    img = env.get("audit@x.com", f"/api/invoice-processing/{doc_id}/pages/1/image")
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"


def test_save_creates_bill_once_and_blocks_duplicates(env):
    vid = add_vendor(env, "Spark Cloud Services", V_MH)
    doc_id = upload(env, [("spark.pdf", simple_invoice(), "application/pdf")])["accepted"][0]["id"]
    body = {"vendor_id": vid, "bill_number": "SCS/2026/0042", "bill_date": INV_DATE.isoformat(),
            "due_date": (INV_DATE + timedelta(days=30)).isoformat(), "subtotal": "10000.00",
            "cgst_amount": "900.00", "sgst_amount": "900.00"}
    bill = env.ok("POST", "acct@x.com", f"/api/invoice-processing/{doc_id}/create-bill", status=201, json=body)
    assert bill["total_amount"] == "11800.00" and bill["corrected_fields"] == []
    assert env.post("acct@x.com", f"/api/invoice-processing/{doc_id}/create-bill", json=body).status_code == 409
    bills = env.ok("GET", "acct@x.com", "/api/payables/bills")
    assert any(b["bill_number"] == "SCS/2026/0042" for b in bills)
    # same vendor invoice uploaded again (different file bytes) -> flagged as duplicate bill
    doc2 = fields_of(env, upload(env, [("spark2.pdf", simple_invoice() + b"\n%x", "application/pdf")])["accepted"][0]["id"])
    assert any(i["code"] == "DUPLICATE_BILL" for i in doc2["validation"]["issues"])
    bad = dict(body, bill_number="X-2", cgst_amount="900.00", sgst_amount="0")
    assert env.post("acct@x.com", f"/api/invoice-processing/{doc2['id']}/create-bill", json=bad).status_code == 422


def test_learned_template_reads_next_invoice_from_same_vendor(env):
    vid = add_vendor(env, "Spark Cloud Services", V_MH)
    first = fields_of(env, upload(env, [("o1.pdf", odd_layout("SC-1001", "2,000.00", "180.00", "2,360.00"), "application/pdf")])["accepted"][0]["id"])
    assert val(first, "invoice_number") is None                    # unknown label
    assert val(first, "taxable_amount") is None
    # user draws a box around the reference, types the rest, saves
    zone = env.ok("POST", "acct@x.com", f"/api/invoice-processing/{first['id']}/zone-read",
                  json={"field": "invoice_number", "page": 1, "box": [0.17, 0.115, 0.32, 0.14]})
    assert zone["value"] == "SC-1001"
    env.ok("POST", "acct@x.com", f"/api/invoice-processing/{first['id']}/create-bill", status=201, json={
        "vendor_id": vid, "bill_number": "SC-1001", "bill_date": INV_DATE.isoformat(),
        "due_date": (INV_DATE + timedelta(days=15)).isoformat(), "subtotal": "2000.00",
        "cgst_amount": "180.00", "sgst_amount": "180.00", "zones": {"invoice_number": zone["zone"]}})
    second = fields_of(env, upload(env, [("o2.pdf", odd_layout("SC-1002", "3,500.00", "315.00", "4,130.00"), "application/pdf")])["accepted"][0]["id"])
    assert second["template"] is not None
    assert val(second, "invoice_number") == "SC-1002"
    assert (val(second, "taxable_amount"), val(second, "cgst_amount"), val(second, "grand_total")) == ("3500.00", "315.00", "4130.00")


def test_discard_and_reprocess(env):
    doc_id = upload(env, [("spark.pdf", simple_invoice(), "application/pdf")])["accepted"][0]["id"]
    assert env.ok("POST", "acct@x.com", f"/api/invoice-processing/{doc_id}/reprocess")["automation_status"] == "READY"
    env.ok("POST", "acct@x.com", f"/api/invoice-processing/{doc_id}/discard", json={"reason": "Sent to wrong company"})
    assert env.post("acct@x.com", f"/api/invoice-processing/{doc_id}/reprocess").status_code == 409
    # a discarded file can be uploaded again
    assert len(upload(env, [("spark.pdf", simple_invoice(), "application/pdf")])["accepted"]) == 1


def test_invoice_for_other_company_is_flagged(env):
    db = SessionLocal()
    from app.shared.models import Company
    c = db.get(Company, env.puratech_id); c.gstin = gstin("27AAGCP9999K1Z"); db.commit(); db.close()
    r = env.c.post("/api/invoice-processing/upload", params={"tenant_id": env.tenant_id, "company_id": env.puratech_id},
                   headers={"Authorization": f"Bearer {env.tokens['pur@x.com']}"},
                   files=[("files", ("s.pdf", simple_invoice(), "application/pdf"))])
    doc_id = r.json()["accepted"][0]["id"]
    d = env.ok("GET", "pur@x.com", f"/api/invoice-processing/{doc_id}", company_id=env.puratech_id)
    assert any(i["code"] == "BUYER_GSTIN_MISMATCH" for i in d["validation"]["issues"])


def test_rounded_invoice_posts_balanced_with_round_off(env):
    vid = add_vendor(env, "Kaveri Data Systems", V_KA)
    doc = fields_of(env, upload(env, [("kaveri.pdf", long_invoice(), "application/pdf")])["accepted"][0]["id"])
    bill = env.ok("POST", "acct@x.com", f"/api/invoice-processing/{doc['id']}/create-bill", status=201, json={
        "vendor_id": vid, "bill_number": val(doc, "invoice_number"), "bill_date": val(doc, "invoice_date"),
        "due_date": val(doc, "due_date"), "subtotal": val(doc, "taxable_amount"), "igst_amount": val(doc, "igst_amount"),
        "round_off": val(doc, "round_off")})
    assert bill["total_amount"] == "14568.00"
    req = env.ok("POST", "acct@x.com", f"/api/payables-posting/bills/{bill['bill_id']}", status=201,
                 json={"expense_account_id": env.expense_id, "igst": "2222.21"})
    done = env.ok("POST", "appr@x.com", f"/api/payables-posting/{req['id']}/approve")
    j = env.ok("GET", "acct@x.com", f"/api/ledger/journals/{done['journal_id']}")
    by = {l["account_code"]: (round(Decimal(str(l["debit"])), 2), round(Decimal(str(l["credit"])), 2)) for l in j["lines"]}
    assert by["2100"] == (0, Decimal("14568.00")) and by["6900"] == (Decimal("0.19"), 0)
