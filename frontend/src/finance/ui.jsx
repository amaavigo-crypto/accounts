import { useCallback, useEffect, useState } from "react";
import { niceDate, word } from "../app/words";

const show = (v) => (typeof v === "string" && /^\d{4}-\d\d-\d\d$/.test(v) ? niceDate(v) : v ?? "-");

export const inr = (v, cur = "INR") =>
  v === null || v === undefined || v === "" ? "-" :
  `${cur === "INR" ? "₹" : cur + " "}${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

// Local date: toISOString() would give yesterday before 5:30 am in India.
export const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
export const uid = (p) => `${p}-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;

const tone = (s = "") => {
  s = String(s).toUpperCase();
  if (["APPROVED", "ISSUED", "VERIFIED", "MATCHED", "CLOSED", "PAID", "POSTED", "RESOLVED", "FILED", "ACTIVE", "COMPLETED"].includes(s)) return "paid";
  if (["REJECTED", "FAILED", "CRITICAL", "REVIEW", "OVERDUE", "UNCERTAIN", "CANCELLED", "HIGH"].includes(s)) return "overdue";
  return "pending";
};
export const Badge = ({ value }) => <span className={`status-badge ${tone(value)}`}>{word(value)}</span>;

export function useLoad(fn, deps = []) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const reload = useCallback(async () => {
    setLoading(true);
    setError("");
    try { setData(await fn()); } catch (e) { setError(e.message); } finally { setLoading(false); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => { reload(); }, [reload]);
  return { data, error, loading, reload, setData };
}

export function useAction(onDone) {
  const [msg, setMsg] = useState({ ok: "", err: "" });
  const [busy, setBusy] = useState(false);
  const run = async (fn, okText = "Done") => {
    setBusy(true);
    setMsg({ ok: "", err: "" });
    try {
      const r = await fn();
      setMsg({ ok: okText, err: "" });
      onDone && (await onDone(r));
      return r;
    } catch (e) {
      setMsg({ ok: "", err: e.message });
    } finally {
      setBusy(false);
    }
  };
  return { run, busy, msg, setMsg };
}

export const Msg = ({ msg, error }) => (
  <>
    {(msg?.err || error) && <div className="error-message">{msg?.err || error}</div>}
    {msg?.ok && <div className="success-message">{msg.ok}</div>}
  </>
);

export function Table({ columns, rows, empty = "Nothing here yet", rowKey = "id" }) {
  return (
    <div className="table-scroll"><table>
      <thead><tr>{columns.map((c) => <th key={c.label} style={c.right ? { textAlign: "right" } : undefined}>{c.label}</th>)}</tr></thead>
      <tbody>
        {(!rows || rows.length === 0) && <tr><td colSpan={columns.length} style={{ color: "#667085" }}>{empty}</td></tr>}
        {rows?.map((r, i) => (
          <tr key={r[rowKey] ?? i}>
            {columns.map((c) => <td key={c.label} style={c.right ? { textAlign: "right" } : undefined}>{c.render ? c.render(r) : show(r[c.key])}</td>)}
          </tr>
        ))}
      </tbody>
    </table></div>
  );
}

export const Card = ({ title, actions, children }) => (
  <section className="table-card">
    {(title || actions) && (
      <div className="section-header" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 }}>
        <h3 style={{ margin: 0 }}>{title}</h3>
        <div className="bill-actions">{actions}</div>
      </div>
    )}
    {children}
  </section>
);

export const Field = ({ label, children }) => (
  <label style={{ display: "grid", gap: 4, fontSize: 12, fontWeight: 600 }}>{label}{children}</label>
);

export const Grid = ({ children, cols = 3 }) => (
  <div style={{ display: "grid", gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`, gap: 12, marginBottom: 12 }}>{children}</div>
);

export const Stat = ({ label, value, sub }) => (
  <div className="stat-card">
    <div style={{ fontSize: 11, color: "#667085", fontWeight: 700, textTransform: "uppercase" }}>{label}</div>
    <div style={{ fontSize: 22, fontWeight: 800, marginTop: 6 }}>{value}</div>
    {sub && <div style={{ fontSize: 11, color: "#667085", marginTop: 4 }}>{sub}</div>}
  </div>
);

export function Tabs({ tabs, value, onChange, names = {} }) {
  return (
    <div className="bill-filters nx-tabs2">
      {tabs.map((t) => (
        <button key={t} type="button" aria-pressed={value === t} className={value === t ? "tab on" : "tab"} onClick={() => onChange(t)}>{names[t] || t}</button>
      ))}
    </div>
  );
}
