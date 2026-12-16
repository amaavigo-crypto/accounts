import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { get, del, post, put } from "../finance/api";
import { Badge, Field, Msg, Table, Tabs, inr, today, uid, useAction, useLoad } from "../finance/ui";
import { currentCompany, fileUrl, hasRole } from "../services/session";
import { ask, askIrn, askIrnCancel, askReason } from "./ask";
import { Empty, History, Steps, Sum, Title, draftStore } from "./bits";
import { niceDate, word } from "./words";

const canMake = () => hasRole("ACCOUNTS", "SALES", "FINANCE_REVIEWER");
const num = (v) => Number(String(v ?? "").replace(/,/g, "")) || 0;
// One status for the whole life of an invoice: the document's own, then what has been paid.
const invoiceStatus = (inv, ar) => (inv.status === "ISSUED" && ar ? ar.status : inv.status);

export function InvoiceList() {
  const list = useLoad(() => get("/api/tax-invoices"));
  const ars = useLoad(() => get("/api/receivables/invoices"));
  const navigate = useNavigate();
  const [tab, setTab] = useState("All");
  const ar = Object.fromEntries((ars.data || []).map((a) => [a.id, a]));
  const rows = (list.data || []).map((i) => ({ ...i, state: invoiceStatus(i, ar[i.ar_invoice_id]), left: ar[i.ar_invoice_id]?.outstanding_amount }));
  const FILTER = { All: () => true, Drafts: (r) => r.state === "DRAFT", "In progress": (r) => ["PENDING_APPROVAL", "APPROVED"].includes(r.state), "Not paid": (r) => ["ISSUED", "OPEN", "PARTIALLY_PAID", "OVERDUE"].includes(r.state), Paid: (r) => r.state === "PAID" };
  const shown = rows.filter(FILTER[tab]);
  return (
    <>
      <Title title="Invoices">{canMake() && <Link className="button-like primary" to="/sales/invoices/new">New invoice</Link>}</Title>
      <Msg error={list.error} />
      {list.data && !rows.length ? <Empty title="No invoices yet"><p>Make your first one. It takes about a minute.</p></Empty> : <>
        <Tabs tabs={Object.keys(FILTER)} value={tab} onChange={setTab} names={Object.fromEntries(Object.keys(FILTER).map((k) => [k, `${k} (${rows.filter(FILTER[k]).length})`]))} />
        <section className="table-card">
          <Table rows={shown} empty="None here" columns={[
            { label: "Client", render: (r) => <Link to={`/sales/invoices/${r.id}`} onClick={(e) => e.stopPropagation()}><strong>{r.client_name}</strong></Link> },
            { label: "Number", render: (r) => r.invoice_number || "Given when issued" }, { label: "Date", render: (r) => niceDate(r.invoice_date) }, { label: "Pay by", render: (r) => niceDate(r.due_date) },
            { label: "Total", right: true, render: (r) => inr(r.grand_total, r.currency) }, { label: "Left to receive", right: true, render: (r) => (r.left != null ? inr(r.left, r.currency) : "-") },
            { label: "Status", render: (r) => <Badge value={r.state} /> },
            { label: "", render: (r) => <button type="button" onClick={() => navigate(`/sales/invoices/${r.id}`)}>Open</button> }]} />
        </section></>}
    </>
  );
}

const emptyLine = () => ({ service_item_id: "", description: "", quantity: "1", unit_price: "", discount: "0" });

export function InvoiceForm() {
  const { id } = useParams();
  const navigate = useNavigate();
  const me = currentCompany();
  const store = draftStore(`invoice-draft-${me?.company_id}`);
  const blank = () => ({ client_id: "", invoice_date: today(), due_date: "", currency: "INR", exchange_rate: "1", po_reference: "", notes: "", billing_event_key: `INV-${Date.now().toString(36).toUpperCase()}`, lines: [emptyLine()] });
  const [form, setForm] = useState(() => (id ? null : store.read() || blank()));
  const [restored] = useState(() => !id && !!store.read()?.client_id);
  const [more, setMore] = useState(false);
  const clients = useLoad(() => get("/api/clients/"));
  const company = useLoad(() => get("/api/foundation/company"));
  const on = form?.invoice_date || today();
  const services = useLoad(() => get("/api/foundation/services", { on }), [on]);
  const act = useAction();

  useEffect(() => {
    if (!id) return;
    get(`/api/tax-invoices/${id}`).then((i) => setForm({ client_id: i.client_id, invoice_date: i.invoice_date, due_date: i.due_date, currency: i.currency, exchange_rate: String(i.exchange_rate), po_reference: i.po_reference || "", notes: i.notes || "", billing_event_key: i.billing_event_key,
      proforma_id: i.proforma_id, lines: i.lines.map((l) => ({ service_item_id: l.service_item_id, description: l.description, quantity: String(Number(l.quantity)), unit_price: String(Number(l.unit_price)), discount: String(Number(l.discount)), cost_centre: l.cost_centre })) }))
      .catch((e) => act.setMsg({ ok: "", err: e.message }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);
  useEffect(() => { if (!id && form) store.write(form); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [form, id]);

  if (!form) return <Msg msg={act.msg} />;
  const set = (p) => setForm((f) => ({ ...f, ...p }));
  const setLine = (i, p) => setForm((f) => ({ ...f, lines: f.lines.map((l, j) => (j === i ? { ...l, ...p } : l)) }));
  const svc = (sid) => services.data?.find((s) => s.id === Number(sid));
  const pick = (i, sid) => { const s = svc(sid); setLine(i, { service_item_id: sid, description: s?.name || "", unit_price: s?.default_rate != null ? String(Number(s.default_rate)) : form.lines[i].unit_price }); };
  const client = clients.data?.find((c) => c.id === Number(form.client_id));
  const pickClient = (cid) => { const c = clients.data?.find((x) => x.id === Number(cid)); set({ client_id: cid, currency: c?.billing_profile?.currency || "INR" }); };

  // Preview only. The server decides the GST type and amounts when it saves.
  const cState = client?.tax_profile?.gstin?.slice(0, 2) || (/^\d\d/.test(client?.tax_profile?.place_of_supply || "") ? client.tax_profile.place_of_supply.slice(0, 2) : null);
  const foreign = client && !["india", "in"].includes((client.country || "India").trim().toLowerCase());
  const co = company.data;
  const lut = foreign && co?.lut_number && co.lut_valid_from <= on && on <= co.lut_valid_to;
  const same = co && cState === co.state_code;
  const rows = form.lines.map((l) => {
    const s = svc(l.service_item_id), taxable = Math.max(num(l.quantity) * num(l.unit_price) - num(l.discount), 0);
    const rate = s?.gst_rate != null ? Number(s.gst_rate) : null;
    return { l, s, taxable, rate, gst: lut ? 0 : (taxable * (rate || 0)) / 100 };
  });
  const net = rows.reduce((a, r) => a + r.taxable, 0), gst = rows.reduce((a, r) => a + r.gst, 0);
  const noRate = rows.find((r) => r.s && r.rate == null);
  const gstName = !client ? "GST" : lut ? "GST (export under LUT)" : foreign || !same ? "GST (IGST)" : "GST (CGST + SGST)";
  const why = !client ? "" : lut ? "No GST: this is an export under your LUT." : foreign ? "IGST applies: you have no valid LUT for this date." : !cState ? "Add this client’s GSTIN or state first, so the right GST can be used." : same ? "GST is split because you and the client are in the same state." : "IGST applies because the client is in another state.";
  const due = form.due_date ? niceDate(form.due_date) : client ? `${client.credit_terms?.payment_terms_days ?? 30} days after the invoice date` : "-";
  const ready = form.client_id && !noRate && form.lines.every((l) => l.service_item_id && num(l.quantity) > 0 && l.unit_price !== "") && (form.currency === "INR" || num(form.exchange_rate) > 1 || num(form.exchange_rate) < 1);

  const save = (send) => act.run(async () => {
    const body = { ...form, client_id: Number(form.client_id), due_date: form.due_date || null, exchange_rate: form.currency === "INR" ? "1" : String(num(form.exchange_rate)), po_reference: form.po_reference || null, notes: form.notes || null,
      lines: form.lines.map((l) => ({ ...l, service_item_id: Number(l.service_item_id), quantity: String(num(l.quantity)), unit_price: String(num(l.unit_price)), discount: String(num(l.discount)), description: l.description || null })) };
    const inv = id ? await put(`/api/tax-invoices/${id}`, body) : await post("/api/tax-invoices", body);
    if (!id) store.clear();
    let problem = "";
    if (send) try { await post(`/api/tax-invoices/${inv.id}/submit`); } catch (e) { problem = e.message.includes("not ACTIVE") ? "Saved as a draft. Finish setting up this client, then send it for approval." : `Saved as a draft. ${e.message}`; }
    navigate(`/sales/invoices/${inv.id}`, { state: { problem } });
  });

  if (services.data && !services.data.some((s) => s.is_active)) return <><Title title="New invoice" /><Empty title="Add a service first"><p>Invoices are made from the services you sell.</p><Link className="button-like primary" to="/settings/setup">Open company setup</Link></Empty></>;
  return (
    <>
      <Title title={id ? "Edit invoice" : "New invoice"} />
      <Msg msg={act.msg} error={clients.error || services.error} />
      {restored && <p className="nx-note">Your unfinished invoice was kept. <button type="button" className="link" onClick={() => setForm(blank())}>Start a new one</button></p>}
      <div className="nx-split">
        <form className="nx-card nx-form" onSubmit={(e) => { e.preventDefault(); ready && save(true); }}>
          <label className="nx-field">Client
            <select value={form.client_id} onChange={(e) => pickClient(e.target.value)} required><option value="">Select</option>{clients.data?.map((c) => <option key={c.id} value={c.id}>{c.legal_name}{c.status !== "ACTIVE" ? " (setup not finished)" : ""}</option>)}</select>
            <small><Link to="/sales/clients/new">Add a new client</Link></small></label>
          {form.lines.map((l, i) => (
            <fieldset key={i} className="nx-line"><legend>{form.lines.length > 1 ? `Service ${i + 1}` : "What are you billing for?"}</legend>
              <label className="nx-field">Service<select value={l.service_item_id} onChange={(e) => pick(i, e.target.value)} required><option value="">Select</option>{services.data?.filter((s) => s.is_active || s.id === Number(l.service_item_id)).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
              <div className="nx-two"><label className="nx-field">Quantity<input inputMode="decimal" value={l.quantity} onChange={(e) => setLine(i, { quantity: e.target.value })} required /></label>
                <label className="nx-field">Price, before GST<input inputMode="decimal" value={l.unit_price} onChange={(e) => setLine(i, { unit_price: e.target.value })} required /></label></div>
              {more && <div className="nx-two"><label className="nx-field">Description<input value={l.description} onChange={(e) => setLine(i, { description: e.target.value })} /></label><label className="nx-field">Discount<input inputMode="decimal" value={l.discount} onChange={(e) => setLine(i, { discount: e.target.value })} /></label></div>}
              {form.lines.length > 1 && <button type="button" className="link" onClick={() => set({ lines: form.lines.filter((_, j) => j !== i) })}>Remove</button>}
            </fieldset>))}
          <div className="nx-row"><button type="button" onClick={() => set({ lines: [...form.lines, emptyLine()] })}>Add another service</button>
            <button type="button" className="link" aria-expanded={more} onClick={() => setMore(!more)}>{more ? "Fewer options" : "More options: discount, dates, PO number"}</button></div>
          {more && <><div className="nx-two"><Field label="Invoice date"><input type="date" value={form.invoice_date} onChange={(e) => e.target.value && set({ invoice_date: e.target.value })} /></Field><Field label="Pay by"><input type="date" value={form.due_date} min={form.invoice_date} onChange={(e) => set({ due_date: e.target.value })} /></Field>
            <Field label="Client PO number"><input value={form.po_reference} onChange={(e) => set({ po_reference: e.target.value })} /></Field><Field label="Currency"><input maxLength={3} value={form.currency} onChange={(e) => set({ currency: e.target.value.toUpperCase() })} /></Field></div>
            <Field label="Note on the invoice"><input value={form.notes} onChange={(e) => set({ notes: e.target.value })} /></Field></>}
          {form.currency !== "INR" && <Field label={`Rupees for 1 ${form.currency || "unit"}`}><input inputMode="decimal" value={form.exchange_rate} onChange={(e) => set({ exchange_rate: e.target.value })} /></Field>}
          {noRate && <p className="error-message">No approved GST rate for {noRate.s.name} on this date. Your CA approves rates in Settings, Company setup.</p>}
          <div className="nx-row"><button type="submit" className="primary" disabled={!ready || act.busy}>Send for approval</button><button type="button" disabled={!ready || act.busy} onClick={() => save(false)}>Save as draft</button></div>
        </form>
        <section className="nx-paper" aria-label="Preview">
          <div className="nx-between"><strong>{co?.legal_name || co?.name}</strong><span>Draft</span></div>
          <div className="nx-between wrap"><div><span>Bill to</span><strong>{client?.legal_name || "Choose a client"}</strong>{client?.tax_profile?.gstin && <span>GSTIN {client.tax_profile.gstin}</span>}</div><div><span>Pay by</span><strong>{due}</strong></div></div>
          <ul>{rows.filter((r) => r.s).map((r, i) => <li key={i} className="nx-between"><div><strong>{r.l.description || r.s.name}</strong><span>{num(r.l.quantity)} × {inr(num(r.l.unit_price), form.currency)}{num(r.l.discount) ? `, less ${inr(num(r.l.discount), form.currency)}` : ""}</span></div><strong>{inr(r.taxable, form.currency)}</strong></li>)}</ul>
          <Sum rows={[["Before GST", inr(net, form.currency)], [gstName, inr(gst, form.currency)], ["Total", inr(net + gst, form.currency), true]]} />
          <p>{why}</p>
        </section>
      </div>
    </>
  );
}

function ReceivePanel({ inv, ar, onDone, onClose }) {
  const accounts = useLoad(() => get("/api/foundation/accounts"));
  const banks = (accounts.data || []).filter((a) => a.is_bank && a.is_active);
  const left = Number(ar.outstanding_amount);
  const [f, setF] = useState({ amount: String(left), date: today(), ref: "", bank: "", charges: "", section: "", tdsOn: false, tds: "", more: false, key: uid("RCPT") });
  const act = useAction();
  const set = (p) => setF((x) => ({ ...x, ...p }));
  const amount = num(f.amount), charges = num(f.charges), gap = Math.round((left - amount - charges) * 100) / 100;
  const tds = f.tdsOn ? num(f.tds) : 0;
  const pct = Number(inv.taxable_total) ? (gap / Number(inv.taxable_total)) * 100 : 0;
  const looksTds = gap > 0 && [1, 2, 5, 10].some((r) => Math.abs(pct - r) < 0.02);
  const settled = Math.round((amount + charges + tds) * 100) / 100;
  const bank = f.bank || banks[0]?.id;
  const save = (e) => { e.preventDefault(); act.run(async () => {
    await post("/api/receipts", { client_id: inv.client_id, receipt_date: f.date, bank_account_id: Number(bank), bank_reference: f.ref, amount_received: String(amount), tds_amount: String(tds), tds_section: tds ? f.section : null, bank_charges: String(charges),
      idempotency_key: f.key, allocations: [{ ar_invoice_id: ar.id, amount: String(Math.min(settled, left)) }] });
    onDone("Payment recorded. It counts once it is approved.");
  }); };
  return (
    <form className="nx-card nx-form" onSubmit={save}>
      <h2>Record payment</h2><Msg msg={act.msg} />
      <div className="nx-two"><label className="nx-field">Amount in your bank<input inputMode="decimal" autoFocus value={f.amount} onChange={(e) => set({ amount: e.target.value })} required /></label>
        <label className="nx-field">Date<input type="date" value={f.date} onChange={(e) => set({ date: e.target.value })} required /></label>
        <label className="nx-field">Bank reference (UTR)<input value={f.ref} minLength={3} onChange={(e) => set({ ref: e.target.value })} required /></label>
        {banks.length > 1 && <label className="nx-field">Bank account<select value={bank} onChange={(e) => set({ bank: e.target.value })}>{banks.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></label>}</div>
      {gap > 0 && !f.tdsOn && <p className="nx-note">{looksTds ? `The missing ${inr(gap)} is ${Math.round(pct)}% of the amount before GST. It looks like TDS.` : `${inr(gap)} will stay to be received.`} <button type="button" className="link" onClick={() => set({ tdsOn: true, tds: String(gap) })}>The client kept it as TDS</button></p>}
      {f.tdsOn && <div className="nx-two"><label className="nx-field">TDS kept by the client<input inputMode="decimal" value={f.tds} onChange={(e) => set({ tds: e.target.value })} /></label><label className="nx-field">TDS section<input placeholder="For example 194J" value={f.section} required={tds > 0} onChange={(e) => set({ section: e.target.value })} /><small>Printed on the client’s payment advice or TDS certificate</small></label></div>}
      {f.more ? <label className="nx-field">Bank charges cut from this payment<input inputMode="decimal" value={f.charges} onChange={(e) => set({ charges: e.target.value })} /></label> : <button type="button" className="link" onClick={() => set({ more: true })}>The bank cut charges</button>}
      <p>{settled > left ? `${inr(settled - left)} more than the invoice. The extra is kept as an advance from this client.` : settled === left ? "This settles the invoice." : `${inr(left - settled)} will still be unpaid.`}</p>
      <div className="nx-row"><button type="submit" className="primary" disabled={act.busy || amount <= 0 || !bank}>Save payment</button><button type="button" onClick={onClose}>Cancel</button></div>
    </form>
  );
}

function CreditNoteForm({ inv, onDone, onClose }) {
  const max = Number(inv.taxable_total) - Number(inv.credited_taxable);
  const [f, setF] = useState({ note_date: today(), reason: "DISCOUNT", taxable_value: "", description: "", idempotency_key: uid("CN") });
  const act = useAction();
  return (
    <form className="nx-card nx-form" onSubmit={(e) => { e.preventDefault(); act.run(async () => { await post(`/api/tax-invoices/${inv.id}/credit-notes`, { ...f, taxable_value: String(num(f.taxable_value)) }); onDone("Credit note sent for approval"); }); }}>
      <h2>Credit note</h2><p>Reduces what the client owes on this invoice. GST is reduced in the same share.</p><Msg msg={act.msg} />
      <div className="nx-two"><label className="nx-field">Amount before GST<input inputMode="decimal" autoFocus required value={f.taxable_value} onChange={(e) => setF({ ...f, taxable_value: e.target.value })} /><small>Up to {inr(max, inv.currency)}</small></label>
        <label className="nx-field">Why?<select value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })}>{["DISCOUNT", "CANCELLATION", "EXCESS_BILLING", "CORRECTION", "REFUND"].map((r) => <option key={r} value={r}>{word(r)}</option>)}</select></label>
        <label className="nx-field">Date<input type="date" required min={inv.invoice_date} value={f.note_date} onChange={(e) => setF({ ...f, note_date: e.target.value })} /></label>
        <label className="nx-field">Note (optional)<input value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></label></div>
      <div className="nx-row"><button type="submit" className="primary" disabled={act.busy || num(f.taxable_value) <= 0}>Send for approval</button><button type="button" onClick={onClose}>Cancel</button></div>
    </form>
  );
}

export function InvoicePage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const inv = useLoad(() => get(`/api/tax-invoices/${id}`), [id]);
  const notes = useLoad(() => get(`/api/tax-invoices/${id}/credit-notes`), [id]);
  const irp = useLoad(() => get("/api/einvoice/status")).data;
  const i = inv.data;
  const ar = useLoad(() => (i?.ar_invoice_id ? get(`/api/receivables/invoices/${i.ar_invoice_id}`) : Promise.resolve(null)), [i?.ar_invoice_id]);
  const fin = hasRole("ACCOUNTS", "FINANCE_REVIEWER", "APPROVER", "CA", "AUDITOR");
  const receipts = useLoad(() => (fin && i?.ar_invoice_id ? get("/api/receipts", { client_id: i.client_id }) : Promise.resolve([])), [i?.ar_invoice_id]);
  const fx = useLoad(() => (fin && i?.ar_invoice_id && i.currency !== "INR" ? get("/api/forex/remittances") : Promise.resolve([])), [i?.ar_invoice_id]);
  const [panel, setPanel] = useState("");
  const [stamp, setStamp] = useState(0);
  const act = useAction(async () => { await Promise.all([inv.reload(), notes.reload(), ar.reload(), receipts.reload()]); setStamp((n) => n + 1); });
  const [arrived] = useState(() => { const p = window.history.state?.usr?.problem || ""; if (p) window.history.replaceState({ ...window.history.state, usr: null }, ""); return p; });

  if (!i) return <Msg error={inv.error} />;
  const done = (text) => { setPanel(""); act.run(async () => {}, text); };
  const irnNeeded = i.irn_required === "YES" && !i.irn;
  const paid = ar.data?.status === "PAID", at = i.status === "CANCELLED" ? -1 : paid ? 4 : { DRAFT: 0, PENDING_APPROVAL: 1, APPROVED: 2, ISSUED: 3 }[i.status];
  const payments = [...(receipts.data || []).flatMap((r) => r.allocations.filter((a) => a.ar_invoice_id === i.ar_invoice_id).map((a) => ({ id: `r${r.id}`, date: r.receipt_date, ref: r.bank_reference, amount: a.amount, status: r.status, cur: "INR" }))),
    ...(fx.data || []).filter((r) => r.ar_invoice_id === i.ar_invoice_id).map((r) => ({ id: `f${r.id}`, date: r.receipt_date, ref: r.bank_reference, amount: r.foreign_amount, status: r.status, cur: r.currency }))].filter((p) => p.status !== "REJECTED");
  const waitingMoney = payments.filter((p) => p.status === "PENDING_APPROVAL");
  const toRecord = Number(ar.data?.outstanding_amount || 0) - waitingMoney.reduce((a, p) => a + Number(p.amount), 0);
  const status = i.status === "DRAFT" && i.rejected_reason ? `Sent back: ${i.rejected_reason}` : i.status === "APPROVED" && irnNeeded ? "Approved. It needs its e-invoice number before it can be issued" : i.status === "ISSUED" && ar.data ? `${word(ar.data.status)}${ar.data.status === "OVERDUE" ? ` by ${ar.data.days_overdue} days` : ""}` : word(i.status);

  const approve = async () => {
    if (i.approval.own && !(await ask({ title: "You made this invoice too", text: `You are the only approver here, so you can approve it yourself. Check once more: ${i.client_name}, ${inr(i.grand_total, i.currency)}. It will be marked as self-approved.`, ok: "Yes, approve" }))) return;
    act.run(async () => {
      await post(`/api/tax-invoices/${id}/approve`);
      if (i.irn_required !== "YES") await post(`/api/tax-invoices/${id}/issue`);
    }, i.irn_required === "YES" ? "Approved" : "Approved and issued");
  };
  const sendBack = async () => { const reason = await askReason("What should be changed?"); reason && act.run(() => post(`/api/tax-invoices/${id}/reject`, { reason }), "Sent back"); };
  const remove = async () => { if (await ask({ title: "Delete this draft?", ok: "Delete", danger: true })) act.run(async () => { await del(`/api/tax-invoices/${id}`); navigate("/sales/invoices"); }); };
  const issue = () => act.run(() => post(`/api/tax-invoices/${id}/issue`), "Issued and added to your books");
  const addIrn = async () => { const r = await askIrn(); r && act.run(() => post(`/api/tax-invoices/${id}/irn`, r), "E-invoice number saved"); };
  const cancelIrn = async () => { const r = await askIrnCancel(); r && act.run(() => post(`/api/einvoice/${id}/cancel`, r), "E-invoice cancelled"); };
  const noteAct = async (n, ok) => {
    const reason = ok ? null : await askReason("Send this credit note back?");
    if (ok || reason) act.run(() => post(`/api/tax-invoices/credit-notes/${n.id}/${ok ? "approve" : "reject"}`, ok ? {} : { reason }), ok ? "Credit note issued" : "Sent back");
  };
  return (
    <>
      <Title over={i.invoice_number ? `Invoice ${i.invoice_number}` : "Invoice, number given when issued"} title={`${i.client_name}, ${inr(i.grand_total, i.currency)}`} sub={status}>
        {i.status === "DRAFT" && canMake() && <><button type="button" disabled={act.busy} onClick={remove}>Delete</button><Link className="button-like" to={`/sales/invoices/${id}/edit`}>Edit</Link><button type="button" className="primary" disabled={act.busy} onClick={() => act.run(() => post(`/api/tax-invoices/${id}/submit`), "Sent for approval")}>Send for approval</button></>}
        {i.status === "PENDING_APPROVAL" && hasRole("APPROVER", "FINANCE_REVIEWER") && <button type="button" disabled={act.busy} onClick={sendBack}>Send back</button>}
        {i.status === "PENDING_APPROVAL" && i.approval?.can_approve && <button type="button" className="primary" disabled={act.busy} onClick={approve}>{i.irn_required === "YES" ? "Approve" : "Approve and issue"}</button>}
        {i.status === "APPROVED" && irnNeeded && hasRole("ACCOUNTS", "FINANCE_REVIEWER") && <><button type="button" disabled={act.busy} onClick={addIrn}>Enter e-invoice number</button>{irp?.configured && irp.mode !== "OFF" && <button type="button" className="primary" disabled={act.busy} onClick={() => act.run(() => post(`/api/einvoice/${id}/generate`), irp.mode === "MOCK" ? "Test number received. It is NOT registered with the government" : "E-invoice number received")}>Get e-invoice number</button>}</>}
        {i.status === "APPROVED" && i.irn && i.irn_mode !== "MANUAL" && hasRole("APPROVER", "FINANCE_REVIEWER") && <button type="button" disabled={act.busy} onClick={cancelIrn}>Cancel e-invoice</button>}
        {i.status === "APPROVED" && !irnNeeded && hasRole("ACCOUNTS", "FINANCE_REVIEWER", "APPROVER") && <button type="button" className="primary" disabled={act.busy} onClick={issue}>Issue invoice</button>}
        {i.status === "ISSUED" && <><a className="button-like" href={fileUrl(`/api/tax-invoices/${id}/pdf`)} target="_blank" rel="noreferrer">Open PDF</a>
          {hasRole("ACCOUNTS", "FINANCE_REVIEWER") && Number(i.taxable_total) > Number(i.credited_taxable) && !panel && <button type="button" onClick={() => setPanel("credit")}>Credit note</button>}
          {toRecord > 0 && hasRole("ACCOUNTS", "FINANCE_REVIEWER") && !panel && (i.currency === "INR" ? <button type="button" className="primary" onClick={() => setPanel("pay")}>Record payment</button> : <Link className="button-like primary" to="/sales/foreign">Record payment</Link>)}</>}
      </Title>
      {at >= 0 && <Steps names={["Draft", "Waiting for approval", "Approved", "Issued", "Paid"]} at={at} />}
      <Msg msg={act.msg} />
      {arrived && i.status === "DRAFT" && <p className="nx-note">{arrived} {arrived.includes("client") && <Link to={`/sales/clients/${i.client_id}`}>Open the client</Link>}</p>}
      {i.irn_mode === "MOCK" && <p className="error-message">This e-invoice number is for testing only. It is not registered with the government.</p>}
      {i.status === "PENDING_APPROVAL" && !i.approval?.can_approve && <p className="nx-note">{i.approval?.own ? "You made this, so someone else must approve it." : "An approver will check it. It also shows on their Home."}</p>}
      {waitingMoney.length > 0 && <p className="nx-note">A payment of {inr(waitingMoney.reduce((a, p) => a + Number(p.amount), 0), i.currency)} is waiting for approval. <Link to={i.currency === "INR" ? "/sales/received" : "/sales/foreign"}>Open</Link></p>}
      {panel === "pay" && <ReceivePanel inv={i} ar={ar.data} onDone={done} onClose={() => setPanel("")} />}
      {panel === "credit" && <CreditNoteForm inv={i} onDone={done} onClose={() => setPanel("")} />}
      <div className="nx-split wide">
        <div className="nx-stack">
          <section className="nx-card">
            <dl className="nx-facts"><div><dt>Invoice date</dt><dd>{niceDate(i.invoice_date)}</dd></div><div><dt>Pay by</dt><dd>{niceDate(i.due_date)}</dd></div>{ar.data && <div><dt>Left to receive</dt><dd>{inr(ar.data.outstanding_amount, i.currency)}</dd></div>}
              {i.client_gstin && <div><dt>Client GSTIN</dt><dd>{i.client_gstin}</dd></div>}<div><dt>GST type</dt><dd>{word(i.supply_type)}</dd></div>{i.po_reference && <div><dt>PO number</dt><dd>{i.po_reference}</dd></div>}{i.irn && <div className="long"><dt>E-invoice number (IRN)</dt><dd>{i.irn}</dd></div>}</dl>
            <Table rowKey="line_no" rows={i.lines} columns={[{ label: "Service", render: (l) => <><strong>{l.description}</strong><br /><small>SAC {l.sac}, GST {Number(l.gst_rate)}%</small></> }, { label: "Qty", right: true, render: (l) => Number(l.quantity) }, { label: "Price", right: true, render: (l) => inr(l.unit_price, i.currency) }, { label: "Amount", right: true, render: (l) => inr(l.taxable_value, i.currency) }]} />
            <Sum rows={[["Before GST", inr(i.taxable_total, i.currency)], Number(i.cgst_total) > 0 && ["CGST", inr(i.cgst_total, i.currency)], Number(i.sgst_total) > 0 && ["SGST", inr(i.sgst_total, i.currency)], Number(i.igst_total) > 0 && ["IGST", inr(i.igst_total, i.currency)], ["Total", inr(i.grand_total, i.currency), true]]} />
            {i.notes && <p>{i.notes}</p>}
          </section>
          {payments.length > 0 && <section className="nx-card"><h2>Payments</h2><Table rows={payments} columns={[{ label: "Date", render: (p) => niceDate(p.date) }, { label: "Reference", key: "ref" }, { label: "Settled", right: true, render: (p) => inr(p.amount, p.cur) }, { label: "Status", render: (p) => <Badge value={p.status} /> }]} /></section>}
          {notes.data?.length > 0 && <section className="nx-card"><h2>Credit notes</h2><Table rows={notes.data} columns={[{ label: "Number", render: (n) => n.note_number || "Given when issued" }, { label: "Date", render: (n) => niceDate(n.note_date) }, { label: "Why", render: (n) => word(n.reason) }, { label: "Total", right: true, render: (n) => inr(n.total, i.currency) }, { label: "Status", render: (n) => <Badge value={n.status} /> },
            { label: "", render: (n) => n.status === "PENDING_APPROVAL" && hasRole("APPROVER", "FINANCE_REVIEWER") && <div className="bill-actions"><button type="button" onClick={() => noteAct(n, false)}>Send back</button><button type="button" className="primary" onClick={() => noteAct(n, true)}>Approve</button></div> }]} /></section>}
        </div>
        <History type="tax_invoice" id={id} stamp={stamp} />
      </div>
    </>
  );
}
