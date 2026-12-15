import { clearSession, currentCompany, getSession, saveSession } from "./services/session";

export default function SessionBar() {
  const s = getSession();
  const c = currentCompany();
  if (!s) return null;
  return (
    <div style={{ position: "fixed", bottom: 12, right: 16, zIndex: 50, display: "flex", gap: 8, alignItems: "center", background: "#fff",
                  border: "1px solid #e5eaf2", borderRadius: 10, padding: "6px 10px", fontSize: 12, boxShadow: "0 2px 8px rgba(16,24,40,.06)" }}>
      <select value={s.companyId} onChange={(e) => { saveSession({ ...s, companyId: Number(e.target.value) }); window.location.reload(); }}>
        {s.user.companies.map((co) => <option key={co.company_id} value={co.company_id}>{co.name}</option>)}
      </select>
      <span title={c?.roles.join(", ")}>{s.user.full_name} · {c?.roles.join(", ")}</span>
      <button type="button" onClick={clearSession}>Sign out</button>
    </div>
  );
}
