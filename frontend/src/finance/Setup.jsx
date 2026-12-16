import { useEffect, useState } from "react";
import { del, get, patch, post, put } from "./api";
import { ask } from "../app/ask";
import { word } from "../app/words";
import { Badge, Card, Field, Grid, Msg, Table, Tabs, useAction, useLoad } from "./ui";
import { hasRole } from "../services/session";

const dayBefore = (d) => { const x = new Date(`${d}T00:00:00Z`); x.setUTCDate(x.getUTCDate() - 1); return x.toISOString().slice(0, 10); };
const MISSING = { "company.code": "Short code for invoice numbers", "company.legal_name": "Legal name", "company.entity_type": "Type of company", "company.gstin": "GSTIN", "company.pan": "PAN",
  "company.state_code": "GST state code", "company.tally_company_name": "Company name in Tally", bank_account: "A bank account, in Chart of accounts", financial_period: "A financial year, in Periods",
  "approved_tax_rules (CA sign-off)": "GST rates approved by your CA, in Tax rules", service_items: "At least one service you sell, in Services" };
const plainMissing = (list) => {
  const roles = list.filter((m) => m.startsWith("account_role."));
  return [...(roles.length ? ["Standard accounts. Use the button above to create them"] : []), ...list.filter((m) => !m.startsWith("account_role.")).map((m) => MISSING[m] || m.replace(/^tally_ledger_name on (\d+) account\(s\)$/, "$1 accounts not linked to Tally, in Chart of accounts"))];
};
const ROLES = ["ADMIN", "SALES", "ACCOUNTS", "FINANCE_REVIEWER", "APPROVER", "CA", "AUDITOR"];

export function Setup() {
  const [tab, setTab] = useState("Company");
  return (
    <>
      <Tabs tabs={["Company", "Chart of accounts", "Tax rules", "Services", "Approval matrix", "Periods", "Users"]} value={tab} onChange={setTab} />
      {tab === "Company" && <CompanySetup />}
      {tab === "Chart of accounts" && <Accounts />}
      {tab === "Tax rules" && <TaxRules />}
      {tab === "Services" && <Services />}
      {tab === "Approval matrix" && <ApprovalRules />}
      {tab === "Periods" && <Periods />}
      {tab === "Users" && <Users />}
    </>
  );
}

function CompanySetup() {
  const company = useLoad(() => get("/api/foundation/company"));
  const ready = useLoad(() => get("/api/foundation/readiness"));
  const [form, setForm] = useState(null);
  const act = useAction(async () => { await company.reload(); await ready.reload(); });
  useEffect(() => { if (company.data) setForm(company.data); }, [company.data]);
  if (!form) return <Msg error={company.error} />;
  const f = (k, label, type = "text") => (
    <Field label={label}>
      {type === "bool" ? <input type="checkbox" checked={!!form[k]} onChange={(e) => setForm({ ...form, [k]: e.target.checked })} />
        : <input type={type} value={form[k] ?? ""} onChange={(e) => setForm({ ...form, [k]: e.target.value || null })} />}
    </Field>
  );
  const save = () => {
    const keys = ["name", "code", "legal_name", "entity_type", "gstin", "pan", "tan", "cin_llpin", "state_code", "registered_address", "city", "pincode", "einvoice_applicable", "lut_number", "lut_valid_from", "lut_valid_to", "tally_company_name"];
    act.run(() => patch("/api/foundation/company", Object.fromEntries(keys.map((k) => [k, form[k]]))), "Company saved");
  };
  return (
    <>
      <Msg msg={act.msg} />
      <Card title={ready.data?.ready ? "Ready to transact" : "Setup checklist"} actions={hasRole("ADMIN") && <button onClick={() => act.run(() => post("/api/foundation/setup-defaults"), "Defaults created: chart of accounts, current FY, DRAFT GST rules")}>Create the standard accounts</button>}>
        {ready.data?.missing?.length ? <ul>{plainMissing(ready.data.missing).map((m) => <li key={m}>{m}</li>)}</ul> : <p>All set.</p>}
      </Card>
      <section className="form-card">
        <h3>Company details</h3>
        <Grid cols={3}>
          {f("name", "Display name")}{f("code", "Short code (AMA / PUR)")}{f("legal_name", "Legal name")}
          <Field label="Entity type"><select value={form.entity_type || ""} onChange={(e) => setForm({ ...form, entity_type: e.target.value || null })}><option value="">Select</option><option>LLP</option><option value="PVT_LTD">Pvt Ltd</option><option>OTHER</option></select></Field>
          {f("city", "City (needed for e-invoice)")}{f("pincode", "PIN code (6 digits)")}{f("gstin", "GSTIN")}{f("state_code", "GST state code (27 = Maharashtra)")}{f("pan", "PAN")}{f("tan", "TAN")}{f("cin_llpin", "CIN / LLPIN")}
          {f("registered_address", "Registered address")}{f("tally_company_name", "Exact company name in TallyPrime")}{f("einvoice_applicable", "E-invoicing applies", "bool")}
          {f("lut_number", "LUT ARN")}{f("lut_valid_from", "LUT valid from", "date")}{f("lut_valid_to", "LUT valid to", "date")}
        </Grid>
        {hasRole("ADMIN") && <button className="primary" onClick={save} disabled={act.busy}>Save</button>}
      </section>
      <section className="form-card">
        <h3>Solo approval</h3>
        <p>Normally a second person approves every entry. If only one person here can approve, switch this on so they can approve their own entries. Each one is marked as self-approved, for your CA to review. It stops working by itself when a second approver joins.</p>
        <label className="nx-check"><input type="checkbox" checked={!!company.data.solo_approval} disabled={!hasRole("ADMIN") || act.busy} onChange={(e) => act.run(() => patch("/api/foundation/company", { solo_approval: e.target.checked }), "Saved")} /><span>Let the only approver approve their own entries</span></label>
      </section>
    </>
  );
}

function Accounts() {
  const list = useLoad(() => get("/api/foundation/accounts"));
  const act = useAction(() => list.reload());
  const [form, setForm] = useState({ code: "", name: "", account_type: "EXPENSE", group_name: "", is_bank: false, tally_ledger_name: "" });
  const can = hasRole("ADMIN", "FINANCE_REVIEWER");
  return (
    <>
      <Msg msg={act.msg} error={list.error} />
      {can && (
        <section className="form-card">
          <Grid cols={6}>
            <Field label="Code"><input value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} /></Field>
            <Field label="Name"><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
            <Field label="Type"><select value={form.account_type} onChange={(e) => setForm({ ...form, account_type: e.target.value })}>{["ASSET", "LIABILITY", "EQUITY", "INCOME", "EXPENSE"].map((t) => <option key={t}>{t}</option>)}</select></Field>
            <Field label="Tally group"><input value={form.group_name} onChange={(e) => setForm({ ...form, group_name: e.target.value })} /></Field>
            <Field label="Tally ledger name"><input value={form.tally_ledger_name} onChange={(e) => setForm({ ...form, tally_ledger_name: e.target.value })} /></Field>
            <Field label="Bank account"><input type="checkbox" checked={form.is_bank} onChange={(e) => setForm({ ...form, is_bank: e.target.checked })} /></Field>
          </Grid>
          <button onClick={() => act.run(() => post("/api/foundation/accounts", { ...form, group_name: form.group_name || null, tally_ledger_name: form.tally_ledger_name || null }), "Account added")}>Add account</button>
        </section>
      )}
      <Card title="Chart of accounts">
        <Table rows={list.data} columns={[{ label: "Code", key: "code" }, { label: "Name", key: "name" }, { label: "Type", render: (r) => word(r.account_type) }, { label: "Group", key: "group_name" },
          { label: "System role", key: "system_role" }, { label: "Bank", render: (r) => (r.is_bank ? "Yes" : "") },
          { label: "Tally ledger", render: (r) => r.tally_ledger_name || <Badge value="UNMAPPED" /> },
          { label: "", render: (r) => can && <div className="bill-actions">
            <button onClick={async () => { const x = await ask({ title: `Link ${r.name} to Tally`, fields: [{ name: "v", label: "Ledger name, exactly as in Tally", value: r.tally_ledger_name || r.name }] }); x && act.run(() => patch(`/api/foundation/accounts/${r.id}`, { tally_ledger_name: x.v || null }), "Link saved"); }}>Link to Tally</button>
            {!r.system_role && <button onClick={() => act.run(() => patch(`/api/foundation/accounts/${r.id}`, { is_active: !r.is_active }), "Updated")}>{r.is_active ? "Deactivate" : "Activate"}</button>}
          </div> }]} />
      </Card>
    </>
  );
}

function TaxRules() {
  const list = useLoad(() => get("/api/foundation/tax-rules"));
  const act = useAction(() => list.reload());
  const [form, setForm] = useState({ tax_type: "GST", code: "", description: "", rate: "", effective_from: "", legal_reference: "", source_url: "" });
  return (
    <>
      <Msg msg={act.msg} error={list.error} />
      {hasRole("CA", "FINANCE_REVIEWER") && (
        <section className="form-card">
          <Grid cols={4}>
            <Field label="Type"><select value={form.tax_type} onChange={(e) => setForm({ ...form, tax_type: e.target.value })}><option>GST</option><option>TDS</option><option>TCS</option></select></Field>
            <Field label="Code"><input value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} /></Field>
            <Field label="Rate %"><input value={form.rate} onChange={(e) => setForm({ ...form, rate: e.target.value })} /></Field>
            <Field label="Effective from"><input type="date" value={form.effective_from} onChange={(e) => setForm({ ...form, effective_from: e.target.value })} /></Field>
            <Field label="Description"><input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></Field>
            <Field label="Legal reference"><input value={form.legal_reference} onChange={(e) => setForm({ ...form, legal_reference: e.target.value })} /></Field>
            <Field label="Source URL"><input value={form.source_url} onChange={(e) => setForm({ ...form, source_url: e.target.value })} /></Field>
          </Grid>
          <button onClick={() => act.run(() => post("/api/foundation/tax-rules", form), "Rule drafted — a different CA user must approve")}>Draft rule</button>
        </section>
      )}
      <Card title="Tax rules (only APPROVED rules are used)">
        <Table rows={list.data} columns={[{ label: "Code", key: "code" }, { label: "Type", key: "tax_type" }, { label: "Rate", key: "rate" }, { label: "From", key: "effective_from" },
          { label: "To", key: "effective_to" }, { label: "v", key: "version" }, { label: "Status", render: (r) => <Badge value={r.status} /> }, { label: "Approved by", key: "approved_by" },
          { label: "", render: (r) => hasRole("CA") && <div className="bill-actions">
            {r.status === "DRAFT" && <button onClick={() => act.run(() => post(`/api/foundation/tax-rules/${r.id}/approve`), "Approved")}>Approve</button>}
            {r.status === "APPROVED" && !r.effective_to && <button onClick={async () => { const x = await ask({ title: `Stop using ${r.code}`, fields: [{ name: "d", label: "Last day it applies", type: "date", required: true }] }); x && act.run(() => post(`/api/foundation/tax-rules/${r.id}/retire?effective_to=${x.d}`), "Saved"); }}>Retire</button>}
          </div> }]} />
      </Card>
    </>
  );
}

function Services() {
  const list = useLoad(() => get("/api/foundation/services"));
  const accounts = useLoad(() => get("/api/foundation/accounts"));
  const act = useAction(() => list.reload());
  const [form, setForm] = useState({ code: "", name: "", sac: "", gst_rule_code: "GST18", revenue_account_id: "", default_rate: "" });
  const income = (accounts.data || []).filter((a) => a.account_type === "INCOME" && !a.system_role);
  return (
    <>
      <Msg msg={act.msg} error={list.error} />
      {hasRole("ADMIN", "FINANCE_REVIEWER") && (
        <section className="form-card">
          <Grid cols={6}>
            <Field label="Code"><input value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} /></Field>
            <Field label="Name"><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
            <Field label="SAC"><input value={form.sac} onChange={(e) => setForm({ ...form, sac: e.target.value })} /></Field>
            <Field label="GST rule code"><input value={form.gst_rule_code} onChange={(e) => setForm({ ...form, gst_rule_code: e.target.value })} /></Field>
            <Field label="Standard rate (optional)"><input value={form.default_rate} onChange={(e) => setForm({ ...form, default_rate: e.target.value })} placeholder="pre-fills invoices" /></Field>
            <Field label="Revenue account"><select value={form.revenue_account_id} onChange={(e) => setForm({ ...form, revenue_account_id: e.target.value })}><option value="">Select</option>{income.map((a) => <option key={a.id} value={a.id}>{a.code} {a.name}</option>)}</select></Field>
          </Grid>
          <button onClick={() => act.run(() => post("/api/foundation/services", { ...form, revenue_account_id: Number(form.revenue_account_id), default_rate: form.default_rate || null }), "Service added")}>Add service</button>
        </section>
      )}
      <Card title="Services (SAC + GST + revenue ledger)">
        <Table rows={list.data} columns={[{ label: "Code", key: "code" }, { label: "Name", key: "name" }, { label: "SAC", key: "sac" }, { label: "GST rule", key: "gst_rule_code" }, { label: "Standard rate", right: true, render: (r) => (r.default_rate != null ? Number(r.default_rate).toLocaleString("en-IN") : "-") },
          { label: "Revenue account", render: (r) => accounts.data?.find((a) => a.id === r.revenue_account_id)?.name }, { label: "Active", render: (r) => (r.is_active ? "Yes" : "No") },
          ...(hasRole("ADMIN", "FINANCE_REVIEWER") ? [{ label: "", render: (r) => <button onClick={async () => { const x = await ask({ title: `Usual price for ${r.name}`, fields: [{ name: "v", label: "Price before GST", type: "number", value: r.default_rate ?? "", hint: "Leave empty to remove it" }] }); x && act.run(() => patch(`/api/foundation/services/${r.id}`, { default_rate: x.v === "" ? null : x.v }), "Price saved"); }}>Set rate</button> }] : [])]} />
      </Card>
    </>
  );
}

function ApprovalRules() {
  const list = useLoad(() => get("/api/foundation/approval-rules"));
  const act = useAction(() => list.reload());
  const [form, setForm] = useState({ txn_type: "TAX_INVOICE", role: "APPROVER", max_amount: "" });
  return (
    <>
      <Msg msg={act.msg} error={list.error} />
      <p style={{ fontSize: 13 }}>No rule for a transaction type = any APPROVER may approve. With rules, the approver needs a listed role whose limit covers the amount. The maker can never approve their own item.</p>
      {hasRole("ADMIN") && (
        <section className="form-card">
          <Grid cols={4}>
            <Field label="Transaction"><select value={form.txn_type} onChange={(e) => setForm({ ...form, txn_type: e.target.value })}>{["TAX_INVOICE", "CREDIT_NOTE", "RECEIPT", "JOURNAL", "VENDOR_BILL", "VENDOR_PAYMENT", "ADVANCE_APPLICATION"].map((t) => <option key={t}>{t}</option>)}</select></Field>
            <Field label="Role"><select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select></Field>
            <Field label="Max amount (blank = unlimited)"><input value={form.max_amount} onChange={(e) => setForm({ ...form, max_amount: e.target.value })} /></Field>
            <Field label=" "><button onClick={() => act.run(() => post("/api/foundation/approval-rules", { ...form, max_amount: form.max_amount || null }), "Rule added")}>Add</button></Field>
          </Grid>
        </section>
      )}
      <Card title="Approval matrix">
        <Table rows={list.data} columns={[{ label: "Transaction", render: (r) => word(r.txn_type) }, { label: "Role", render: (r) => word(r.role) }, { label: "Up to", render: (r) => r.max_amount ?? "Unlimited" },
          { label: "", render: (r) => hasRole("ADMIN") && <button onClick={() => act.run(() => del(`/api/foundation/approval-rules/${r.id}`), "Removed")}>Remove</button> }]} />
      </Card>
    </>
  );
}

function Periods() {
  const list = useLoad(() => get("/api/foundation/periods"));
  const act = useAction(() => list.reload());
  return (
    <>
      <Msg msg={act.msg} error={list.error} />
      <Card title="Financial years & period locks" actions={hasRole("ADMIN") && <button onClick={async () => { const n = new Date().getFullYear(); const x = await ask({ title: "Add a financial year", ok: "Add", fields: [{ name: "y", label: "Year", type: "select", required: true, options: [n - 2, n - 1, n, n + 1].map((y) => ({ value: y, label: `April ${y} to March ${y + 1}` })) }] }); x && act.run(() => post("/api/foundation/periods", { start_year: Number(x.y) }), "Year added"); }}>+ Financial year</button>}>
        <Table rows={list.data} columns={[{ label: "FY", key: "fy_code" }, { label: "From", key: "start_date" }, { label: "To", key: "end_date" },
          { label: "Locked until", key: "locked_until" }, { label: "Status", render: (r) => <Badge value={r.status} /> }, { label: "By", key: "locked_by" },
          { label: "", render: (r) => <div className="bill-actions">
            {hasRole("FINANCE_REVIEWER", "APPROVER") && <button onClick={async () => { const x = await ask({ title: "Lock past entries", text: "Nothing dated on or before this day can be added or changed.", ok: "Lock", fields: [{ name: "d", label: "Lock up to", type: "date", required: true }] }); x && act.run(() => post(`/api/foundation/periods/${r.id}/lock`, { locked_until: x.d }), "Locked"); }}>Lock</button>}
            {hasRole("ADMIN") && r.locked_until && <button onClick={async () => { const x = await ask({ title: "Reopen past entries", ok: "Reopen", fields: [{ name: "d", label: "Keep locked up to", type: "date", hint: "Leave empty to reopen the whole year" }] }); x && act.run(() => post(`/api/foundation/periods/${r.id}/unlock`, { locked_until: x.d || dayBefore(r.start_date) }), "Reopened"); }}>Unlock</button>}
          </div> }]} />
      </Card>
    </>
  );
}

function Users() {
  const list = useLoad(() => (hasRole("ADMIN") ? get("/api/auth/users") : Promise.resolve([])));
  const act = useAction(() => list.reload());
  const [form, setForm] = useState({ email: "", full_name: "", password: "", roles: ["ACCOUNTS"] });
  if (!hasRole("ADMIN")) return <p>Only ADMIN can manage users.</p>;
  const toggle = (roles, r) => (roles.includes(r) ? roles.filter((x) => x !== r) : [...roles, r]);
  return (
    <>
      <Msg msg={act.msg} error={list.error} />
      <section className="form-card">
        <Grid cols={3}>
          <Field label="Email"><input value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
          <Field label="Full name"><input value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></Field>
          <Field label="Temporary password (min 10)"><input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></Field>
        </Grid>
        <div className="bill-filters" style={{ marginBottom: 12 }}>{ROLES.map((r) => <label key={r} style={{ fontSize: 12 }}><input type="checkbox" checked={form.roles.includes(r)} onChange={() => setForm({ ...form, roles: toggle(form.roles, r) })} /> {word(r)}</label>)}</div>
        <button onClick={() => act.run(() => post("/api/auth/users", form), "User added to this company")}>Add user</button>
        <p style={{ fontSize: 12, color: "#667085" }}>Existing users (same email) just get roles in this company.</p>
      </section>
      <Card title="Users with access to this company">
        <Table rows={list.data} columns={[{ label: "Email", key: "email" }, { label: "Name", key: "full_name" }, { label: "Roles", render: (r) => r.roles.map(word).join(", ") },
          { label: "Active", render: (r) => (r.is_active ? "Yes" : "No") },
          { label: "", render: (r) => <div className="bill-actions">
            <button onClick={async () => { const x = await ask({ title: `What can ${r.full_name} do?`, fields: [{ name: "roles", label: "Roles", type: "checks", value: r.roles, options: ROLES.map((v) => ({ value: v, label: word(v) })) }] }); x && act.run(() => put(`/api/auth/users/${r.id}/roles`, { roles: x.roles }), "Roles saved"); }}>Roles</button>
            {r.is_active && <button onClick={() => act.run(() => post(`/api/auth/users/${r.id}/deactivate`), "Deactivated")}>Deactivate</button>}
          </div> }]} />
      </Card>
    </>
  );
}
