import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { call, get, patch, post, put } from "../finance/api";
import { DOC_TYPES, Step } from "../finance/Clients";
import { Badge, Msg, Table, Tabs, inr, useAction, useLoad } from "../finance/ui";
import { fileUrl, hasRole } from "../services/session";
import { Empty, Title } from "./bits";
import { niceDate } from "./words";

const canEdit = () => hasRole("ACCOUNTS", "SALES", "FINANCE_REVIEWER", "APPROVER");

export function ClientList() {
  const list = useLoad(() => get("/api/clients/"));
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const rows = (list.data || []).filter((c) => `${c.legal_name} ${c.trade_name || ""} ${c.client_code} ${c.tax_profile?.gstin || ""}`.toLowerCase().includes(q.toLowerCase()));
  return (
    <>
      <Title title="Clients">{canEdit() && <Link className="button-like primary" to="/sales/clients/new">Add client</Link>}</Title><Msg error={list.error} />
      {list.data && !list.data.length ? <Empty title="No clients yet"><p>Add the first one to start making invoices.</p></Empty> : (
        <section className="table-card"><input className="nx-filter" type="search" aria-label="Filter clients" placeholder="Filter by name, code or GSTIN" value={q} onChange={(e) => setQ(e.target.value)} />
          <Table rows={rows} empty="None found" columns={[{ label: "Name", render: (c) => <Link to={`/sales/clients/${c.id}`}><strong>{c.legal_name}</strong></Link> }, { label: "Code", key: "client_code" }, { label: "GSTIN", render: (c) => c.tax_profile?.gstin || "-" }, { label: "Billing email", render: (c) => c.billing_profile?.billing_email || "-" },
            { label: "Status", render: (c) => (c.status === "ACTIVE" ? <Badge value="ACTIVE" /> : <span className="status-badge pending">Setup not finished</span>) }, { label: "", render: (c) => <button type="button" onClick={() => navigate(`/sales/clients/${c.id}`)}>Open</button> }]} /></section>)}
    </>
  );
}

const BASIC = ["legal_name", "client_code", "country", "gstin", "billing_email", "billing_address", "city", "postal_code", "payment_terms_days"];
const MORE = ["trade_name", "pan", "place_of_supply", "billing_phone", "accounts_email", "service_address", "state", "currency", "invoice_frequency", "contract_reference", "export_classification"];
const LABEL = { legal_name: "Legal name", client_code: "Short code", country: "Country", gstin: "GSTIN", billing_email: "Billing email", billing_address: "Billing address", city: "City", postal_code: "PIN code", payment_terms_days: "Days to pay",
  trade_name: "Trade name", pan: "PAN", place_of_supply: "State code, if there is no GSTIN", billing_phone: "Billing phone", accounts_email: "Accounts email", service_address: "Service address", state: "State", currency: "Currency", invoice_frequency: "Usually billed", contract_reference: "Contract reference", export_classification: "Export status" };
const pickFrom = (c) => { const all = { ...c.billing_profile, ...c.tax_profile, ...c.credit_terms, ...c }; return Object.fromEntries([...BASIC, ...MORE].map((k) => [k, all[k] ?? ""])); };
const codeFrom = (name) => name.toUpperCase().replace(/[^A-Z0-9 ]/g, "").split(/\s+/).filter(Boolean).slice(0, 3).join("").slice(0, 12);

export function ClientForm() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [f, setF] = useState(id ? null : { ...Object.fromEntries([...BASIC, ...MORE].map((k) => [k, ""])), country: "India", payment_terms_days: 30, currency: "INR", invoice_frequency: "Monthly" });
  const [codeTouched, setTouched] = useState(false);
  const [more, setMore] = useState(false);
  const act = useAction();
  useEffect(() => { id && get(`/api/clients/${id}`).then((c) => setF(pickFrom(c))).catch((e) => act.setMsg({ ok: "", err: e.message })); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [id]);
  if (!f) return <Msg msg={act.msg} />;
  const abroad = f.country && !["india", "in"].includes(f.country.trim().toLowerCase());
  const set = (k, v) => setF((x) => ({ ...x, [k]: v, ...(k === "legal_name" && !id && !codeTouched ? { client_code: codeFrom(v) } : {}) }));
  const field = (k, p = {}) => <label key={k} className={`nx-field${p.long ? " long" : ""}`}>{LABEL[k]}<input value={f[k]} onChange={(e) => { if (k === "client_code") setTouched(true); set(k, e.target.value); }} {...{ ...p, long: undefined, hint: undefined }} />{p.hint && <small>{p.hint}</small>}</label>;
  const save = (e) => { e.preventDefault(); act.run(async () => {
    const body = Object.fromEntries(Object.entries(f).map(([k, v]) => [k, typeof v === "string" ? v.trim() || null : v]));
    ["gstin", "pan", "currency"].forEach((k) => { body[k] = body[k]?.toUpperCase() || null; });
    body.payment_terms_days = Number(f.payment_terms_days) || 0;
    body.currency ||= "INR";
    body.country ||= "India";
    if (id) delete body.client_code;
    const r = id ? await patch(`/api/clients/${id}`, body) : await post("/api/clients/", body);
    navigate(`/sales/clients/${id || r.id}`);
  }); };
  return (
    <>
      <Title title={id ? "Edit client" : "Add a client"} /><Msg msg={act.msg} />
      <form className="nx-card nx-form" onSubmit={save}>
        <div className="nx-two">{field("legal_name", { required: true, autoFocus: true })}{field("client_code", { required: true, disabled: !!id, hint: "Used in lists and search" })}{field("country", { required: true })}{!abroad && field("gstin", { hint: "Decides which GST applies" })}
          {field("billing_email", { type: "email", hint: "Needed before you can send invoices" })}{field("payment_terms_days", { type: "number", min: 0 })}{field("billing_address", { long: true })}{field("city")}{field("postal_code")}</div>
        {abroad && <label className="nx-field">Export status<select value={f.export_classification} onChange={(e) => set("export_classification", e.target.value)}><option value="">Not checked yet</option><option value="EXPORT_OF_SERVICE">Export of service, confirmed by the CA</option></select><small>A foreign client is not an export by default. Your CA must confirm it before you can invoice.</small></label>}
        <button type="button" className="link" aria-expanded={more} onClick={() => setMore(!more)}>{more ? "Fewer details" : "More details: PAN, trade name, phone, currency"}</button>
        {more && <div className="nx-two">{field("trade_name")}{field("pan")}{!abroad && field("place_of_supply", { hint: "For example 27 for Maharashtra" })}{field("billing_phone")}{field("accounts_email", { type: "email" })}{field("state")}{field("currency", { maxLength: 3 })}{field("contract_reference")}
          <label className="nx-field">{LABEL.invoice_frequency}<select value={f.invoice_frequency} onChange={(e) => set("invoice_frequency", e.target.value)}>{["Monthly", "Weekly", "Quarterly", "Annually", "Milestone"].map((o) => <option key={o}>{o}</option>)}</select></label>{field("service_address", { long: true })}</div>}
        <div className="nx-row"><button type="submit" className="primary" disabled={act.busy}>{id ? "Save" : "Save and continue"}</button><button type="button" onClick={() => navigate(-1)}>Cancel</button></div>
      </form>
    </>
  );
}

function Setup({ client, act }) {
  const [docType, setDocType] = useState(DOC_TYPES[0]);
  const [ledger, setLedger] = useState(client.tally_mapping?.tally_party_ledger || client.legal_name);
  const base = `/api/clients/${client.id}`;
  const docs = client.documents || [];
  const email = !!client.billing_profile?.billing_email, verified = docs.some((d) => d.verification_status === "VERIFIED"), credit = client.credit_terms?.approval_status === "APPROVED", fin = !!client.finance_approved_at, mapped = client.tally_mapping?.mapping_status === "MAPPED";
  const reviewer = hasRole("FINANCE_REVIEWER", "APPROVER"), mapper = hasRole("ACCOUNTS", "FINANCE_REVIEWER");
  const upload = (file) => act.run(() => { const form = new FormData(); form.append("file", file); return call("POST", `${base}/documents`, undefined, { query: { document_type: docType }, form }); }, "Document uploaded");
  const setDoc = (d, s) => act.run(() => call("PATCH", `${base}/documents/${d.id}?verification_status=${s}`), "Saved");
  const left = [email, verified, credit, fin, mapped].filter((x) => !x).length;
  return (
    <section className="nx-card"><h2>{left ? `Setup: ${left} step${left > 1 ? "s" : ""} left` : "Setup is finished"}</h2>
      <Step done={email} title="Billing email">{email ? client.billing_profile.billing_email : <Link to={`/sales/clients/${client.id}/edit`}>Add it in the client details</Link>}</Step>
      <Step done={verified} title="One checked document, such as PAN or GST certificate">
        {docs.length > 0 && <Table rows={docs} columns={[{ label: "Type", key: "document_type" }, { label: "File", render: (d) => <a href={fileUrl(`${base}/documents/${d.id}/file`)} target="_blank" rel="noreferrer">{d.original_filename}</a> }, { label: "Status", render: (d) => <Badge value={d.verification_status === "VERIFIED" ? "VERIFIED" : d.verification_status} /> },
          { label: "", render: (d) => canEdit() && d.verification_status !== "VERIFIED" && <div className="bill-actions"><button type="button" className="primary" onClick={() => setDoc(d, "VERIFIED")}>I checked it</button>{d.verification_status !== "REJECTED" && <button type="button" onClick={() => setDoc(d, "REJECTED")}>Not valid</button>}</div> }]} />}
        {canEdit() && <div className="nx-row"><label className="nx-field">Document type<select value={docType} onChange={(e) => setDocType(e.target.value)}>{DOC_TYPES.map((t) => <option key={t}>{t}</option>)}</select></label><label className="button-like">Upload file<input type="file" accept=".pdf,.png,.jpg,.jpeg,.doc,.docx,.xls,.xlsx" onChange={(e) => { e.target.files?.[0] && upload(e.target.files[0]); e.target.value = ""; }} /></label></div>}
      </Step>
      <Step done={credit} title={`Payment terms: ${client.credit_terms?.payment_terms_days ?? 30} days`}>{!credit && (reviewer ? <button type="button" disabled={act.busy} onClick={() => act.run(() => post(`${base}/approve-credit`), "Terms approved")}>Approve terms</button> : <p>Waiting for a finance reviewer or approver.</p>)}</Step>
      <Step done={fin} title="Finance approval">{fin ? `Approved by ${client.finance_approved_by}` : !(email && verified && credit) ? <p>Finish the steps above first.</p> : reviewer ? <button type="button" disabled={act.busy} onClick={() => act.run(() => post(`${base}/approve-finance`), "Client approved")}>Approve client</button> : <p>Waiting for a finance reviewer or approver.</p>}</Step>
      <Step done={mapped} title="Name in Tally">{mapped && !mapper ? client.tally_mapping.tally_party_ledger : mapper ? <div className="nx-row"><label className="nx-field">Ledger name, exactly as in Tally<input value={ledger} onChange={(e) => setLedger(e.target.value)} /><small>Not using Tally? Keep the client’s name.</small></label><button type="button" disabled={!ledger.trim() || act.busy} onClick={() => act.run(() => put(`${base}/tally-mapping`, { tally_party_ledger: ledger.trim() }), "Saved")}>Save</button></div> : <p>Waiting for the accounts team.</p>}</Step>
    </section>
  );
}

export function ClientPage() {
  const { id } = useParams();
  const c = useLoad(() => get(`/api/clients/${id}`), [id]);
  const inv = useLoad(() => get("/api/tax-invoices", { client_id: id }), [id]);
  const ars = useLoad(() => get("/api/receivables/invoices"));
  const act = useAction(() => c.reload());
  const [tab, setTab] = useState(null);
  const x = c.data;
  if (!x) return <Msg error={c.error} />;
  const ar = Object.fromEntries((ars.data || []).filter((a) => a.client_id === x.id).map((a) => [a.id, a]));
  const open = Object.values(ar).filter((a) => Number(a.outstanding_amount) > 0);
  const owed = open.reduce((m, a) => ({ ...m, [a.currency]: (m[a.currency] || 0) + Number(a.outstanding_amount) }), {});
  const active = x.status === "ACTIVE", show = tab || (active ? "Invoices" : "Setup"), d = pickFrom(x);
  return (
    <>
      <Title over={`Client ${x.client_code}`} title={x.legal_name} sub={active ? (open.length ? `Owes you ${Object.entries(owed).map(([k, v]) => inr(v, k)).join(" and ")}` : "Owes you nothing") : "Setup not finished. You can prepare drafts, but not send them for approval yet"}>
        {canEdit() && <Link className="button-like" to={`/sales/clients/${id}/edit`}>Edit</Link>}{hasRole("ACCOUNTS", "SALES", "FINANCE_REVIEWER") && <Link className="button-like primary" to="/sales/invoices/new">New invoice</Link>}</Title>
      <Msg msg={act.msg} />
      <Tabs tabs={["Invoices", "Setup", "Details"]} value={show} onChange={setTab} />
      {show === "Setup" && <Setup key={x.tally_mapping?.tally_party_ledger || "new"} client={x} act={act} />}
      {show === "Details" && <section className="nx-card"><dl className="nx-facts">{[...BASIC, ...MORE].filter((k) => d[k] !== "" && d[k] != null).map((k) => <div key={k} className={k.includes("address") ? "long" : ""}><dt>{LABEL[k]}</dt><dd>{k === "export_classification" ? "Export of service, confirmed" : d[k]}</dd></div>)}</dl></section>}
      {show === "Invoices" && <section className="table-card"><Table rows={inv.data} empty="No invoices yet" columns={[{ label: "Number", render: (r) => <Link to={`/sales/invoices/${r.id}`}><strong>{r.invoice_number || "Draft"}</strong></Link> }, { label: "Date", render: (r) => niceDate(r.invoice_date) }, { label: "Total", right: true, render: (r) => inr(r.grand_total, r.currency) },
        { label: "Left to receive", right: true, render: (r) => (ar[r.ar_invoice_id] ? inr(ar[r.ar_invoice_id].outstanding_amount, r.currency) : "-") }, { label: "Status", render: (r) => <Badge value={r.status === "ISSUED" && ar[r.ar_invoice_id] ? ar[r.ar_invoice_id].status : r.status} /> }]} /></section>}
    </>
  );
}
