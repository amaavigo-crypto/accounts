import { useState } from "react";
import { del, get, post } from "./api";
import { ask, askIrn, askIrnCancel, askReason } from "../app/ask";
import { Badge, Card, Field, Grid, Msg, Table, inr, today, uid, useAction, useLoad } from "./ui";
import { fileUrl, hasRole } from "../services/session";

const emptyLine = () => ({ service_item_id: "", description: "", quantity: "1", unit_price: "", discount: "0" });

export function TaxInvoices() {
  const list = useLoad(() => get("/api/tax-invoices"));
  const clients = useLoad(() => get("/api/clients/", { status: "ACTIVE" }));
  const act = useAction(() => list.reload());
  const irp = useLoad(() => get("/api/einvoice/status")).data;
  const [form, setForm] = useState(null);
  const [cn, setCn] = useState(null);
  const on = form?.invoice_date || today();
  // Services carry the CA-approved GST rate for the invoice date.
  const services = useLoad(() => get("/api/foundation/services", { on }), [on]);
  const svcById = (id) => services.data?.find((s) => s.id === Number(id));
  const pickService = (i, id) => {
    const s = svcById(id);
    setLine(i, { service_item_id: id, description: s ? s.name : "", unit_price: s?.default_rate != null ? String(s.default_rate) : "" });
  };

  const startNew = () => setForm({ client_id: "", invoice_date: today(), due_date: "", currency: "INR", exchange_rate: "1", po_reference: "", notes: "", billing_event_key: `INV-${Date.now().toString(36).toUpperCase()}`, lines: [emptyLine()] });
  const setLine = (i, k, v) => setForm((f) => ({ ...f, lines: f.lines.map((l, j) => (j === i ? { ...l, ...(typeof k === "object" ? k : { [k]: v }) } : l)) }));
  const save = () => act.run(async () => {
    await post("/api/tax-invoices", { ...form, due_date: form.due_date || null, lines: form.lines.map((l) => ({ ...l, service_item_id: Number(l.service_item_id), description: l.description || null })) });
    setForm(null);
  }, "Draft created");

  const step = (inv, action) => act.run(() => post(`/api/tax-invoices/${inv.id}/${action}`), `Invoice ${action}d`);
  const recordIrn = async (inv) => {
    const r = await askIrn();
    r && act.run(() => post(`/api/tax-invoices/${inv.id}/irn`, r), "E-invoice number saved");
  };

  return (
    <>
      <Msg msg={act.msg} error={list.error} />
      {form && (
        <section className="form-card">
          <h3>New GST tax invoice</h3>
          <Grid cols={4}>
            <Field label="Client (active only)">
              <select value={form.client_id} onChange={(e) => setForm({ ...form, client_id: Number(e.target.value) })}>
                <option value="">Select</option>
                {clients.data?.map((c) => <option key={c.id} value={c.id}>{c.legal_name}</option>)}
              </select>
            </Field>
            <Field label="Invoice date"><input type="date" value={form.invoice_date} onChange={(e) => setForm({ ...form, invoice_date: e.target.value })} /></Field>
            <Field label="Due date (blank = credit terms)"><input type="date" value={form.due_date} onChange={(e) => setForm({ ...form, due_date: e.target.value })} /></Field>
            <Field label="PO reference"><input value={form.po_reference} onChange={(e) => setForm({ ...form, po_reference: e.target.value })} /></Field>
            <Field label="Currency"><input value={form.currency} maxLength={3} onChange={(e) => setForm({ ...form, currency: e.target.value.toUpperCase() })} /></Field>
            {form.currency !== "INR" && <Field label="Exchange rate to INR"><input value={form.exchange_rate} onChange={(e) => setForm({ ...form, exchange_rate: e.target.value })} /></Field>}
          </Grid>
          {form.lines.map((l, i) => {
            const s = svcById(l.service_item_id);
            const gross = Number(l.quantity || 0) * Number(l.unit_price || 0);
            const taxable = Math.max(gross - Number(l.discount || 0), 0);
            const rate = s?.gst_rate != null ? Number(s.gst_rate) : null;
            return (
            <div key={i}>
            <Grid cols={6}>
              <Field label="Service">
                <select value={l.service_item_id} onChange={(e) => pickService(i, e.target.value)}>
                  <option value="">Select</option>
                  {services.data?.filter((s) => s.is_active && !form.lines.some((x, j) => j !== i && Number(x.service_item_id) === s.id)).map((s) => <option key={s.id} value={s.id}>{s.code} · {s.name} ({s.gst_rule_code})</option>)}
                </select>
              </Field>
              <Field label="Description"><input value={l.description} onChange={(e) => setLine(i, "description", e.target.value)} /></Field>
              <Field label="Qty"><input value={l.quantity} onChange={(e) => setLine(i, "quantity", e.target.value)} /></Field>
              <Field label="Rate"><input value={l.unit_price} onChange={(e) => setLine(i, "unit_price", e.target.value)} /></Field>
              <Field label="Discount"><input value={l.discount} onChange={(e) => setLine(i, "discount", e.target.value)} /></Field>
              <Field label=" "><button type="button" onClick={() => setForm({ ...form, lines: form.lines.filter((_, j) => j !== i) })} disabled={form.lines.length === 1}>Remove</button></Field>
            </Grid>
            {s && (
              <p style={{ fontSize: 12, color: rate == null ? "#b42318" : "#667085", margin: "-6px 0 12px" }}>
                SAC {s.sac} · {rate == null ? `No CA-approved GST rule "${s.gst_rule_code}" for ${on}: cannot save` : `GST ${rate}% (${s.gst_rule_code})`}
                {" · "}Taxable {inr(taxable, form.currency)}{rate != null && ` · GST ${inr((taxable * rate) / 100, form.currency)} · Line total ${inr(taxable + (taxable * rate) / 100, form.currency)}`}
              </p>
            )}
            </div>
            );
          })}
          <p style={{ fontSize: 12, color: "#667085" }}>GST type (CGST+SGST / IGST / export) and rates are decided by the server from the client's place of supply and CA-approved tax rules.</p>
          <div className="bill-actions">
            <button type="button" onClick={() => setForm({ ...form, lines: [...form.lines, emptyLine()] })}>+ Line</button>
            <button className="primary" type="button" onClick={save} disabled={act.busy}>Save draft</button>
            <button type="button" onClick={() => setForm(null)}>Cancel</button>
          </div>
        </section>
      )}
      {cn && (
        <section className="form-card">
          <h3>Credit note against {cn.inv.invoice_number}</h3>
          <Grid cols={4}>
            <Field label="Date"><input type="date" value={cn.note_date} onChange={(e) => setCn({ ...cn, note_date: e.target.value })} /></Field>
            <Field label="Reason">
              <select value={cn.reason} onChange={(e) => setCn({ ...cn, reason: e.target.value })}>
                {["DISCOUNT", "CANCELLATION", "EXCESS_BILLING", "CORRECTION", "REFUND"].map((r) => <option key={r}>{r}</option>)}
              </select>
            </Field>
            <Field label={`Taxable value (max ${cn.inv.taxable_total - cn.inv.credited_taxable})`}><input value={cn.taxable_value} onChange={(e) => setCn({ ...cn, taxable_value: e.target.value })} /></Field>
            <Field label="Description"><input value={cn.description} onChange={(e) => setCn({ ...cn, description: e.target.value })} /></Field>
          </Grid>
          <div className="bill-actions">
            <button type="button" onClick={() => act.run(async () => { const { inv, ...body } = cn; await post(`/api/tax-invoices/${inv.id}/credit-notes`, body); setCn(null); }, "Credit note sent for approval")}>Submit for approval</button>
            <button type="button" onClick={() => setCn(null)}>Cancel</button>
          </div>
        </section>
      )}
      <Card title="Tax invoices" actions={hasRole("ACCOUNTS", "SALES", "FINANCE_REVIEWER") && !form && <button className="primary" onClick={startNew}>+ New tax invoice</button>}>
        <Table rows={list.data} columns={[
          { label: "Number", render: (r) => r.invoice_number || <em>draft #{r.id}</em> },
          { label: "Date", key: "invoice_date" },
          { label: "Client", key: "client_name" },
          { label: "Supply", key: "supply_type" },
          { label: "Taxable", right: true, render: (r) => inr(r.taxable_total, r.currency) },
          { label: "GST", right: true, render: (r) => inr(Number(r.cgst_total) + Number(r.sgst_total) + Number(r.igst_total), r.currency) },
          { label: "Total", right: true, render: (r) => inr(r.grand_total, r.currency) },
          { label: "Status", render: (r) => <Badge value={r.status} /> },
          { label: "Actions", render: (r) => (
            <div className="bill-actions">
              {r.status === "DRAFT" && <><button onClick={() => step(r, "submit")}>Submit</button><button onClick={() => act.run(() => del(`/api/tax-invoices/${r.id}`), "Draft deleted")}>Delete</button></>}
              {r.status === "PENDING_APPROVAL" && hasRole("APPROVER") && <><button onClick={() => step(r, "approve")}>Approve</button><button onClick={async () => { const reason = await askReason("Send this back?"); reason && act.run(() => post(`/api/tax-invoices/${r.id}/reject`, { reason }), "Sent back to draft"); }}>Reject</button></>}
              {r.status === "APPROVED" && r.irn_required === "YES" && !r.irn && irp?.mode !== "OFF" && irp?.configured && <button onClick={() => act.run(() => post(`/api/einvoice/${r.id}/generate`), irp.mode === "MOCK" ? "IRN generated (MOCK: not registered with the government)" : "IRN generated")}>Generate IRN</button>}
              {r.status === "APPROVED" && r.irn_required === "YES" && !r.irn && <button onClick={() => recordIrn(r)}>Record IRN by hand</button>}
              {r.status === "APPROVED" && r.irn && r.irn_mode !== "MANUAL" && hasRole("APPROVER", "FINANCE_REVIEWER") && <button onClick={async () => { const x = await askIrnCancel(); x && act.run(() => post(`/api/einvoice/${r.id}/cancel`, x), "IRN cancelled. The invoice is cancelled too: prepare a new one."); }}>Cancel IRN</button>}
              {r.irn && r.irn_mode === "MOCK" && <span title="Test IRN only: not registered with the government"><Badge value="MOCK IRN" /></span>}
              {r.status === "APPROVED" && (r.irn_required !== "YES" || r.irn) && <button onClick={() => step(r, "issue")}>Issue</button>}
              {r.status === "ISSUED" && <><a href={fileUrl(`/api/tax-invoices/${r.id}/pdf`)} target="_blank" rel="noreferrer">PDF</a>
                <button onClick={() => setCn({ inv: r, note_date: today(), reason: "DISCOUNT", taxable_value: "", description: "", idempotency_key: uid("CN") })}>Credit note</button></>}
            </div>
          ) },
        ]} />
      </Card>
      <PendingCreditNotes invoices={list.data} onChange={list.reload} />
    </>
  );
}

function PendingCreditNotes({ invoices, onChange }) {
  const issued = (invoices || []).filter((i) => i.status === "ISSUED");
  const notes = useLoad(async () => (await Promise.all(issued.map((i) => get(`/api/tax-invoices/${i.id}/credit-notes`).then((ns) => ns.map((n) => ({ ...n, invoice_number: i.invoice_number })))))).flat(), [invoices]);
  const act = useAction(async () => { await notes.reload(); onChange(); });
  if (!notes.data?.length) return null;
  return (
    <Card title="Credit notes">
      <Msg msg={act.msg} />
      <Table rows={notes.data} columns={[
        { label: "Number", render: (r) => r.note_number || <em>pending #{r.id}</em> },
        { label: "Invoice", key: "invoice_number" },
        { label: "Date", key: "note_date" },
        { label: "Reason", key: "reason" },
        { label: "Total", right: true, render: (r) => inr(r.total) },
        { label: "Status", render: (r) => <Badge value={r.status} /> },
        { label: "Actions", render: (r) => r.status === "PENDING_APPROVAL" && hasRole("APPROVER") && (
          <div className="bill-actions">
            <button onClick={() => act.run(() => post(`/api/tax-invoices/credit-notes/${r.id}/approve`), "Credit note issued")}>Approve & issue</button>
            <button onClick={async () => { const reason = await askReason("Send this back?"); reason && act.run(() => post(`/api/tax-invoices/credit-notes/${r.id}/reject`, { reason }), "Rejected"); }}>Reject</button>
          </div>) },
      ]} />
    </Card>
  );
}

export function Receipts() {
  const list = useLoad(() => get("/api/receipts"));
  const advances = useLoad(() => get("/api/receipts/advances"));
  const clients = useLoad(() => get("/api/clients/"));
  const accounts = useLoad(() => get("/api/foundation/accounts"));
  const [form, setForm] = useState(null);
  const [openItems, setOpenItems] = useState([]);
  const act = useAction(async () => { await list.reload(); await advances.reload(); });
  const banks = (accounts.data || []).filter((a) => a.is_bank && a.is_active);
  const clientName = (id) => clients.data?.find((c) => c.id === id)?.legal_name || id;

  const pickClient = async (id) => {
    setForm({ ...form, client_id: Number(id), alloc: {} });
    const items = await get("/api/receivables/invoices");
    setOpenItems(items.filter((i) => i.client_id === Number(id) && Number(i.outstanding_amount) > 0 && i.currency === "INR"));
  };
  const gross = form ? Number(form.amount_received || 0) + Number(form.tds_amount || 0) + Number(form.bank_charges || 0) : 0;
  const allocated = form ? Object.values(form.alloc || {}).reduce((a, b) => a + Number(b || 0), 0) : 0;

  const save = () => act.run(async () => {
    await post("/api/receipts", {
      client_id: form.client_id, receipt_date: form.receipt_date, bank_account_id: Number(form.bank_account_id),
      bank_reference: form.bank_reference, amount_received: form.amount_received, tds_amount: form.tds_amount || "0",
      tds_section: form.tds_section || null, bank_charges: form.bank_charges || "0", notes: form.notes || null,
      idempotency_key: form.key,
      allocations: Object.entries(form.alloc || {}).filter(([, v]) => Number(v) > 0).map(([id, v]) => ({ ar_invoice_id: Number(id), amount: v })),
    });
    setForm(null);
  }, "Receipt sent for approval");

  const apply = async (a) => {
    const open = (await get("/api/receivables/invoices")).filter((i) => i.client_id === a.client_id && Number(i.outstanding_amount) > 0 && i.currency === "INR");
    if (!open.length) return act.setMsg({ ok: "", err: "This client has no unpaid invoice to use the advance on" });
    const r = await ask({ title: "Use this advance", ok: "Use advance", fields: [
      { name: "inv", label: "On which invoice?", type: "select", required: true, value: open[0].id, options: open.map((i) => ({ value: i.id, label: `${i.invoice_number}, ${inr(i.outstanding_amount)} unpaid` })) },
      { name: "amount", label: "Amount", type: "number", required: true, value: Math.min(Number(a.available), Number(open[0].outstanding_amount)), hint: `${inr(a.available)} available` }] });
    if (!r) return;
    const { inv, amount } = r;
    act.run(() => post(`/api/receipts/${a.receipt_id}/apply-advance`, { ar_invoice_id: Number(inv), amount, application_date: today(), idempotency_key: uid("ADV") }), "Advance applied");
  };

  return (
    <>
      <Msg msg={act.msg} error={list.error} />
      {form && (
        <section className="form-card">
          <h3>Record bank receipt</h3>
          <Grid cols={4}>
            <Field label="Client"><select value={form.client_id || ""} onChange={(e) => pickClient(e.target.value)}><option value="">Select</option>{clients.data?.map((c) => <option key={c.id} value={c.id}>{c.legal_name}</option>)}</select></Field>
            <Field label="Date"><input type="date" value={form.receipt_date} onChange={(e) => setForm({ ...form, receipt_date: e.target.value })} /></Field>
            <Field label="Bank account"><select value={form.bank_account_id} onChange={(e) => setForm({ ...form, bank_account_id: e.target.value })}><option value="">Select</option>{banks.map((b) => <option key={b.id} value={b.id}>{b.code} {b.name}</option>)}</select></Field>
            <Field label="UTR / reference"><input value={form.bank_reference} onChange={(e) => setForm({ ...form, bank_reference: e.target.value })} /></Field>
            <Field label="Amount credited in bank"><input value={form.amount_received} onChange={(e) => setForm({ ...form, amount_received: e.target.value })} /></Field>
            <Field label="TDS deducted by client"><input value={form.tds_amount} onChange={(e) => setForm({ ...form, tds_amount: e.target.value })} /></Field>
            <Field label="TDS section"><input value={form.tds_section} onChange={(e) => setForm({ ...form, tds_section: e.target.value })} placeholder="e.g. as per Form 16A" /></Field>
            <Field label="Bank charges"><input value={form.bank_charges} onChange={(e) => setForm({ ...form, bank_charges: e.target.value })} /></Field>
          </Grid>
          {openItems.length > 0 && (
            <Table rows={openItems} columns={[
              { label: "Invoice", key: "invoice_number" }, { label: "Due", key: "due_date" },
              { label: "Outstanding", right: true, render: (r) => inr(r.outstanding_amount) },
              { label: "Allocate", render: (r) => <input style={{ width: 120 }} value={form.alloc?.[r.id] || ""} onChange={(e) => setForm({ ...form, alloc: { ...form.alloc, [r.id]: e.target.value } })} /> },
            ]} />
          )}
          <p style={{ fontSize: 12 }}>Settles {inr(gross)} · allocated {inr(allocated)} · held as advance {inr(Math.max(gross - allocated, 0))}</p>
          <div className="bill-actions"><button className="primary" onClick={save} disabled={act.busy}>Submit for approval</button><button onClick={() => setForm(null)}>Cancel</button></div>
        </section>
      )}
      <Card title="Receipts" actions={hasRole("ACCOUNTS", "FINANCE_REVIEWER") && !form && <button className="primary" onClick={() => setForm({ receipt_date: today(), bank_account_id: "", bank_reference: "", amount_received: "", tds_amount: "", tds_section: "", bank_charges: "", key: uid("RCPT"), alloc: {} })}>+ Record receipt</button>}>
        <Table rows={list.data} columns={[
          { label: "Number", render: (r) => r.receipt_number || <em>pending #{r.id}</em> },
          { label: "Date", key: "receipt_date" }, { label: "Client", render: (r) => clientName(r.client_id) },
          { label: "UTR", key: "bank_reference" },
          { label: "Bank", right: true, render: (r) => inr(r.amount_received) }, { label: "TDS", right: true, render: (r) => inr(r.tds_amount) },
          { label: "Allocated", right: true, render: (r) => inr(r.allocated_amount) }, { label: "Advance", right: true, render: (r) => inr(r.advance_amount) },
          { label: "Status", render: (r) => <Badge value={r.status} /> },
          { label: "Actions", render: (r) => r.status === "PENDING_APPROVAL" && hasRole("APPROVER") && (
            <div className="bill-actions"><button onClick={() => act.run(() => post(`/api/receipts/${r.id}/approve`), "Receipt approved and booked")}>Approve</button>
              <button onClick={() => act.run(() => post(`/api/receipts/${r.id}/reject`), "Rejected")}>Reject</button></div>) },
        ]} />
      </Card>
      <Card title="Customer advances held">
        <Table rows={advances.data} rowKey="receipt_id" columns={[
          { label: "Receipt", key: "receipt_number" }, { label: "Date", key: "receipt_date" }, { label: "Client", render: (r) => clientName(r.client_id) },
          { label: "Available", right: true, render: (r) => inr(r.available) },
          { label: "", render: (r) => hasRole("APPROVER") && <button onClick={() => apply(r)}>Apply to invoice</button> },
        ]} />
      </Card>
    </>
  );
}
