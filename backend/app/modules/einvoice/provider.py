"""IRP providers. MOCK is for development only. LIVE talks to a GST Suvidha Provider (GSP) over HTTPS.

The LIVE adapter follows the NIC response convention ({"Status": 1, "Data": {...}} / {"Status": 0, "ErrorDetails": [...]}).
GSPs differ in their auth and URL layout, so every path and credential comes from the environment. It has NOT been run
against a real GSP or the IRP sandbox: do that with your GSP's sandbox credentials before using it for real invoices."""
import hashlib
import json
import random
import urllib.error
import urllib.request
from datetime import datetime, timedelta

from app.core.config import settings


class IrpError(Exception):
    def __init__(self, code: str, message: str, uncertain: bool = False, data: dict | None = None):
        super().__init__(message)
        self.code, self.message, self.uncertain, self.data = code, message, uncertain, data or {}


def compute_irn(seller_gstin: str, fy: str, doc_type: str, doc_no: str) -> str:
    """The IRN is the SHA-256 hash of seller GSTIN + financial year + document type + document number (as the IRP defines it)."""
    return hashlib.sha256(f"{seller_gstin}{fy}{doc_type}{doc_no}".encode()).hexdigest()


class MockIrp:
    mode = "MOCK"

    def __init__(self):
        if settings.APP_ENV.lower() == "production":
            raise IrpError("MOCK_IN_PRODUCTION", "IRP_MODE=MOCK is refused when APP_ENV=production")

    def generate(self, payload: dict, fy: str) -> dict:
        irn = compute_irn(payload["SellerDtls"]["Gstin"], fy, payload["DocDtls"]["Typ"], payload["DocDtls"]["No"])
        if irn in MOCK_STORE:
            raise IrpError("2150", "Duplicate IRN", data=MOCK_STORE[irn])
        res = {"Irn": irn, "AckNo": str(random.randint(10**14, 10**15 - 1)), "AckDt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
               "SignedQRCode": f"MOCK-QR:{irn[:16]}", "SignedInvoice": "MOCK"}
        MOCK_STORE[irn] = res
        return res

    def lookup(self, seller_gstin: str, fy: str, doc_type: str, doc_no: str) -> dict | None:
        return MOCK_STORE.get(compute_irn(seller_gstin, fy, doc_type, doc_no))

    def cancel(self, irn: str, reason_code: str, remark: str) -> dict:
        res = MOCK_STORE.get(irn)
        if not res:
            raise IrpError("2270", "IRN not found")
        age = datetime.now() - datetime.strptime(res["AckDt"], "%Y-%m-%d %H:%M:%S")
        if age > timedelta(hours=24):
            raise IrpError("2279", "IRN can be cancelled only within 24 hours of generation")
        MOCK_STORE.pop(irn)
        return {"Irn": irn, "CancelDate": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}


MOCK_STORE: dict[str, dict] = {}


class HttpIrp:
    mode = "LIVE"

    def __init__(self):
        if not settings.IRP_BASE_URL or not settings.IRP_CLIENT_ID or not settings.IRP_USERNAME:
            raise IrpError("NOT_CONFIGURED", "IRP_BASE_URL, IRP_CLIENT_ID, IRP_CLIENT_SECRET, IRP_USERNAME and IRP_PASSWORD must be set for LIVE mode")
        self._token: str | None = None

    def _call(self, path: str, body: dict | None = None, method: str = "POST", auth: bool = True, query: str = "") -> dict:
        req = urllib.request.Request(settings.IRP_BASE_URL.rstrip("/") + path + query, method=method,
                                     data=json.dumps(body).encode() if body is not None else None)
        req.add_header("Content-Type", "application/json")
        req.add_header("client_id", settings.IRP_CLIENT_ID)
        req.add_header("client_secret", settings.IRP_CLIENT_SECRET)
        if auth:
            req.add_header("Authorization", f"Bearer {self._login()}")
        try:
            with urllib.request.urlopen(req, timeout=settings.IRP_TIMEOUT_SECONDS) as r:
                return json.loads(r.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            try:
                return json.loads(e.read().decode() or "{}")
            except ValueError:
                raise IrpError(f"HTTP{e.code}", f"GSP returned HTTP {e.code}", uncertain=e.code >= 500)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            # The request may or may not have reached the IRP: the caller must reconcile before retrying.
            raise IrpError("NETWORK", f"No answer from the GSP ({e})", uncertain=True)

    def _login(self) -> str:
        if self._token:
            return self._token
        res = self._call(settings.IRP_AUTH_PATH, {"UserName": settings.IRP_USERNAME, "Password": settings.IRP_PASSWORD,
                                                   "client_id": settings.IRP_CLIENT_ID, "client_secret": settings.IRP_CLIENT_SECRET}, auth=False)
        data = res.get("Data") or res.get("data") or res
        token = data.get("AuthToken") or data.get("access_token") or data.get("token")
        if not token:
            raise IrpError("AUTH_FAILED", f"GSP login failed: {_errors(res) or 'no token in response'}")
        self._token = token
        return token

    @staticmethod
    def _unwrap(res: dict) -> dict:
        if res.get("Status") in (1, "1", True) or (res.get("Data") and not res.get("ErrorDetails")):
            return res.get("Data") or res.get("data") or {}
        errs = res.get("ErrorDetails") or []
        code = str(errs[0].get("ErrorCode")) if errs else "UNKNOWN"
        raise IrpError(code, _errors(res) or "IRP rejected the request", data=res.get("InfoDtls") or {})

    def generate(self, payload: dict, fy: str) -> dict:
        return self._unwrap(self._call(settings.IRP_GENERATE_PATH, payload))

    def lookup(self, seller_gstin: str, fy: str, doc_type: str, doc_no: str) -> dict | None:
        try:
            return self._unwrap(self._call(settings.IRP_GETBYDOC_PATH, method="GET", query=f"?doctype={doc_type}&docnum={doc_no}"))
        except IrpError as e:
            if e.uncertain:
                raise
            return None

    def cancel(self, irn: str, reason_code: str, remark: str) -> dict:
        return self._unwrap(self._call(settings.IRP_CANCEL_PATH, {"Irn": irn, "CnlRsn": reason_code, "CnlRem": remark}))


def _errors(res: dict) -> str:
    return "; ".join(f"{e.get('ErrorCode')}: {e.get('ErrorMessage')}" for e in (res.get("ErrorDetails") or []))


def get_provider():
    mode = settings.IRP_MODE
    if mode == "MOCK":
        return MockIrp()
    if mode == "LIVE":
        return HttpIrp()
    raise IrpError("OFF", "Direct e-invoice submission is switched off (IRP_MODE=OFF). Set IRP_MODE=LIVE with your GSP details, or record the IRN by hand.")
