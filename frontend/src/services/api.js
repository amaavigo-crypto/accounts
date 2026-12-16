import { API_BASE, authFetch, fileUrl } from "./session";


const API = `${API_BASE}/api/payables`;
const VENDORS_API = `${API_BASE}/api/vendors`;
const params = "?tenant_id=1&company_id=1";

export async function getDashboard() {
  const response = await authFetch(`${API}/dashboard${params}`);
  if (!response.ok) throw new Error("Dashboard request failed");
  return response.json();
}

export async function getBills() {
  const response = await authFetch(`${API}/bills${params}`);
  if (!response.ok) throw new Error("Bills request failed");
  return response.json();
}

export async function createBill(data) {
  const response = await authFetch(`${API}/bills${params}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });

  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

export async function updateBill(billId, data) {
  const response = await authFetch(`${API}/bills/${billId}${params}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });

  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

export async function cancelBill(billId) {
  const response = await authFetch(`${API}/bills/${billId}/cancel${params}`, {
    method: "PATCH",
  });

  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

export async function recordPayment(billId, data) {
  const response = await authFetch(
    `${API}/bills/${billId}/payments${params}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }
  );

  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

// Vendor Management APIs

export async function getVendors() {
  const response = await authFetch(`${VENDORS_API}/${params}`);
  if (!response.ok) throw new Error("Failed to load vendors");
  return response.json();
}

export async function createVendor(data) {
  const response = await authFetch(`${VENDORS_API}/${params}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });

  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

export async function updateVendor(vendorId, data) {
  const response = await authFetch(`${VENDORS_API}/${vendorId}${params}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });

  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

export async function getBillDetails(billId) {
  const response = await authFetch(`${API}/bills/${billId}${params}`);

  if (!response.ok) {
    throw new Error("Failed to load bill details");
  }

  return response.json();
}

const CLIENTS_API = `${API_BASE}/api/clients`;

export async function getClients(search = "", status = "") {
  const query = new URLSearchParams({ tenant_id: "1", company_id: "1", search, status });
  const response = await authFetch(`${CLIENTS_API}/?${query}`);
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}
export async function createClient(data) {
  const response = await authFetch(`${CLIENTS_API}/?tenant_id=1&company_id=1`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data)
  });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}
export async function updateClient(id, data) {
  const response = await authFetch(`${CLIENTS_API}/${id}?tenant_id=1&company_id=1`, {
    method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data)
  });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}
export async function uploadClientDocument(id, documentType, file) {
  const form = new FormData(); form.append("file", file);
  const response = await authFetch(`${CLIENTS_API}/${id}/documents?tenant_id=1&company_id=1&document_type=${encodeURIComponent(documentType)}`, { method: "POST", body: form });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}
export async function updateClientStage(id, stage) {
  const response = await authFetch(`${CLIENTS_API}/${id}/stage?tenant_id=1&company_id=1&stage=${stage}`, { method: "POST" });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

export async function updateClientDocumentStatus(clientId, documentId, verificationStatus) {
  const response = await authFetch(`${CLIENTS_API}/${clientId}/documents/${documentId}?tenant_id=1&company_id=1&verification_status=${verificationStatus}`, { method: "PATCH" });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}
export async function approveClientCredit(clientId) {
  const response = await authFetch(`${CLIENTS_API}/${clientId}/approve-credit?tenant_id=1&company_id=1&approved_by=Accountant`, { method: "POST" });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}
export async function approveClientFinance(clientId) {
  const response = await authFetch(`${CLIENTS_API}/${clientId}/approve-finance?tenant_id=1&company_id=1&approved_by=Finance`, { method: "POST" });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}
export async function saveClientTallyMapping(clientId, data) {
  const query = new URLSearchParams({ tenant_id: "1", company_id: "1", mapped_by: "Accountant" });
  const response = await authFetch(`${CLIENTS_API}/${clientId}/tally-mapping?${query}`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data)
  });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

const PROFORMAS_API = `${API_BASE}/api/proforma-invoices`;
export async function getProformas() {
  const response = await authFetch(PROFORMAS_API + "/" + params);
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}
export async function createProforma(data) {
  const response = await authFetch(PROFORMAS_API + "/" + params, { method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(data) });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}
export async function updateProformaStatus(id, status, action_by, reason = null) {
  const response = await authFetch(PROFORMAS_API + "/" + id + "/status" + params, { method:"PATCH", headers:{"Content-Type":"application/json"}, body:JSON.stringify({status, action_by, reason}) });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

export function getProformaPdfUrl(id) {
  return fileUrl("/api/proforma-invoices/" + id + "/pdf");
}



// Accounts Receivable APIs
const RECEIVABLES_API = `${API_BASE}/api/receivables`;

export async function getARInvoices(search = "", status = "") {
  const query = new URLSearchParams({
    tenant_id: "1",
    company_id: "1",
    search,
    status: status === "ALL" ? "" : status,
  });
  const response = await authFetch(`${RECEIVABLES_API}/invoices?${query}`);
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

export async function getARInvoice(invoiceId) {
  const query = new URLSearchParams({ tenant_id: "1", company_id: "1" });
  const response = await authFetch(`${RECEIVABLES_API}/invoices/${invoiceId}?${query}`);
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}


// Accounts Receivable reminder review and approval APIs

export async function getARReminders(status = "") {
  const query = new URLSearchParams({ tenant_id: "1", company_id: "1", status });
  const response = await authFetch(`${RECEIVABLES_API}/reminders?${query}`);
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

export async function updateARReminder(id, data) {
  const response = await authFetch(`${RECEIVABLES_API}/reminders/${id}?tenant_id=1&company_id=1`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
  });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

export async function approveARReminder(id, actionBy = "Demo User") {
  const query = new URLSearchParams({ tenant_id: "1", company_id: "1", action_by: actionBy });
  const response = await authFetch(`${RECEIVABLES_API}/reminders/${id}/approve?${query}`, { method: "POST" });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

export async function rejectARReminder(id, reason, actionBy = "Demo User") {
  const query = new URLSearchParams({ tenant_id: "1", company_id: "1", action_by: actionBy, reason });
  const response = await authFetch(`${RECEIVABLES_API}/reminders/${id}/reject?${query}`, { method: "POST" });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

export async function sendARReminder(id) {
  const query = new URLSearchParams({ tenant_id: "1", company_id: "1" });
  const response = await authFetch(`${RECEIVABLES_API}/reminders/${id}/send?${query}`, { method: "POST" });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}
