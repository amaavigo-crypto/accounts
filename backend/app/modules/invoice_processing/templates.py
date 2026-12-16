"""Zone OCR templates per vendor. No AI.

A zone is a rectangle (0..1 page coordinates) on the first page, the last page or a
fixed page. Words whose centre falls inside the zone are read and parsed for that field.
Zones come from boxes a user draws on the review screen ("drawn") and from the positions
of values the user confirmed when saving a bill ("learned"). Drawn zones are never
overwritten by learned ones.
"""
import re
from decimal import Decimal

from app.modules.invoice_processing.fields import parse_date, parse_money, money_tokens, find_gstins, INV_NO_VALUE
from app.modules.invoice_processing.ocr import visual_lines

TEMPLATE_FIELDS = {
    "invoice_number": "text",
    "invoice_date": "date",
    "due_date": "date",
    "vendor_name": "text",
    "vendor_gstin": "gstin",
    "taxable_amount": "money",
    "cgst_amount": "money",
    "sgst_amount": "money",
    "igst_amount": "money",
    "cess_amount": "money",
    "round_off": "money",
    "grand_total": "money",
}
PAD_Y = 0.006
GROW_X = 0.08


def page_index(ref, n_pages: int) -> int | None:
    if ref == "first":
        return 0
    if ref == "last":
        return n_pages - 1
    try:
        i = int(ref) - 1
    except (TypeError, ValueError):
        return None
    return i if 0 <= i < n_pages else None


def words_in_box(words, box, pad=0.004):
    x0, y0, x1, y1 = box
    return [w for w in words
            if x0 - pad <= (w["b"][0] + w["b"][2]) / 2 <= x1 + pad and y0 - pad <= (w["b"][1] + w["b"][3]) / 2 <= y1 + pad]


def text_in_box(words, box) -> str:
    return "\n".join(" ".join(w["t"] for w in ln) for ln in visual_lines(words_in_box(words, box)))


def parse_as(kind: str, text: str):
    text = (text or "").strip()
    if not text:
        return None
    if kind == "date":
        return parse_date(text)
    if kind == "money":
        toks = money_tokens(text)
        strong = [t for t in toks if t[2]] or toks
        return strong[-1][1] if strong else parse_money(text)
    if kind == "gstin":
        g = find_gstins(text)
        return g[0][0] if g else None
    if kind == "text" and text:
        if " " not in text.strip() or "\n" in text:
            m = INV_NO_VALUE.search(text.split("\n")[0])
            return m.group(0) if m and re.search(r"\d", m.group(0)) else text.split("\n")[0].strip()
        return text.strip()
    return text


def read_zone(pages: list[dict], page_ref, box, field: str):
    i = page_index(page_ref, len(pages))
    if i is None:
        return None, ""
    raw = text_in_box(pages[i].get("words") or [], box)
    kind = TEMPLATE_FIELDS.get(field, "text")
    if field == "vendor_name":
        return (raw.split("\n")[0].strip() or None), raw
    return parse_as(kind, raw), raw


def apply_template(pages: list[dict], zones: dict) -> dict:
    values = {}
    for field, z in (zones or {}).items():
        if field not in TEMPLATE_FIELDS:
            continue
        v, _ = read_zone(pages, z.get("page"), z.get("box"), field)
        if v is not None and v != "":
            values[field] = v
    return values


# ---------------------------------------------------------------- learning

def _value_matches(kind, field, target, text):
    if kind == "money":
        v = parse_as("money", text)
        return v is not None and abs(v - target) < Decimal("0.005")
    if kind == "date":
        return parse_date(text) == target
    if kind == "gstin":
        return parse_as("gstin", text) == target
    return re.sub(r"\s+", "", text).upper().strip(".:#") == re.sub(r"\s+", "", str(target)).upper()


def locate_value(pages: list[dict], field: str, target):
    """Find where a confirmed value is printed. Header fields: first occurrence; amounts: last."""
    kind = TEMPLATE_FIELDS[field]
    hits = []
    for pi, p in enumerate(pages):
        for ln in visual_lines(p.get("words") or []):
            for size in (1, 2, 3, 4):
                for j in range(0, len(ln) - size + 1):
                    ws = ln[j:j + size]
                    text = " ".join(w["t"] for w in ws)
                    if _value_matches(kind, field, target, text):
                        box = [min(w["b"][0] for w in ws), min(w["b"][1] for w in ws),
                               max(w["b"][2] for w in ws), max(w["b"][3] for w in ws)]
                        hits.append((pi, box))
                if hits and size == 1:
                    break
    if not hits:
        return None
    pi, box = hits[-1] if kind == "money" else hits[0]
    n = len(pages)
    ref = "first" if pi == 0 else "last" if pi == n - 1 else pi + 1
    x0, y0, x1, y1 = box
    if kind == "money":                       # right-aligned numbers grow to the left
        x0 = max(0.0, x0 - GROW_X)
    else:                                     # left-aligned text grows to the right
        x1 = min(1.0, x1 + GROW_X)
    return {"page": ref, "box": [round(x0, 4), round(max(0, y0 - PAD_Y), 4), round(x1, 4), round(min(1, y1 + PAD_Y), 4)], "source": "learned"}


def learn_zones(pages: list[dict], confirmed: dict, existing: dict, drawn: dict | None = None) -> dict:
    zones = dict(existing or {})
    for field, z in (drawn or {}).items():
        if field in TEMPLATE_FIELDS and z and z.get("box"):
            zones[field] = {"page": z.get("page", "first"), "box": [round(float(c), 4) for c in z["box"]], "source": "drawn"}
    for field, value in confirmed.items():
        if field not in TEMPLATE_FIELDS or value in (None, "") or zones.get(field, {}).get("source") == "drawn":
            continue
        if TEMPLATE_FIELDS[field] == "money" and Decimal(str(value)) == 0:
            continue
        loc = locate_value(pages, field, value)
        if loc:
            zones[field] = loc
    return zones
