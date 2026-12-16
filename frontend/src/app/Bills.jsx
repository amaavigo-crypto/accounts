import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { call, del, get, patch, post } from "../finance/api";
import InvoiceInbox from "../finance/InvoiceInbox";
import { Badge, Msg, Table, Tabs, inr, today, useAction, useLoad } from "../finance/ui";
import { fileUrl, hasRole } from "../services/session";
import { ask } from "./ask";
import { Empty, History, Steps, Sum, Title } from "./bits";
import { niceDate } from "./words";

const num = (v) => Number(String(v ?? "").replace(/,/g, "")) || 0;
const writer = () => hasRole("ACCOUNTS", "FINANCE_REVIEWER", "APPROVER");

function stateOf(b, waiting) {
  if (b.payment_status === "CANCELLED") return "CANCELLED";
  if (waiting?.has(b.id)) return "PENDING_APPROVAL";
  if (!b.journal_id) return "DRAFT";
  return b.payment_status;
}

export function BillList() {
  const list = useLoad(() => get("/api/payables/bills"));
  const reqs = useLoad(() => get("/api/payables-posting", { status: "PENDING_APPROVAL" }));
  const navigate = useNavigate();
  const [tab, setTab] = useState("All");
  const [q, setQ] = useState("");
  const waiting = new Set((reqs.data || []).map((r) => r.vendor_bill_id));
  const rows = (list.data || []).map((b) => ({ ...b, state: stateOf(b, waiting) }));
  const F = { All: () => true, "To check": (r) => r.state === "DRAFT", "Waiting for approval": (r) => r.state === "PENDING_APPROVAL", "To pay": (r) => r.journal_id && Number(r.outstanding) > 0 && r.state !== "CANCELLED", Paid: (r) => r.state === "PAID" };
  const shown = rows.filter(F[tab]).filter((r) => `${r.vendor} ${r.bill_number}`.toLowerCase().includes(q.toLowerCase()));
  return (
    <>
      <Title title="Bills">{writer() && <><Link className="button-like" to="/purchases/bills/new">Enter by hand</Link><Link className="button-like primary" to="/purchases/upload">Upload a bill</Link></>}</Title>
      <Msg error={list.error} />
      {list.data && !rows.length ? <Empty title="No bills yet"><p>Upload a PDF or a photo. The details are filled in for you.</p></Empty> : <>
        <Tabs tabs={Object.keys(F)} value={tab} onChange={setTab} names={Object.fromEntries(Object.keys(F).map((k) => [k, `${k} (${rows.filter(F[k]).length})`]))} />
        <section className="table-card">
          <input className="nx-filter" type="search" aria-label="Filter bills" placeholder="Filter by vendor or bill number" value={q} onChange={(e) => setQ(e.target.value)} />
          <Table rows={shown} empty="None here" columns={[
            { label: "Vendor", render: (r) => <Link to={`/purchases/bills/${r.id}`}><strong>{r.vendor}</strong></Link> }, { label: "Bill", key: "bill_number" }, { label: "Date", render: (r) => niceDate(r.bill_date) }, { label: "Pay by", render: (r) => niceDate(r.due_date) },
            { label: "Total", right: true, render: (r) => inr(r.total_amount) }, { label: "Left to pay", right: true, render: (r) => inr(r.outstanding) }, { label: "Status", render: (r) => (r.state === "DRAFT" ? <span className="status-badge pending">To check</span> : <Badge value={r.state} />) },
            { label: "", render: (r) => <button type="button" onClick={() => navigate(`/purchases/bills/${r.id}`)}>Open</button> }]} />
        </section></>}
    </>
  );
}

export const Upload = () => <><Title title="Upload bills" sub="PDFs or photos. Check what was read, then save the bill." /><InvoiceInbox /></>;

export function BillForm() {
  const { id } = useParams();
  const navigate = useNavigate();
  const vendors = useLoad(() => get("/api/vendors/"));
  const [f, setF] = useState(id ? null : { vendor_id: "", bill_number: "", bill_date: today(), due_date: "", description: "", subtotal: "", tax_amount: "" });
  const act = useAction();
  useEffect(() => { id && get(`/api/payables/bills/${id}`).then((b) => setF({ vendor_id: b.vendor_id, bill_number: b.bill_number, bill_date: b.bill_date, due_date: b.due_date, description: b.description || "", subtotal: String(Number(b.subtotal)), tax_amount: String(Number(b.tax_amount || 0)) })).catch((e) => act.setMsg({ ok: "", err: e.message })); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [id]);
  if (!f) return <Msg msg={act.msg} />;
  const input = (k, label, p = {}) => <label className="nx-field">{label}<input value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} {...p} /></label>;
  const addVendor = async () => {
    const x = await ask({ title: "Add a vendor", ok: "Add", fields: [{ name: "name", label: "Vendor name", required: true }, { name: "gstin", label: "GSTIN (optional)" }] });
    x && act.run(async () => { const v = await post("/api/vendors/", { name: x.name, gstin: x.gstin.trim().toUpperCase() || null }); await vendors.reload(); setF((o) => ({ ...o, vendor_id: v.id })); }, "Vendor added");
  };
  const save = (e) => { e.preventDefault(); act.run(async () => {
    const body = { ...f, vendor_id: Number(f.vendor_id), subtotal: String(num(f.subtotal)), tax_amount: String(num(f.tax_amount)), description: f.description || null };
    const r = id ? await patch(`/api/payables/bills/${id}`, body) : await post("/api/payables/bills", body);
    navigate(`/purchases/bills/${id || r.bill_id}`);
  }); };
  return (
    <>
      <Title title={id ? "Edit bill" : "Enter a bill"} /><Msg msg={act.msg} error={vendors.error} />
      <form className="nx-card nx-form narrow" onSubmit={save}>
        <label className="nx-field">Vendor<select required value={f.vendor_id} onChange={(e) => setF({ ...f, vendor_id: e.target.value })}><option value="">Select</option>{vendors.data?.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</select></label>
        <button type="button" className="link" onClick={addVendor}>Add a new vendor</button>
        {input("bill_number", "Bill number", { required: true })}
        <div className="nx-two">{input("bill_date", "Bill date", { type: "date", required: true })}{input("due_date", "Pay by", { type: "date", required: true, min: f.bill_date })}{input("subtotal", "Amount before GST", { inputMode: "decimal", required: true })}{input("tax_amount", "GST on the bill", { inputMode: "decimal" })}</div>
        {input("description", "What was it for? (optional)")}
        <Sum rows={[["Bill total", inr(num(f.subtotal) + num(f.tax_amount)), true]]} />
        <div className="nx-row"><button type="submit" className="primary" disabled={act.busy}>Save and continue</button><button type="button" onClick={() => navigate(-1)}>Cancel</button></div>
      </form>
    </>
  );
}

function BookForm({ bill, flow, accounts, onDone }) {
  const s = flow.suggestion;
  const n = (v) => (Number(v) ? String(Number(v)) : "");
  const [f, setF] = useState({ expense_account_id: s.expense_account_id || "", cost_centre: s.cost_centre || "", cgst: n(s.cgst), sgst: n(s.sgst), igst: n(s.igst), tdsOn: Number(s.tds_amount) > 0, tds_amount: n(s.tds_amount), tds_section: s.tds_section || "" });
  const [more, setMore] = useState(!s.gst_source);
  const act = useAction();
  const set = (p) => setF((x) => ({ ...x, ...p }));
  const list = accounts.filter((a) => ["EXPENSE", "ASSET"].includes(a.account_type) && !a.system_role && !a.is_bank && a.is_active);
  const tds = f.tdsOn ? num(f.tds_amount) : 0, split = num(f.cgst) + num(f.sgst) + num(f.igst), tax = Number(bill.tax_amount);
  const off = Math.abs(split - tax) > 0.004;
  const send = (e) => { e.preventDefault(); act.run(async () => {
    await post(`/api/payables-posting/bills/${bill.id}`, { expense_account_id: Number(f.expense_account_id), cost_centre: f.cost_centre || null, cgst: String(num(f.cgst)), sgst: String(num(f.sgst)), igst: String(num(f.igst)), tds_amount: String(tds), tds_section: tds ? f.tds_section : null });
    onDone("Sent for approval");
  }); };
  return (
    <form className="nx-card nx-form" onSubmit={send}>
      <h2>Check these details</h2><Msg msg={act.msg} />
      <label className="nx-field">What was it for?<select required value={f.expense_account_id} onChange={(e) => set({ expense_account_id: e.target.value })}><option value="">Select</option>{list.map((a) => <option key={a.id} value={a.id}>{a.name}{a.account_type === "ASSET" ? " (something you own)" : ""}</option>)}</select>
        {s.from_bill && Number(f.expense_account_id) === s.expense_account_id && <small>Same as this vendor’s last bill, {s.from_bill}</small>}</label>
      <label className="nx-check"><input type="checkbox" checked={f.tdsOn} onChange={(e) => set({ tdsOn: e.target.checked })} /><span><strong>Hold back TDS</strong>{Number(s.tds_amount) > 0 && <small>{Number(s.tds_rate)}%, as on bill {s.from_bill}. Ask your CA if you are not sure.</small>}</span></label>
      {f.tdsOn && <div className="nx-two"><label className="nx-field">TDS amount<input inputMode="decimal" required value={f.tds_amount} onChange={(e) => set({ tds_amount: e.target.value })} /></label><label className="nx-field">TDS section<input required placeholder="For example 194J" value={f.tds_section} onChange={(e) => set({ tds_section: e.target.value })} /></label></div>}
      <button type="button" className="link" aria-expanded={more} onClick={() => setMore(!more)}>{more ? "Hide GST split" : `GST: ${num(f.igst) ? "IGST" : tax ? "CGST + SGST" : "none"}. Change split or cost centre`}</button>
      {more && <div className="nx-two">{["cgst", "sgst", "igst"].map((k) => <label key={k} className="nx-field">{k.toUpperCase()}<input inputMode="decimal" value={f[k]} onChange={(e) => set({ [k]: e.target.value })} /></label>)}<label className="nx-field">Cost centre<input value={f.cost_centre} onChange={(e) => set({ cost_centre: e.target.value })} /></label></div>}
      {off && <p className="nx-note">{split ? `The split adds up to ${inr(split)} but the bill has ${inr(tax)} of GST.` : `Enter how the ${inr(tax)} of GST is split. It is printed on the bill.`}</p>}
      <Sum rows={[["Bill total", inr(bill.total_amount)], tds > 0 && ["TDS you pay to the government", inr(tds)], ["You pay the vendor", inr(Number(bill.total_amount) - tds), true]]} />
      <button type="submit" className="primary" disabled={act.busy || off || !f.expense_account_id}>Looks right, send for approval</button>
    </form>
  );
}

function PayForm({ bill, banks, onDone }) {
  const [f, setF] = useState({ amount: String(Number(bill.outstanding)), payment_date: today(), bank_account_id: "", reference: "", payment_method: "Bank Transfer" });
  const act = useAction();
  const set = (p) => setF((x) => ({ ...x, ...p }));
  const bank = f.bank_account_id || banks[0]?.id;
  return (
    <form className="nx-card nx-form" onSubmit={(e) => { e.preventDefault(); act.run(async () => { await post(`/api/payables-posting/bills/${bill.id}/pay`, { ...f, amount: String(num(f.amount)), bank_account_id: Number(bank), reference: f.reference || null }); onDone("Payment recorded and sent for approval"); }); }}>
      <h2>Record the payment</h2><p>Pay from your bank first, then enter it here. This app does not move money.</p><Msg msg={act.msg} />
      <div className="nx-two"><label className="nx-field">Amount paid<input inputMode="decimal" required value={f.amount} onChange={(e) => set({ amount: e.target.value })} /></label><label className="nx-field">Date<input type="date" required value={f.payment_date} onChange={(e) => set({ payment_date: e.target.value })} /></label>
        <label className="nx-field">Bank reference (UTR)<input value={f.reference} onChange={(e) => set({ reference: e.target.value })} /></label><label className="nx-field">Paid by<select value={f.payment_method} onChange={(e) => set({ payment_method: e.target.value })}>{["Bank Transfer", "UPI", "Cheque", "Cash", "Card"].map((m) => <option key={m}>{m}</option>)}</select></label>
        {banks.length > 1 && <label className="nx-field">From account<select value={bank} onChange={(e) => set({ bank_account_id: e.target.value })}>{banks.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></label>}</div>
      <button type="submit" className="primary" disabled={act.busy || !bank || num(f.amount) <= 0}>Save payment</button>
    </form>
  );
}

function Document({ doc }) {
  const [page, setPage] = useState(1);
  if (!doc) return null;
  return (
    <section className="nx-card nx-doc"><div className="nx-between"><h2>Uploaded bill</h2>{doc.pages > 1 && <div className="nx-row"><button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button><span>{page} of {doc.pages}</span><button type="button" disabled={page >= doc.pages} onClick={() => setPage(page + 1)}>Next</button></div>}</div>
      <img src={fileUrl(`/api/invoice-processing/${doc.id}/pages/${page}/image`)} alt={`Page ${page} of ${doc.filename}`} /></section>
  );
}

export function BillPage() {
  const { id } = useParams();
  const bill = useLoad(() => get(`/api/payables/bills/${id}`), [id]);
  const flow = useLoad(() => get(`/api/payables-posting/bills/${id}/workflow`), [id]);
  const accounts = useLoad(() => get("/api/foundation/accounts"));
  const [stamp, setStamp] = useState(0);
  const act = useAction(async () => { await Promise.all([bill.reload(), flow.reload()]); setStamp((n) => n + 1); });
  const b = bill.data, w = flow.data;
  if (!b || !w || !accounts.data) return <Msg error={bill.error || flow.error || accounts.error} />;
  const banks = accounts.data.filter((a) => a.is_bank && a.is_active);
  const pending = w.requests.find((r) => r.status === "PENDING_APPROVAL");
  const cancelled = b.status === "CANCELLED", left = Number(b.outstanding);
  const preparer = hasRole("ACCOUNTS", "FINANCE_REVIEWER");
  const inBooks = b.payments.filter((p) => p.journal_id);
  const loose = b.payments.filter((p) => !p.journal_id && !w.requests.some((r) => r.vendor_payment_id === p.id && r.status === "PENDING_APPROVAL"));
  const paid = b.journal_id && left <= 0 && inBooks.length === b.payments.length;
  const at = cancelled ? -1 : paid ? 3 : b.journal_id ? 2 : pending ? 1 : 0;
  const status = cancelled ? "Cancelled" : pending ? (pending.kind === "PAYMENT" ? "Payment waiting for approval" : "Waiting for approval") : paid ? "Paid" : b.journal_id ? `Approved. Pay by ${niceDate(b.due_date)}` : "Check the details, then send it for approval";
  const done = (text) => act.run(async () => {}, text);
  const decide = async (ok) => {
    if (ok && pending.own && !(await ask({ title: "You prepared this too", text: `You are the only approver here, so you can approve it yourself. Check once more: ${b.vendor}, ${inr(pending.amount)}. It will be marked as self-approved.`, ok: "Yes, approve" }))) return;
    if (!ok && !(await ask({ title: "Send this back?", text: pending.kind === "PAYMENT" ? "The payment stays on the bill until someone sends it again or removes it." : "The bill goes back to whoever prepared it.", ok: "Send back" }))) return;
    act.run(() => post(`/api/payables-posting/${pending.id}/${ok ? "approve" : "reject"}`), ok ? "Approved" : "Sent back");
  };
  const cancel = async () => { if (await ask({ title: `Cancel bill ${b.bill_number}?`, ok: "Cancel bill", danger: true })) act.run(() => call("PATCH", `/api/payables/bills/${id}/cancel`), "Bill cancelled"); };
  const resend = async (p) => {
    const r = banks.length > 1 ? await ask({ title: "Paid from which account?", ok: "Send for approval", fields: [{ name: "bank", label: "Bank account", type: "select", required: true, value: banks[0].id, options: banks.map((x) => ({ value: x.id, label: x.name })) }] }) : { bank: banks[0]?.id };
    r && act.run(() => post(`/api/payables-posting/payments/${p.id}`, { bank_account_id: Number(r.bank) }), "Sent for approval");
  };
  const remove = async (p) => { if (await ask({ title: "Remove this payment?", text: `${inr(p.amount)} on ${niceDate(p.payment_date)} will be due again.`, ok: "Remove", danger: true })) act.run(() => del(`/api/payables-posting/payments/${p.id}`), "Payment removed"); };
  const booked = w.requests.find((r) => r.kind === "BILL" && ["POSTED", "PENDING_APPROVAL"].includes(r.status));
  return (
    <>
      <Title over={`Bill ${b.bill_number}`} title={`${b.vendor}, ${inr(b.total_amount)}`} sub={status}>
        {at === 0 && writer() && !b.payments.length && <button type="button" onClick={cancel}>Cancel bill</button>}{at === 0 && writer() && <Link className="button-like" to={`/purchases/bills/${id}/edit`}>Edit</Link>}
        {pending && hasRole("APPROVER", "FINANCE_REVIEWER") && <button type="button" disabled={act.busy} onClick={() => decide(false)}>Send back</button>}
        {pending?.can_approve && <button type="button" className="primary" disabled={act.busy} onClick={() => decide(true)}>{pending.kind === "PAYMENT" ? "Approve payment" : "Approve"}</button>}
      </Title>
      {at >= 0 && <Steps names={["Check details", "Waiting for approval", "Ready to pay", "Paid"]} at={at} />}
      <Msg msg={act.msg} />
      {pending && !pending.can_approve && <p className="nx-note">{pending.own ? "You prepared this, so someone else must approve it." : "An approver will check it. It also shows on their Home."}</p>}
      <div className="nx-split">
        <div className="nx-stack">
          <Document doc={w.document} />
          <section className="nx-card"><h2>Bill</h2>
            <dl className="nx-facts"><div><dt>Bill date</dt><dd>{niceDate(b.bill_date)}</dd></div><div><dt>Pay by</dt><dd>{niceDate(b.due_date)}</dd></div>{b.description && <div className="long"><dt>For</dt><dd>{b.description}</dd></div>}</dl>
            <Sum rows={[["Before GST", inr(b.subtotal)], ["GST", inr(b.tax_amount)], Number(b.tds_amount) > 0 && ["TDS held back", inr(b.tds_amount)], Number(b.paid_amount) > 0 && ["Paid", inr(b.paid_amount)], ["Left to pay", inr(left), true]]} /></section>
        </div>
        <div className="nx-stack">
          {at === 0 && preparer && <BookForm key={stamp} bill={b} flow={w} accounts={accounts.data} onDone={done} />}
          {booked && <section className="nx-card"><h2>How it is booked</h2><dl className="nx-facts"><div><dt>For</dt><dd>{accounts.data.find((a) => a.id === booked.expense_account_id)?.name}</dd></div><div><dt>GST</dt><dd>{Number(booked.igst) ? `IGST ${inr(booked.igst)}` : Number(booked.cgst) ? `CGST ${inr(booked.cgst)}, SGST ${inr(booked.sgst)}` : "None"}</dd></div>{Number(booked.tds_amount) > 0 && <div><dt>TDS {booked.tds_section}</dt><dd>{inr(booked.tds_amount)}</dd></div>}{booked.cost_centre && <div><dt>Cost centre</dt><dd>{booked.cost_centre}</dd></div>}</dl></section>}
          {at === 2 && left > 0 && !pending && preparer && <PayForm key={`p${stamp}`} bill={b} banks={banks} onDone={done} />}
          {b.payments.length > 0 && <section className="nx-card"><h2>Payments</h2><Table rows={b.payments} columns={[{ label: "Date", render: (p) => niceDate(p.payment_date) }, { label: "Reference", key: "reference" }, { label: "Amount", right: true, render: (p) => inr(p.amount) },
            { label: "Status", render: (p) => (p.journal_id ? <Badge value="PAID" /> : loose.includes(p) ? <span className="status-badge overdue">Not in the books</span> : <Badge value="PENDING_APPROVAL" />) },
            { label: "", render: (p) => loose.includes(p) && preparer && <div className="bill-actions">{b.journal_id && <button type="button" onClick={() => resend(p)}>Send again</button>}<button type="button" onClick={() => remove(p)}>Remove</button></div> }]} /></section>}
          <History type="vendor_bill" id={id} stamp={stamp} />
        </div>
      </div>
    </>
  );
}

export function Vendors() {
  const list = useLoad(() => get("/api/vendors/"));
  const act = useAction(() => list.reload());
  const [q, setQ] = useState("");
  const edit = async (v) => {
    const x = await ask({ title: v ? `Edit ${v.name}` : "Add a vendor", fields: [
      { name: "name", label: "Name", required: true, value: v?.name }, { name: "email", label: "Email", type: "email", value: v?.email || "" }, { name: "phone", label: "Phone", value: v?.phone || "" },
      { name: "gstin", label: "GSTIN", value: v?.gstin || "", hint: "Used to split GST and to check your GST credit" }, { name: "pan", label: "PAN", value: v?.pan || "", pattern: "[A-Za-z]{5}[0-9]{4}[A-Za-z]", hint: "Without it, TDS is deducted at a higher rate" },
      { name: "state_code", label: "State code, if there is no GSTIN", value: v?.state_code || "", pattern: "[0-9]{2}", hint: "For example 27 for Maharashtra" }, { name: "tally_ledger_name", label: "Ledger name in Tally, if different", value: v?.tally_ledger_name || "" }] });
    if (!x) return;
    const body = Object.fromEntries(Object.entries(x).map(([k, val]) => [k, String(val).trim() || null]));
    ["gstin", "pan"].forEach((k) => { body[k] = body[k]?.toUpperCase() || null; });
    act.run(() => (v ? patch(`/api/vendors/${v.id}`, body) : post("/api/vendors/", body)), "Vendor saved");
  };
  const rows = (list.data || []).filter((v) => `${v.name} ${v.gstin || ""}`.toLowerCase().includes(q.toLowerCase()));
  return (
    <>
      <Title title="Vendors">{writer() && <button type="button" className="primary" onClick={() => edit(null)}>Add vendor</button>}</Title><Msg msg={act.msg} error={list.error} />
      <section className="table-card"><input className="nx-filter" type="search" aria-label="Filter vendors" placeholder="Filter by name or GSTIN" value={q} onChange={(e) => setQ(e.target.value)} />
        <Table rows={rows} empty="No vendors yet" columns={[{ label: "Name", render: (v) => <strong>{v.name}</strong> }, { label: "GSTIN", key: "gstin" }, { label: "PAN", render: (v) => v.pan || "Missing" }, { label: "Email", key: "email" }, { label: "Phone", key: "phone" }, { label: "", render: (v) => writer() && <button type="button" onClick={() => edit(v)}>Edit</button> }]} /></section>
    </>
  );
}
