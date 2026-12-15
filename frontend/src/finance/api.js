import { API_BASE, authFetch, scopeQuery } from "../services/session";

export async function call(method, path, body, { query = {}, form } = {}) {
  const qs = new URLSearchParams(Object.entries(query).filter(([, v]) => v !== undefined && v !== null && v !== ""));
  const sep = path.includes("?") ? "&" : "?";
  const url = `${API_BASE}${path}${sep}${scopeQuery()}${qs.toString() ? "&" + qs : ""}`;
  const init = { method };
  if (form) init.body = form;
  else if (body !== undefined) {
    init.headers = { "Content-Type": "application/json" };
    init.body = JSON.stringify(body);
  }
  const res = await authFetch(url, init);
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) {
    const d = data?.detail;
    const msg = Array.isArray(d) ? d.map((e) => `${e.loc?.slice(-1)[0]}: ${e.msg}`).join("; ") : d || text || res.statusText;
    throw new Error(msg);
  }
  return data;
}

export const get = (p, query) => call("GET", p, undefined, { query });
export const post = (p, body, query) => call("POST", p, body ?? {}, { query });
export const patch = (p, body) => call("PATCH", p, body);
export const put = (p, body) => call("PUT", p, body);
export const del = (p) => call("DELETE", p);
