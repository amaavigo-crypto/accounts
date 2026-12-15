"""Builds TallyPrime XML (Import Data / Vouchers) from a canonical journal.

Tally sign convention: debit lines carry ISDEEMEDPOSITIVE=Yes and a negative
AMOUNT; credit lines ISDEEMEDPOSITIVE=No and a positive AMOUNT.

Validate against the installed TallyPrime release during the POC; native
JSON (TallyPrime 7.0+) can replace this without changing the canonical
payload.
"""
from decimal import Decimal
from xml.sax.saxutils import escape

BILL_TYPES = {"NEW": "New Ref", "AGAINST": "Agst Ref", "ADVANCE": "Advance", "ON_ACCOUNT": "On Account"}


def _amt(value: Decimal) -> str:
    return f"{value:.2f}"


def canonical_payload(company, entry) -> dict:
    """Database-independent transaction contract (doc section 21.5 / V3 section 11)."""
    return {
        "transaction_id": entry.id,
        "company_id": company.id,
        "company_code": company.code,
        "voucher_type": entry.voucher_type,
        "voucher_date": entry.entry_date.isoformat(),
        "voucher_number": entry.entry_number,
        "external_reference": f"{company.code or 'CO'}-JV-{entry.id}",
        "source_reference": entry.source_reference,
        "narration": entry.narration,
        "currency": entry.currency,
        "exchange_rate": str(entry.exchange_rate),
        "total_amount": str(entry.total_amount),
        "ledger_entries": [
            {
                "ledger": l.party_ledger_name or l.account.tally_ledger_name,
                "type": "DEBIT" if l.debit > 0 else "CREDIT",
                "amount": str(l.debit if l.debit > 0 else l.credit),
                "is_party": bool(l.party_type),
                "bill_reference": l.bill_reference,
                "bill_type": l.bill_type,
                "cost_centre": l.cost_centre,
            }
            for l in entry.lines
        ],
    }


def voucher_xml(tally_company: str, payload: dict) -> str:
    vtype = escape(payload["voucher_type"])
    parts = [
        "<ENVELOPE>",
        "<HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER>",
        "<BODY><IMPORTDATA>",
        "<REQUESTDESC><REPORTNAME>Vouchers</REPORTNAME><STATICVARIABLES>",
        f"<SVCURRENTCOMPANY>{escape(tally_company)}</SVCURRENTCOMPANY>",
        "</STATICVARIABLES></REQUESTDESC>",
        '<REQUESTDATA><TALLYMESSAGE xmlns:UDF="TallyUDF">',
        f'<VOUCHER VCHTYPE="{vtype}" ACTION="Create" OBJVIEW="Accounting Voucher View">',
        f"<DATE>{payload['voucher_date'].replace('-', '')}</DATE>",
        f"<VOUCHERTYPENAME>{vtype}</VOUCHERTYPENAME>",
        f"<VOUCHERNUMBER>{escape(payload['voucher_number'] or '')}</VOUCHERNUMBER>",
        f"<REFERENCE>{escape(payload['external_reference'])}</REFERENCE>",
        f"<NARRATION>{escape((payload.get('narration') or '') + ' [' + payload['external_reference'] + ']')}</NARRATION>",
        "<PERSISTEDVIEW>Accounting Voucher View</PERSISTEDVIEW>",
    ]
    for le in payload["ledger_entries"]:
        amount = Decimal(le["amount"])
        is_debit = le["type"] == "DEBIT"
        signed = -amount if is_debit else amount
        parts.append("<ALLLEDGERENTRIES.LIST>")
        parts.append(f"<LEDGERNAME>{escape(le['ledger'])}</LEDGERNAME>")
        parts.append(f"<ISDEEMEDPOSITIVE>{'Yes' if is_debit else 'No'}</ISDEEMEDPOSITIVE>")
        parts.append(f"<ISPARTYLEDGER>{'Yes' if le['is_party'] else 'No'}</ISPARTYLEDGER>")
        parts.append(f"<AMOUNT>{_amt(signed)}</AMOUNT>")
        if le["is_party"] and le.get("bill_type"):
            parts.append("<BILLALLOCATIONS.LIST>")
            parts.append(f"<NAME>{escape(le.get('bill_reference') or payload['external_reference'])}</NAME>")
            parts.append(f"<BILLTYPE>{BILL_TYPES.get(le['bill_type'], 'On Account')}</BILLTYPE>")
            parts.append(f"<AMOUNT>{_amt(signed)}</AMOUNT>")
            parts.append("</BILLALLOCATIONS.LIST>")
        if le.get("cost_centre"):
            parts.append('<CATEGORYALLOCATIONS.LIST><CATEGORY>Primary Cost Category</CATEGORY>')
            parts.append(f"<COSTCENTREALLOCATIONS.LIST><NAME>{escape(le['cost_centre'])}</NAME><AMOUNT>{_amt(signed)}</AMOUNT></COSTCENTREALLOCATIONS.LIST>")
            parts.append("</CATEGORYALLOCATIONS.LIST>")
        parts.append("</ALLLEDGERENTRIES.LIST>")
    parts.append("</VOUCHER></TALLYMESSAGE></REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>")
    return "".join(parts)
