import { useState } from "react";
import { API_BASE, saveSession } from "./services/session";

export default function Login() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const r = await fetch(`${API_BASE}/api/auth/login`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, password }) });
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || "Login failed");
      if (!data.user.companies.length) throw new Error("Your account has no company access yet. Ask an admin.");
      saveSession({ token: data.access_token, user: data.user, companyId: data.user.companies[0].company_id });
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", background: "#f4f6fa" }}>
      <form onSubmit={submit} className="form-card" style={{ width: 360, display: "grid", gap: 12 }}>
        <h2 style={{ margin: 0 }}>Amaavigo Finance</h2>
        <p style={{ margin: 0, color: "#667085", fontSize: 13 }}>Sign in to continue</p>
        {error && <div className="error-message">{error}</div>}
        <input type="email" placeholder="Email" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus />
        <input type="password" placeholder="Password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        <button type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </div>
  );
}
