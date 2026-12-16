"""Rule-based field extraction for Indian GST vendor invoices. No AI.

Strategy
- Exact patterns: GSTIN (with checksum + OCR-confusion repair), dates, amounts.
- Labels: "Invoice No", "Taxable Value", "CGST", "Grand Total" ... value on the same line
  after the label, else the value printed under the label (table columns).
- Header fields are read from the first page, totals from the last occurrence (last page).
- Arithmetic: taxable + taxes + round-off must equal the grand total. Candidates for each
  amount are combined until the sum works; consistent amounts get "high" confidence.
"""
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from itertools import product

from app.modules.invoice_processing.ocr import visual_lines

ZERO = Decimal("0")
TOL = Decimal("1.00")          # rounding tolerance on totals

# ---------------------------------------------------------------- GSTIN

GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
GSTIN_SHAPE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
GSTIN_LOOSE = re.compile(r"[0-9OIlSB]{2}[A-Z0-9]{5}[0-9OIlSB]{4}[A-Z0-9][A-Z0-9][Z2][A-Z0-9]")
TO_DIGIT = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "S": "5", "B": "8", "Z": "2", "G": "6"})
TO_ALPHA = str.maketrans({"0": "O", "1": "I", "5": "S", "8": "B", "2": "Z", "6": "G"})


def gstin_check_char(first14: str) -> str:
    total, factor = 0, 2
    for ch in reversed(first14):
        addend = factor * GSTIN_CHARS.index(ch)
        factor = 1 if factor == 2 else 2
        total += addend // 36 + addend % 36
    return GSTIN_CHARS[(36 - total % 36) % 36]


def gstin_valid(g: str | None) -> bool:
    return bool(g) and bool(GSTIN_SHAPE.match(g)) and gstin_check_char(g[:14]) == g[14]


def repair_gstin(raw: str) -> str | None:
    """Fix common OCR swaps by position (digits vs letters)."""
    s = re.sub(r"[^A-Za-z0-9]", "", raw).upper()
    if len(s) != 15:
        return None
    s = (s[:2].translate(TO_DIGIT) + s[2:7].translate(TO_ALPHA) + s[7:11].translate(TO_DIGIT)
         + s[11].translate(TO_ALPHA) + s[12] + "Z" + s[14])
    if not GSTIN_SHAPE.match(s):
        return None
    if not gstin_valid(s):              # positions 13 and 15 can be letter or digit: try look-alikes
        for a in {s[12], s[12].translate(TO_DIGIT), s[12].translate(TO_ALPHA)}:
            for b in {s[14], s[14].translate(TO_DIGIT), s[14].translate(TO_ALPHA)}:
                cand = s[:12] + a + "Z" + b
                if GSTIN_SHAPE.match(cand) and gstin_valid(cand):
                    return cand
    return s


def find_gstins(text: str) -> list[tuple[str, bool]]:
    """[(gstin, checksum_ok)] in order of appearance, unique."""
    seen, out = set(), []
    compact = re.sub(r"(?<=[A-Z0-9]) (?=[A-Z0-9])", "", text.upper())     # OCR sometimes splits the number
    for source in (text.upper(), compact):
        for m in GSTIN_LOOSE.finditer(source):
            g = repair_gstin(m.group(0))
            if g and g not in seen:
                seen.add(g)
                out.append((g, gstin_valid(g)))
    out.sort(key=lambda x: not x[1])          # checksum-valid first, order kept otherwise
    return out


# ---------------------------------------------------------------- dates

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
DATE_PATTERNS = [
    (re.compile(r"\b(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})\b"), "ymd"),
    (re.compile(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})\b"), "dmy"),
    (re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?[\s\-./,]*([A-Za-z]{3,9})[\s\-./,']*(\d{2,4})\b"), "dMy"),
    (re.compile(r"\b([A-Za-z]{3,9})[\s\-.]+(\d{1,2})(?:st|nd|rd|th)?,?[\s\-.]+(\d{4})\b"), "Mdy"),
]


def _mk_date(y, m, d):
    y = int(y)
    if y < 100:
        y += 2000
    try:
        dt = date(y, int(m), int(d))
    except ValueError:
        return None
    return dt if 2000 <= dt.year <= 2100 else None


def parse_dates(text: str) -> list[tuple[int, date]]:
    """[(char_offset, date)] sorted by position. Indian day-first convention."""
    found = []
    for rx, kind in DATE_PATTERNS:
        for m in rx.finditer(text):
            a, b, c = m.groups()
            if kind == "ymd":
                dt = _mk_date(a, b, c)
            elif kind == "dmy":
                dt = _mk_date(c, b, a)
            elif kind == "dMy":
                mon = MONTHS.get(b[:3].lower())
                dt = _mk_date(c, mon, a) if mon else None
            else:
                mon = MONTHS.get(a[:3].lower())
                dt = _mk_date(c, mon, b) if mon else None
            if dt:
                found.append((m.start(), dt))
    found.sort(key=lambda x: x[0])
    return found


def parse_date(text: str) -> date | None:
    d = parse_dates(text or "")
    return d[0][1] if d else None


# ---------------------------------------------------------------- money

MONEY_RX = re.compile(
    r"(?<![\w.,/-])(\(?-?\s*(?:₹|Rs\.?|INR)?\s*-?\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?\)?|\(?-?\s*(?:₹|Rs\.?|INR)?\s*-?\d+\.\d{1,2}\)?|\(?-?\s*(?:₹|Rs\.?|INR)?\s*\d+\)?)(?![\w%/]|\.\d|\s*%|-\d)",
    re.I,
)


def parse_money(value) -> Decimal | None:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    neg = s.startswith("(") and s.endswith(")") or "-" in s.split(".")[0][:3] or s.startswith("(-)")
    s = re.sub(r"[^0-9.]", "", s.replace(",", ""))
    if not s or s.count(".") > 1:
        return None
    try:
        v = Decimal(s).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None
    return -v if neg else v


def money_tokens(text: str) -> list[tuple[int, Decimal, bool]]:
    """[(offset, amount, formatted)] formatted = has decimals or thousands commas (stronger signal)."""
    out = []
    text = text.replace("(-)", "  -")          # "(-)0.40" style negatives, same length keeps offsets
    for m in MONEY_RX.finditer(text):
        raw = m.group(1)
        v = parse_money(raw)
        if v is None:
            continue
        formatted = "." in raw or "," in raw or bool(re.search(r"₹|rs|inr", raw, re.I))
        out.append((m.start(), v, formatted))
    return out


# ---------------------------------------------------------------- lines with word positions

@dataclass
class Line:
    page: int          # 1-based
    idx: int           # index within page
    words: list
    text: str
    spans: list        # char (start, end) per word

    @staticmethod
    def build(page, idx, words):
        parts, spans, pos = [], [], 0
        for w in words:
            parts.append(w["t"])
            spans.append((pos, pos + len(w["t"])))
            pos += len(w["t"]) + 1
        return Line(page, idx, words, " ".join(parts), spans)

    def box_for(self, start, end):
        ws = [w for w, (a, b) in zip(self.words, self.spans) if a < end and b > start]
        if not ws:
            return None
        return [min(w["b"][0] for w in ws), min(w["b"][1] for w in ws), max(w["b"][2] for w in ws), max(w["b"][3] for w in ws)]


def build_lines(pages: list[dict]) -> list[list[Line]]:
    return [[Line.build(p["n"], i, ws) for i, ws in enumerate(visual_lines(p.get("words") or []))] for p in pages]


# ---------------------------------------------------------------- field definitions

INV_NO_LABEL = re.compile(
    r"(?:tax\s+)?invoice\s*(?:no|number|num|#|id)\b\.?|\binv\.?\s*(?:no|#)\b\.?|\bbill\s*(?:no|number|#)\b\.?|\bdocument\s*no\b\.?|\binvoice\s*#",
    re.I)
INV_NO_VALUE = re.compile(r"[A-Z0-9][A-Z0-9/\-_.]*[A-Z0-9]|[A-Z0-9]", re.I)
INV_DATE_LABEL = re.compile(r"invoice\s*date|inv\.?\s*date|date\s*of\s*(?:invoice|issue)|bill\s*date|\bdated\b|\bdate\b", re.I)
DATE_LABEL_EXCLUDE = re.compile(r"due|order|\bpo\b|p\.o|delivery|challan|e-?way|ack|supply|despatch|dispatch|lr\b|irn", re.I)
DUE_DATE_LABEL = re.compile(r"due\s*date|payment\s*due|pay\s*by|due\s*on", re.I)
TERMS_DAYS = re.compile(r"(?:net|within|terms?\s*[:\-]?)\s*(\d{1,3})\s*days|(\d{1,3})\s*days?\s*(?:credit|net|from)", re.I)

AMOUNT_LABELS = {
    "taxable_amount": re.compile(r"taxable\s*(?:value|amount|amt)|sub\s*-?\s*total|assessable\s*value|total\s*(?:before|excl\.?|excluding|w/?o)\s*(?:tax|gst)|amount\s*before\s*tax", re.I),
    "cgst_amount": re.compile(r"\bc\.?\s?gst\b|central\s*(?:gst|tax)", re.I),
    "sgst_amount": re.compile(r"\b(?:s|ut)\.?\s?gst\b|state\s*(?:gst|tax)", re.I),
    "igst_amount": re.compile(r"\bi\.?\s?gst\b|integrated\s*(?:gst|tax)", re.I),
    "cess_amount": re.compile(r"\bcess\b", re.I),
    "total_tax": re.compile(r"total\s*(?:tax|gst)(?:\s*amount)?|tax\s*amount|total\s*taxes", re.I),
    "round_off": re.compile(r"round(?:ed|ing)?\s*-?\s*off|rounding", re.I),
    "grand_total": re.compile(
        r"grand\s*total|total\s*amount\s*(?:payable|due)?|invoice\s*(?:total|value|amount)|amount\s*payable|net\s*payable|"
        r"total\s*payable|balance\s*due|total\s*invoice\s*value|amount\s*due|\btotal\b", re.I),
}
GRAND_TOTAL_GENERIC_EXCLUDE = re.compile(r"sub|taxable|tax\b|gst|qty|quantity|discount|words|hsn|items?\b|pages?\b", re.I)
AMOUNT_LINE_EXCLUDE = re.compile(r"in\s*words|rupees\s.*only|amount\s*chargeable\s*\(in\s*words\)", re.I)
TITLE_WORDS = re.compile(r"tax\s*invoice|invoice|original|duplicate|triplicate|copy|recipient|supplier|bill\s*of\s*supply|page\s*\d|gstin|phone|mobile|e-?mail|www\.|http|@", re.I)


def _after(line: Line, m: re.Match) -> tuple[str, int]:
    return line.text[m.end():], m.end()


def _below(lines: list[Line], line: Line, label_box, max_lines=6):
    """Lines under a label (same page), each reduced to words within the label's column."""
    if not label_box:
        return []
    x0, x1 = label_box[0] - 0.03, label_box[2] + 0.12
    page_lines = lines[line.page - 1]
    out = []
    for nxt in page_lines[line.idx + 1: line.idx + 1 + max_lines]:
        cols = [w for w in nxt.words if x0 <= (w["b"][0] + w["b"][2]) / 2 <= x1]
        if cols:
            out.append((nxt, Line.build(nxt.page, nxt.idx, cols)))
    return out


def find_invoice_number(lines):
    for page_lines in lines[:2]:
        for ln in page_lines:
            for m in INV_NO_LABEL.finditer(ln.text):
                rest, _ = _after(ln, m)
                rest = re.sub(r"^\s*[.:#\-]*\s*", "", rest)
                v = INV_NO_VALUE.match(rest)
                if v and re.search(r"\d", v.group(0)) and not INV_DATE_LABEL.fullmatch(v.group(0)):
                    return v.group(0), ln.page, ln.box_for(m.end(), m.end() + len(rest))
                for _, col in _below(lines, ln, ln.box_for(m.start(), m.end()), 3):
                    v = INV_NO_VALUE.search(col.text)
                    if v and re.search(r"\d", v.group(0)) and not parse_dates(v.group(0)):
                        return v.group(0), col.page, col.box_for(v.start(), v.end())
    return None, None, None


def find_labeled_date(lines, label_rx, exclude=None, pages=2):
    for page_lines in lines[:pages]:
        for ln in page_lines:
            for m in label_rx.finditer(ln.text):
                if exclude and exclude.search(ln.text[max(0, m.start() - 12): m.end() + 2]):
                    continue
                rest, off = _after(ln, m)
                ds = parse_dates(rest)
                if ds:
                    o, dt = ds[0]
                    return dt, ln.page, ln.box_for(off + o, off + o + 10)
                for _, col in _below(lines, ln, ln.box_for(m.start(), m.end()), 3):
                    ds = parse_dates(col.text)
                    if ds:
                        return ds[0][1], col.page, col.box_for(ds[0][0], ds[0][0] + 10)
    return None, None, None


def amount_candidates(lines, field, limit=4):
    """Labelled amounts, last occurrence first (summary block is at the end)."""
    rx = AMOUNT_LABELS[field]
    cands = []
    for page_lines in reversed(lines):
        for ln in reversed(page_lines):
            if AMOUNT_LINE_EXCLUDE.search(ln.text):
                continue
            for m in rx.finditer(ln.text):
                if field == "grand_total" and m.group(0).strip().lower() == "total" and GRAND_TOTAL_GENERIC_EXCLUDE.search(ln.text):
                    continue
                if field in ("cgst_amount", "sgst_amount", "igst_amount") and re.search(r"gstin|reg", ln.text[m.start(): m.end() + 4], re.I):
                    continue
                rest, off = _after(ln, m)
                toks = money_tokens(rest)
                strong = [t for t in toks if t[2]] or toks
                if strong:
                    o, v, _ = strong[-1]
                    cands.append((v, ln.page, ln.box_for(off + o, off + o + len(str(v))), "same line"))
                else:
                    lbox = ln.box_for(m.start(), m.end())
                    lxc = (lbox[0] + lbox[2]) / 2 if lbox else 0
                    for _, col in _below(lines, ln, lbox):
                        nums = [(abs((w["b"][0] + w["b"][2]) / 2 - lxc), t[1], w["b"])
                                for w in col.words for t in money_tokens(w["t"]) if t[2]]
                        if nums:
                            _, v, b = min(nums, key=lambda x: x[0])
                            cands.append((v, col.page, b, "column"))
                if len(cands) >= limit:
                    return cands
    return cands


def guess_vendor_name(lines):
    if not lines or not lines[0]:
        return None
    top = [ln for ln in lines[0] if ln.words and ln.words[0]["b"][1] < 0.3]
    best, best_h = None, 0.0
    for ln in top:
        letters = sum(c.isalpha() for c in ln.text)
        if letters < 4 or TITLE_WORDS.search(ln.text) or letters < len(ln.text.replace(" ", "")) * 0.5:
            continue
        h = sum(w["b"][3] - w["b"][1] for w in ln.words) / len(ln.words)
        if h > best_h * 1.05:
            best, best_h = ln, h
    return best.text.strip(" :,-") if best else None


# ---------------------------------------------------------------- main

def _f(value, confidence, source, page=None, box=None, note=None):
    return {"value": value, "confidence": confidence, "source": source, "page": page, "box": box, "note": note}


def _num(v):
    return None if v is None else str(v)


def reconcile(cands: dict) -> dict:
    """Pick one candidate per amount field so the invoice adds up."""
    keys = ["taxable_amount", "cgst_amount", "sgst_amount", "igst_amount", "cess_amount", "round_off", "grand_total"]
    options = {k: (cands.get(k) or [])[:4] + [None] for k in keys}
    best, best_score = None, None
    for combo in product(*(options[k] for k in keys)):
        pick = dict(zip(keys, combo))
        g = pick["grand_total"]
        t = pick["taxable_amount"]
        if g is None or t is None:
            continue
        taxes = sum((pick[k][0] for k in ("cgst_amount", "sgst_amount", "igst_amount", "cess_amount") if pick[k]), ZERO)
        ro = pick["round_off"][0] if pick["round_off"] else ZERO
        diff = abs(t[0] + taxes + ro - g[0])
        if diff > TOL:
            continue
        if pick["igst_amount"] and (pick["cgst_amount"] or pick["sgst_amount"]):
            continue
        if pick["cgst_amount"] and pick["sgst_amount"] and pick["cgst_amount"][0] != pick["sgst_amount"][0]:
            continue
        # prefer: exact, more fields used, earlier (later-in-document) candidates
        used = sum(1 for k in keys if pick[k])
        rank = sum(options[k].index(pick[k]) for k in keys if pick[k])
        score = (diff, -used, rank)
        if best_score is None or score < best_score:
            best, best_score = pick, score
    return best or {}


def extract_fields(pages: list[dict], *, company_gstin=None, company_state=None, vendors=(), template_values=None) -> dict:
    lines = build_lines(pages)
    full_text = "\n".join(ln.text for pl in lines for ln in pl)
    template_values = template_values or {}
    out, issues, warnings, checks = {}, [], [], []

    # GSTINs
    found = find_gstins(full_text)
    own = (company_gstin or "").upper() or None
    others = [g for g in found if g[0] != own]
    if own and found and not any(g[0] == own for g in found):
        issues.append({"code": "BUYER_GSTIN_MISMATCH",
                       "message": f"This invoice does not show your company's GSTIN ({own}). It may be addressed to another company."})
    elif own and any(g[0] == own for g in found):
        checks.append("Invoice is addressed to this company's GSTIN.")
    vendor_by_gstin = {(v.gstin or "").upper(): v for v in vendors if v.gstin}
    vg = next((g for g in others if g[0] in vendor_by_gstin), None) or (others[0] if others else None)
    if vg:
        conf = "high" if vg[1] else "low"
        out["vendor_gstin"] = _f(vg[0], conf, "pattern",
                                 note=None if vg[1] else "GSTIN check digit does not match: verify for an OCR misread")
        if len(others) > 1:
            out["vendor_gstin"]["note"] = (out["vendor_gstin"]["note"] or "") + f" {len(others)} other GSTINs on the invoice; first one used."
    else:
        out["vendor_gstin"] = _f(None, "missing", None)
        warnings.append({"code": "GSTIN_MISSING", "message": "No supplier GSTIN found (unregistered vendor or unreadable)."})

    # Vendor
    matched = vendor_by_gstin.get(out["vendor_gstin"]["value"] or "")
    if matched:
        out["vendor_name"] = _f(matched.name, "high", "vendor master")
    else:
        name = template_values.get("vendor_name") or guess_vendor_name(lines)
        out["vendor_name"] = _f(name, "low" if name else "missing", "layout" if name else None)
    out["vendor_id"] = _f(matched.id if matched else None, "high" if matched else "missing", "GSTIN match" if matched else None)

    # Invoice number
    if template_values.get("invoice_number"):
        out["invoice_number"] = _f(template_values["invoice_number"], "high", "template")
    else:
        v, pg, box = find_invoice_number(lines)
        out["invoice_number"] = _f(v, "medium" if v else "missing", "label" if v else None, pg, box)

    # Dates
    if template_values.get("invoice_date"):
        inv_date = template_values["invoice_date"]
        out["invoice_date"] = _f(inv_date.isoformat(), "high", "template")
    else:
        inv_date, pg, box = find_labeled_date(lines, INV_DATE_LABEL, DATE_LABEL_EXCLUDE)
        if not inv_date:
            first = parse_dates("\n".join(ln.text for ln in (lines[0] if lines else [])))
            inv_date = first[0][1] if first else None
            out["invoice_date"] = _f(inv_date.isoformat() if inv_date else None, "low" if inv_date else "missing",
                                     "first date on page" if inv_date else None)
        else:
            out["invoice_date"] = _f(inv_date.isoformat(), "medium", "label", pg, box)

    if template_values.get("due_date"):
        out["due_date"] = _f(template_values["due_date"].isoformat(), "high", "template")
    else:
        due, pg, box = find_labeled_date(lines, DUE_DATE_LABEL, pages=len(lines))
        if due:
            out["due_date"] = _f(due.isoformat(), "medium", "label", pg, box)
        else:
            m = TERMS_DAYS.search(full_text)
            days = int(m.group(1) or m.group(2)) if m else None
            if inv_date and days:
                out["due_date"] = _f((inv_date + timedelta(days=days)).isoformat(), "medium", f"payment terms ({days} days)")
            elif inv_date:
                out["due_date"] = _f((inv_date + timedelta(days=30)).isoformat(), "low", "default 30 days",
                                     note="No due date on invoice; 30 days assumed")
            else:
                out["due_date"] = _f(None, "missing", None)

    # Amounts
    cands = {k: [(v, pg, box, how) for v, pg, box, how in amount_candidates(lines, k)] for k in AMOUNT_LABELS}
    for k, v in template_values.items():
        if k in cands and isinstance(v, Decimal):
            cands[k] = [(v, None, None, "template")] + cands[k]
    pick = reconcile(cands)
    consistent = bool(pick)
    if consistent:
        checks.append("Taxable value + GST + round-off equals the grand total.")
    for k in ["taxable_amount", "cgst_amount", "sgst_amount", "igst_amount", "cess_amount", "round_off", "grand_total"]:
        c = pick.get(k) if consistent else (cands.get(k) or [None])[0]
        if c:
            src = "template" if c[3] == "template" else f"label ({c[3]})"
            conf = "high" if consistent else "medium"
            out[k] = _f(_num(c[0]), conf, src, c[1], c[2])
        elif k in ("taxable_amount", "grand_total"):
            out[k] = _f(None, "missing", None)
        else:
            out[k] = _f("0.00" if consistent else None, "high" if consistent else "missing", "not on invoice" if consistent else None)

    # derive one missing amount when the others are known
    def d(k):
        return parse_money(out.get(k, {}).get("value"))
    tax_sum = sum((d(k) or ZERO for k in ("cgst_amount", "sgst_amount", "igst_amount", "cess_amount")), ZERO)
    if not consistent:
        if d("grand_total") is None and d("taxable_amount") is not None:
            out["grand_total"] = _f(_num(d("taxable_amount") + tax_sum + (d("round_off") or ZERO)), "low", "calculated")
        elif d("taxable_amount") is None and d("grand_total") is not None and tax_sum:
            out["taxable_amount"] = _f(_num(d("grand_total") - tax_sum - (d("round_off") or ZERO)), "low", "calculated")
        t, g = d("taxable_amount"), d("grand_total")
        if t is not None and g is not None and abs(t + tax_sum + (d("round_off") or ZERO) - g) > TOL:
            issues.append({"code": "TOTAL_MISMATCH", "message": f"Taxable {t} + GST {tax_sum} does not equal total {g}. Check the amounts."})
        elif t is None or g is None:
            issues.append({"code": "AMOUNTS_INCOMPLETE", "message": "Could not read the taxable value and/or grand total."})
    out["total_tax"] = _f(_num(tax_sum), out.get("cgst_amount", {}).get("confidence", "low"), "sum of GST")

    # GST type vs states
    vg_val = out["vendor_gstin"]["value"]
    if vg_val and company_state and (d("cgst_amount") or d("igst_amount")):
        same_state = vg_val[:2] == company_state
        if same_state and d("igst_amount"):
            warnings.append({"code": "GST_TYPE", "message": "Vendor is in your state but invoice charges IGST (expected CGST+SGST)."})
        if not same_state and (d("cgst_amount") or d("sgst_amount")):
            warnings.append({"code": "GST_TYPE", "message": "Vendor is in another state but invoice charges CGST+SGST (expected IGST)."})
    if d("cess_amount"):
        warnings.append({"code": "CESS", "message": "Invoice has cess. Bills → Books posting does not split cess yet."})

    # Currency
    cur = "INR"
    if not re.search(r"₹|\bINR\b|\bRs\.?", full_text) and re.search(r"\bUSD\b|US\$|\$", full_text):
        cur = "USD"
    elif not re.search(r"₹|\bINR\b|\bRs\.?", full_text) and re.search(r"\bEUR\b|€", full_text):
        cur = "EUR"
    out["currency"] = _f(cur, "medium", "symbols")

    # Dates sanity
    if inv_date:
        today = date.today()
        if inv_date > today + timedelta(days=1):
            issues.append({"code": "FUTURE_DATE", "message": f"Invoice date {inv_date} is in the future."})
        elif inv_date < today - timedelta(days=550):
            warnings.append({"code": "OLD_INVOICE", "message": f"Invoice date {inv_date} is more than 18 months old."})
    for k in ("invoice_number", "invoice_date", "grand_total"):
        if not out.get(k, {}).get("value"):
            issues.append({"code": "MISSING_" + k.upper(), "message": f"{k.replace('_', ' ').capitalize()} not found: enter it by hand."})

    return {"fields": out, "issues": issues, "warnings": warnings, "checks": checks}
