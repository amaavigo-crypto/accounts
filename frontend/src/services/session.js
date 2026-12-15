export const API_BASE = (import.meta.env.VITE_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
const KEY = "amaavigo_session";

export function getSession() {
  try {
    return JSON.parse(localStorage.getItem(KEY)) || null;
  } catch {
    return null;
  }
}

export function saveSession(session) {
  localStorage.setItem(KEY, JSON.stringify(session));
  window.dispatchEvent(new Event("session-changed"));
}

export function clearSession() {
  localStorage.removeItem(KEY);
  window.dispatchEvent(new Event("session-changed"));
}

export function currentCompany() {
  const s = getSession();
  if (!s) return null;
  return s.user.companies.find((c) => c.company_id === s.companyId) || s.user.companies[0] || null;
}

export function hasRole(...roles) {
  const c = currentCompany();
  if (!c) return false;
  return c.roles.includes("ADMIN") || roles.some((r) => c.roles.includes(r));
}

export function scopeQuery() {
  const s = getSession();
  return s ? `tenant_id=${s.user.tenant_id}&company_id=${s.companyId}` : "";
}

// Adds the login token and forces tenant/company from the session onto every API call,
// so older screens that hard-coded tenant_id=1&company_id=1 follow the selected company.
export async function authFetch(input, init = {}) {
  const s = getSession();
  let url = typeof input === "string" ? input : input.url;
  if (url.startsWith(API_BASE) && s) {
    const u = new URL(url);
    u.searchParams.set("tenant_id", s.user.tenant_id);
    u.searchParams.set("company_id", s.companyId);
    url = u.toString();
  }
  const headers = new Headers(init.headers || {});
  if (s?.token) headers.set("Authorization", `Bearer ${s.token}`);
  const response = await fetch(url, { ...init, headers });
  if (response.status === 401 && s) clearSession();
  return response;
}

// For <a href> / <iframe> links to PDFs and files.
export function fileUrl(path) {
  const s = getSession();
  const sep = path.includes("?") ? "&" : "?";
  return `${API_BASE}${path}${sep}${scopeQuery()}&access_token=${encodeURIComponent(s?.token || "")}`;
}
