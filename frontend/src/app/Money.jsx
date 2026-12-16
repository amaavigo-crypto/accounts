import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { call, get, post, put } from "../finance/api";
import { Badge, Msg, Table, Tabs, inr, today, uid, useAction, useLoad } from "../finance/ui";
import { hasRole } from "../services/session";
import { ask, askReason } from "./ask";
import { Empty, Title } from "./bits";
import { niceDate, word } from "./words";

const num = (v) => Number(String(v ?? "").replace(/,/g, "")) || 0;
const r2 = (n) => Math.round(n * 100) / 100;

// Puts the money on the oldest invoices first.
function spread(total, invoices) {
  let left = r2(total);
  const out = {};
  for (const i of invoices) {
    const x = r2(Math.min(left, Number(i.outstanding_amount)));
    if (x <= 0) break;
    out[i.id] = String(x);
    left = r2(left - x);
  }
  return out;
}

function ReceiptForm({ clients, banks, onDone, onClose }) {
  const ars = useLoad(() => get("/api/receivables/invoices"));
  const [f, setF] = useState({ client_id: "", receipt_date: today(), bank: "", ref: "", amount: "", tds: "", section: "", charges: "", more: false, alloc: null, key: uid("RCPT") });
  const act = useAction();
  const set = (p) => setF((x) => ({ ...x, ...p }));
  const open = (ars.data || []).filter((i) => i.client_id === Number(f.client_id) && Number(i.outstanding_amount) > 0 && i.currency === "INR").sort((a, b) => a.due_date.localeCompare(b.due_date));
  const gross = r2(num(f.amount) + num(f.tds) + num(f.charges));
  const alloc = f.alloc || spread(gross, open);
  const used = r2(Object.values(alloc).reduce((a, v) => a + num(v), 0));
  const bank = f.bank || banks[0]?.id;
  const save = (e) => { e.preventDefault(); act.run(async () => {
    await post("/api/receipts", { client_id: Number(f.client_id), receipt_date: f.receipt_date, bank_account_id: Number(bank), bank_reference: f.ref, amount_received: String(num(f.amount)), tds_amount: String(num(f.tds)), tds_section: num(f.tds) ? f.section : null, bank_charges: String(num(f.charges)), idempotency_key: f.key,
      allocations: Object.entries(alloc).filter(([, v]) => num(v) > 0).map(([id, v]) => ({ ar_invoice_id: Number(id), amount: String(num(v)) })) });
    onDone();
  }); };
  return (
    <form className="nx-card nx-form" onSubmit={save}>
      <h2>Money received</h2><Msg msg={act.msg} error={ars.error} />
      <div className="nx-two"><label className="nx-field">Client<select required value={f.client_id} onChange={(e) => set({ client_id: e.target.value, alloc: null })}><option value="">Select</option>{clients.map((c) => <option key={c.id} value={c.id}>{c.legal_name}</option>)}</select></label>
        <label className="nx-field">Amount in your bank<input inputMode="decimal" required value={f.amount} onChange={(e) => set({ amount: e.target.value, alloc: null })} /></label>
        <label className="nx-field">Date<input type="date" required value={f.receipt_date} onChange={(e) => set({ receipt_date: e.target.value })} /></label><label className="nx-field">Bank reference (UTR)<input required minLength={3} value={f.ref} onChange={(e) => set({ ref: e.target.value })} /></label>
        {banks.length > 1 && <label className="nx-field">Bank account<select value={bank} onChange={(e) => set({ bank: e.target.value })}>{banks.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></label>}</div>
      <button type="button" className="link" aria-expanded={f.more} onClick={() => set({ more: !f.more })}>{f.more ? "Hide TDS and bank charges" : "The client held back TDS, or the bank cut charges"}</button>
      {f.more && <div className="nx-two"><label className="nx-field">TDS held back<input inputMode="decimal" value={f.tds} onChange={(e) => set({ tds: e.target.value, alloc: null })} /></label><label className="nx-field">TDS section<input placeholder="For example 194J" required={num(f.tds) > 0} value={f.section} onChange={(e) => set({ section: e.target.value })} /></label><label className="nx-field">Bank charges<input inputMode="decimal" value={f.charges} onChange={(e) => set({ charges: e.target.value, alloc: null })} /></label></div>}
      {f.client_id && open.length > 0 && <div><h3>Which invoices is it for?</h3><p>Filled from the oldest invoice. Change it if the client said otherwise.</p>
        <Table rows={open} columns={[{ label: "Invoice", key: "invoice_number" }, { label: "Pay by", render: (i) => niceDate(i.due_date) }, { label: "Unpaid", right: true, render: (i) => inr(i.outstanding_amount) }, { label: "Use", render: (i) => <input inputMode="decimal" aria-label={`Amount for ${i.invoice_number}`} value={alloc[i.id] || ""} onChange={(e) => set({ alloc: { ...alloc, [i.id]: e.target.value } })} /> }]} /></div>}
      {f.client_id && ars.data && !open.length && <p className="nx-note">This client has no unpaid invoice. The money is kept as an advance.</p>}
      {gross > 0 && <p>{used > gross ? `You used ${inr(used - gross)} more than was received.` : used < gross ? `${inr(gross - used)} is kept as an advance from this client.` : "All of it goes to invoices."}</p>}
      <div className="nx-row"><button type="submit" className="primary" disabled={act.busy || num(f.amount) <= 0 || used > gross || !bank}>Save</button><button type="button" onClick={onClose}>Cancel</button></div>
    </form>
  );
}

export function Received() {
  const list = useLoad(() => get("/api/receipts"));
  const adv = useLoad(() => get("/api/receipts/advances"));
  const clients = useLoad(() => get("/api/clients/"));
  const accounts = useLoad(() => get("/api/foundation/accounts"));
  const co = useLoad(() => get("/api/foundation/company"));
  const [params, setParams] = useSearchParams();
  const creating = params.get("new") === "1";
  const act = useAction(async () => { await Promise.all([list.reload(), adv.reload()]); });
  const name = (id) => clients.data?.find((c) => c.id === id)?.legal_name || "-";
  const banks = (accounts.data || []).filter((a) => a.is_bank && a.is_active);
  const maker = hasRole("ACCOUNTS", "FINANCE_REVIEWER");
  const applyAdvance = async (a) => {
    const open = (await get("/api/receivables/invoices")).filter((i) => i.client_id === a.client_id && Number(i.outstanding_amount) > 0 && i.currency === "INR");
    if (!open.length) return act.setMsg({ ok: "", err: "This client has no unpaid invoice to use the advance on." });
    const r = await ask({ title: "Use this advance", text: `${inr(a.available)} from ${name(a.client_id)}`, ok: "Use advance", fields: [{ name: "inv", label: "On which invoice?", type: "select", required: true, value: open[0].id, options: open.map((i) => ({ value: i.id, label: `${i.invoice_number}, ${inr(i.outstanding_amount)} unpaid` })) },
      { name: "amount", label: "Amount", type: "number", required: true, value: Math.min(Number(a.available), Number(open[0].outstanding_amount)) }] });
    r && act.run(() => post(`/api/receipts/${a.receipt_id}/apply-advance`, { ar_invoice_id: Number(r.inv), amount: r.amount, application_date: today(), idempotency_key: uid("ADV") }), "Advance used");
  };
  const approve = async (r) => {
    if (co.data?.solo_approval && !(await ask({ title: "Approve this receipt?", text: `${name(r.client_id)}, ${inr(r.gross_amount)}, reference ${r.bank_reference}. If you entered it yourself, it is marked as self-approved.`, ok: "Approve" }))) return;
    act.run(() => post(`/api/receipts/${r.id}/approve`), "Approved and added to your books");
  };
  return (
    <>
      <Title title="Money received">{maker && !creating && <button type="button" className="primary" onClick={() => setParams({ new: "1" })}>Record money received</button>}</Title>
      <Msg msg={act.msg} error={list.error} />
      {creating && maker && clients.data && accounts.data && <ReceiptForm clients={clients.data} banks={banks} onClose={() => setParams({})} onDone={() => { setParams({}); act.run(async () => {}, "Saved and sent for approval"); }} />}
      {adv.data?.length > 0 && <section className="nx-card"><h2>Advances you hold</h2><Table rowKey="receipt_id" rows={adv.data} columns={[{ label: "Client", render: (r) => name(r.client_id) }, { label: "Received", render: (r) => niceDate(r.receipt_date) }, { label: "Left to use", right: true, render: (r) => inr(r.available) }, { label: "", render: (r) => hasRole("APPROVER") && <button type="button" onClick={() => applyAdvance(r)}>Use on an invoice</button> }]} /></section>}
      {list.data && !list.data.length && !creating ? <Empty title="Nothing received yet"><p>You can also record a payment from the invoice itself.</p></Empty> : <section className="table-card"><Table rows={list.data} columns={[
        { label: "Client", render: (r) => <strong>{name(r.client_id)}</strong> }, { label: "Date", render: (r) => niceDate(r.receipt_date) }, { label: "Reference", key: "bank_reference" }, { label: "In bank", right: true, render: (r) => inr(r.amount_received) }, { label: "TDS", right: true, render: (r) => inr(r.tds_amount) }, { label: "Advance", right: true, render: (r) => inr(r.advance_amount) },
        { label: "Status", render: (r) => <Badge value={r.status} /> }, { label: "", render: (r) => r.status === "PENDING_APPROVAL" && <div className="bill-actions">{hasRole("APPROVER", "FINANCE_REVIEWER") && <button type="button" onClick={async () => { if (await ask({ title: "Refuse this receipt?", text: "It is not added to your books. Enter it again if it was wrong.", ok: "Refuse", danger: true })) act.run(() => post(`/api/receipts/${r.id}/reject`), "Refused"); }}>Refuse</button>}{hasRole("APPROVER") && <button type="button" className="primary" onClick={() => approve(r)}>Approve</button>}</div> }]} /></section>}
    </>
  );
}

const BUCKETS = [["Not due yet", -Infinity, 0], ["1–30 days late", 1, 30], ["31–60", 31, 60], ["61–90", 61, 90], ["Over 90", 91, Infinity]];

export function Owed() {
  const list = useLoad(() => get("/api/receivables/invoices"));
  const rem = useLoad(() => get("/api/receivables/reminders"));
  const inv = useLoad(() => get("/api/tax-invoices"));
  const act = useAction(() => rem.reload());
  const [tab, setTab] = useState("Not paid");
  const all = list.data || [];
  const open = all.filter((i) => Number(i.outstanding_amount) > 0 && i.status !== "CANCELLED").sort((a, b) => a.due_date.localeCompare(b.due_date));
  const inrOpen = open.filter((i) => i.currency === "INR");
  const numberOf = (id) => all.find((i) => i.id === id);
  const page = (id) => inv.data?.find((t) => t.ar_invoice_id === id)?.id;
  const reminders = (rem.data || []).filter((r) => ["DRAFT", "NEEDS_EMAIL", "APPROVED", "SEND_FAILED"].includes(r.status));
  const past = (rem.data || []).filter((r) => !reminders.includes(r));
  const base = "/api/receivables/reminders";
  const edit = async (r) => { const x = await ask({ title: "Edit reminder", fields: [{ name: "recipient_email", label: "To", type: "email", required: true, value: r.recipient_email || "" }, { name: "subject", label: "Subject", required: true, value: r.subject }, { name: "message", label: "Message", type: "textarea", rows: 9, required: true, value: r.message }] }); x && act.run(() => put(`${base}/${r.id}`, x), "Reminder saved"); };
  const send = async (r) => {
    if (!(await ask({ title: "Send this reminder?", text: `An email goes to ${r.recipient_email} about ${numberOf(r.invoice_id)?.invoice_number || "this invoice"}.`, ok: "Send email" }))) return;
    act.run(async () => { if (r.status === "DRAFT") await post(`${base}/${r.id}/approve`); await post(`${base}/${r.id}/send`); }, "Reminder sent");
  };
  const skip = async (r) => { const reason = await askReason("Why skip this reminder?", "Skip"); reason && act.run(() => call("POST", `${base}/${r.id}/reject`, undefined, { query: { reason } }), "Skipped"); };
  return (
    <>
      <Title title="Owed to you" sub={inrOpen.length ? `${inr(inrOpen.reduce((a, i) => a + Number(i.outstanding_amount), 0))} from ${new Set(inrOpen.map((i) => i.client_id)).size} client${new Set(inrOpen.map((i) => i.client_id)).size > 1 ? "s" : ""}` : ""} />
      <Msg msg={act.msg} error={list.error || rem.error} />
      {inrOpen.length > 0 && <div className="nx-figures five">{BUCKETS.map(([n, lo, hi]) => <div key={n}><span>{n}</span><strong>{inr(inrOpen.filter((i) => i.days_overdue >= Math.max(lo, 0) && i.days_overdue <= hi).reduce((a, i) => a + Number(i.outstanding_amount), 0))}</strong></div>)}</div>}
      <Tabs tabs={["Not paid", "Reminders", "All"]} value={tab} onChange={setTab} names={{ "Not paid": `Not paid (${open.length})`, Reminders: `Reminders (${reminders.length})` }} />
      {tab !== "Reminders" && <section className="table-card"><Table rows={tab === "All" ? all : open} empty={tab === "All" ? "No issued invoices yet" : "Nobody owes you money"} columns={[{ label: "Client", render: (i) => <strong>{i.client_name}</strong> }, { label: "Invoice", render: (i) => (page(i.id) ? <Link to={`/sales/invoices/${page(i.id)}`}>{i.invoice_number}</Link> : i.invoice_number) }, { label: "Pay by", render: (i) => niceDate(i.due_date) },
        { label: "Total", right: true, render: (i) => inr(i.invoice_amount, i.currency) }, { label: "Unpaid", right: true, render: (i) => inr(i.outstanding_amount, i.currency) }, { label: "Status", render: (i) => <><Badge value={i.status} />{i.days_overdue > 0 && <small> {i.days_overdue} days</small>}</> }]} /></section>}
      {tab === "Reminders" && <>
        <div className="nx-row">{hasRole("ACCOUNTS", "SALES", "FINANCE_REVIEWER", "APPROVER") ? <button type="button" disabled={act.busy} onClick={() => act.run(() => post(`${base}/generate`), "Reminders are up to date. Nothing was emailed.")}>Look for new reminders</button> : null}<p className="nx-muted">Drafts are also made every morning. Nothing is emailed until you press Send.</p></div>
        {!reminders.length && <Empty title="No reminders to check" />}
        {reminders.map((r) => <article key={r.id} className="nx-card nx-mail"><div className="nx-between wrap"><div><strong>{numberOf(r.invoice_id)?.client_name}, {numberOf(r.invoice_id)?.invoice_number}</strong><span>To {r.recipient_email || "(email missing)"}. {word(r.reminder_stage)}</span></div><Badge value={r.status} /></div>
          <details><summary>{r.subject}</summary><p className="pre">{r.message}</p></details>{r.send_error && <p className="error-message">{r.send_error}</p>}
          <div className="nx-row">{["DRAFT", "NEEDS_EMAIL"].includes(r.status) && <><button type="button" onClick={() => skip(r)}>Skip</button><button type="button" onClick={() => edit(r)}>Edit</button></>}{["DRAFT", "APPROVED"].includes(r.status) && r.recipient_email && <button type="button" className="primary" disabled={act.busy} onClick={() => send(r)}>Send</button>}</div></article>)}
        {past.length > 0 && <section className="table-card"><h2>Earlier reminders</h2><Table rows={past} columns={[{ label: "Client", render: (r) => numberOf(r.invoice_id)?.client_name }, { label: "Invoice", render: (r) => numberOf(r.invoice_id)?.invoice_number }, { label: "Type", render: (r) => word(r.reminder_stage) }, { label: "Status", render: (r) => (r.status === "REJECTED" ? "Skipped" : word(r.status)) }, { label: "", render: (r) => r.status === "REJECTED" && <button type="button" onClick={() => edit(r)}>Edit and reuse</button> }]} /></section>}
      </>}
    </>
  );
}
