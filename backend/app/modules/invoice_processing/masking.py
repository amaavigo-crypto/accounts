"""Masking of sensitive numbers on invoices (no AI): PAN, Aadhaar, bank account numbers,
IFSC and UPI IDs. Users without a finance role see black boxes on previews and
XXXX-masked text. GSTINs stay visible: they are public and needed for review."""
import re

from app.modules.invoice_processing.ocr import visual_lines

FINANCE_ROLES = ("ACCOUNTS", "FINANCE_REVIEWER", "APPROVER", "CA")   # ADMIN always allowed

PAN = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
IFSC = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
DIGITS = re.compile(r"^\d{9,18}$")
AADHAAR_PART = re.compile(r"^\d{4}$")
UPI = re.compile(r"^[\w.\-]{2,}@[a-z]{2,}$", re.I)
BANK_CONTEXT = re.compile(r"a/?c|account|acct|acc\.?\s*no|bank|beneficiary", re.I)
UPI_CONTEXT = re.compile(r"upi|vpa", re.I)


def _clean(t):
    return t.strip(".,:;()[]")


def find_sensitive(pages: list[dict]) -> list[dict]:
    """[{page, box, kind, word_text}] for every sensitive word."""
    hits = []
    for p in pages:
        for line in visual_lines(p.get("words") or []):
            text = " ".join(w["t"] for w in line)
            bank_line = bool(BANK_CONTEXT.search(text))
            upi_line = bool(UPI_CONTEXT.search(text))
            for i, w in enumerate(line):
                t = _clean(w["t"]).upper()
                kind = None
                if PAN.match(t):
                    kind = "PAN"
                elif IFSC.match(t):
                    kind = "IFSC"
                elif bank_line and DIGITS.match(t):
                    kind = "BANK_ACCOUNT"
                elif re.fullmatch(r"\d{12}", t) and not bank_line:
                    kind = "AADHAAR"
                elif upi_line and UPI.match(_clean(w["t"])):
                    kind = "UPI"
                elif AADHAAR_PART.match(t) and i + 2 < len(line) and all(AADHAAR_PART.match(_clean(x["t"])) for x in line[i + 1:i + 3]) \
                        and not (i > 0 and AADHAAR_PART.match(_clean(line[i - 1]["t"]))):
                    for x in line[i:i + 3]:
                        hits.append({"page": p["n"], "box": x["b"], "kind": "AADHAAR", "t": x["t"]})
                    continue
                if kind:
                    hits.append({"page": p["n"], "box": w["b"], "kind": kind, "t": w["t"]})
    return hits


def mask_token(t: str) -> str:
    core = _clean(t)
    keep = core[-4:] if len(core) > 6 else ""
    return t.replace(core, "X" * (len(core) - len(keep)) + keep)


def masked_text(pages: list[dict], hits: list[dict]) -> str:
    secret = {(h["page"], tuple(h["box"])) for h in hits}
    out = []
    for p in pages:
        out.append(f"--- Page {p['n']} ({p.get('method')}) ---")
        for line in visual_lines(p.get("words") or []):
            out.append(" ".join(mask_token(w["t"]) if (p["n"], tuple(w["b"])) in secret else w["t"] for w in line))
    return "\n".join(out)


def can_see_unmasked(scope) -> bool:
    return scope.has(*FINANCE_ROLES)
