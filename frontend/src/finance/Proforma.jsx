import { useState } from "react";
import { get, patch, post } from "./api";
import { askReason } from "../app/ask";
import { Badge, Card, Field, Grid, Msg, Table, inr, today, useAction, useLoad } from "./ui";
import { fileUrl, hasRole } from "../services/session";

const emptyLine = () => ({ service_item_id: "", description: "", quantity: "1", unit_price: "", discount: "0" });
const num = (v) => (v === "" || v === null || v === undefined || isNaN(Number(v)) ? 0 : Number(v));

export function ProformaInvoices() {
  const list = useLoad(() => get("/api/proforma-invoices/"));
  const clients = useLoad(() => get("/api/clients/"));
  const [form, setForm] = useState(null);
  const on = form?.issue_date || today();
  // Services come with the CA-approved GST rate for the invoice date.
  const services = useLoad(() => get("/api/foundation/services", { on }), [on]);
  const act = useAction(() => list.reload());

  const client = clients.data?.find((c) => c.id === form?.client_id);
  const svcById = (id) => services.data?.find((s) => s.id === Number(id));

  const startNew = () => setForm({ client_id: "", issue_date: today(), valid_until: "", currency: "INR", reference: "", payment_terms: "", notes: "", lines: [emptyLine()] });

  const pickClient = (id) => {
    const c = clients.data?.find((x) => x.id === Number(id));
    setForm({
      ...form,
      client_id: id ? Number(id) : "",
      currency: c?.billing_profile?.currency || "INR",
      payment_terms: c?.credit_terms ? `Net ${c.credit_terms.payment_terms_days} days` : form.payment_terms,
      reference: form.reference || c?.billing_profile?.contract_reference || "",
    });
  };

  const setLine = (i, patchObj) => setForm({ ...form, lines: form.lines.map((l, j) => (j === i ? { ...l, ...patchObj } : l)) });
  const pickService = (i, id) => {
    const s = svcById(id);
    // Autofill from the service master: description and standard rate (both still editable).
    setLine(i, { service_item_id: id, description: s ? s.name : "", unit_price: s?.default_rate != null ? String(s.default_rate) : "" });
  };

  const calc = (l) => {
    const s = svcById(l.service_item_id);
    const gross = num(l.quantity) * num(l.unit_price);
    const taxable = Math.max(gross - num(l.discount), 0);
    const rate = s?.gst_rate != null ? Number(s.gst_rate) : null;
    const tax = rate == null ? 0 : (taxable * rate) / 100;
    return { gross, taxable, rate, tax, total: taxable + tax, svc: s };
  };
  const rows = form ? form.lines.map(calc) : [];
  const sum = (k) => rows.reduce((a, r) => a + r[k], 0);
  const missingRate = rows.some((r) => r.svc && r.rate == null);

  const save = () => act.run(async () => {
    await post("/api/proforma-invoices/", {
      client_id: Number(form.client_id),
      issue_date: form.issue_date,
      valid_until: form.valid_until || null,
      currency: form.currency,
      reference: form.reference || null,
      payment_terms: form.payment_terms || null,
      notes: form.notes || null,
      lines: form.lines.map((l) => ({
        service_item_id: Number(l.service_item_id),
        description: l.description || null,
        quantity: l.quantity,
        unit_price: l.unit_price,
        discount_amount: l.discount || "0",
      })),
    });
    setForm(null);
  }, "Proforma draft created");

  const setStatus = (p, status, okText, extra = {}) => act.run(() => patch(`/api/proforma-invoices/${p.id}/status`, { status, ...extra }), okText);
  const reject = async (p) => {
    const reason = await askReason("Send this proforma back?");
    reason && setStatus(p, "REJECTED", "Sent back", { reason });
  };

  const canMake = hasRole("ACCOUNTS", "SALES", "FINANCE_REVIEWER");
  const canApprove = hasRole("APPROVER", "FINANCE_REVIEWER");

  return (
    <>
      <Msg msg={act.msg} error={list.error} />
      {form && (
        <section className="form-card">
          <h3>New proforma invoice</h3>
          <Grid cols={4}>
            <Field label="Client">
              <select value={form.client_id} onChange={(e) => pickClient(e.target.value)}>
                <option value="">Select</option>
                {clients.data?.map((c) => <option key={c.id} value={c.id}>{c.legal_name}</option>)}
              </select>
            </Field>
            <Field label="Issue date"><input type="date" value={form.issue_date} onChange={(e) => setForm({ ...form, issue_date: e.target.value })} /></Field>
            <Field label="Valid until"><input type="date" value={form.valid_until} onChange={(e) => setForm({ ...form, valid_until: e.target.value })} /></Field>
            <Field label="Reference (PO / contract)"><input value={form.reference} onChange={(e) => setForm({ ...form, reference: e.target.value })} /></Field>
            <Field label="Currency"><input value={form.currency} maxLength={3} onChange={(e) => setForm({ ...form, currency: e.target.value.toUpperCase() })} /></Field>
            <Field label="Payment terms"><input value={form.payment_terms} onChange={(e) => setForm({ ...form, payment_terms: e.target.value })} /></Field>
          </Grid>
          {client && (
            <p style={{ fontSize: 12, color: "#667085", marginTop: -4 }}>
              Bill to: <b>{client.legal_name}</b>
              {client.tax_profile?.gstin ? ` · GSTIN ${client.tax_profile.gstin}` : ""}
              {client.billing_profile?.billing_email ? ` · ${client.billing_profile.billing_email}` : ""}
              {client.billing_profile?.billing_address ? ` · ${client.billing_profile.billing_address}` : ""}
            </p>
          )}
          {form.lines.map((l, i) => {
            const r = rows[i];
            return (
              <div key={i}>
                <Grid cols={6}>
                  <Field label="Service">
                    <select value={l.service_item_id} onChange={(e) => pickService(i, e.target.value)}>
                      <option value="">Select</option>
                      {services.data?.filter((s) => s.is_active && !form.lines.some((x, j) => j !== i && Number(x.service_item_id) === s.id)).map((s) => <option key={s.id} value={s.id}>{s.code} · {s.name}</option>)}
                    </select>
                  </Field>
                  <Field label="Description"><input value={l.description} onChange={(e) => setLine(i, { description: e.target.value })} /></Field>
                  <Field label="Qty"><input value={l.quantity} onChange={(e) => setLine(i, { quantity: e.target.value })} /></Field>
                  <Field label="Rate"><input value={l.unit_price} onChange={(e) => setLine(i, { unit_price: e.target.value })} /></Field>
                  <Field label="Discount"><input value={l.discount} onChange={(e) => setLine(i, { discount: e.target.value })} /></Field>
                  <Field label=" "><button type="button" onClick={() => setForm({ ...form, lines: form.lines.filter((_, j) => j !== i) })} disabled={form.lines.length === 1}>Remove</button></Field>
                </Grid>
                {r.svc && (
                  <p style={{ fontSize: 12, color: r.rate == null ? "#b42318" : "#667085", margin: "-6px 0 12px" }}>
                    SAC {r.svc.sac} · {r.rate == null ? `No CA-approved GST rule "${r.svc.gst_rule_code}" for ${on}: cannot save` : `GST ${r.rate}% (${r.svc.gst_rule_code})`}
                    {" · "}Taxable {inr(r.taxable, form.currency)} · GST {inr(r.tax, form.currency)} · Line total {inr(r.total, form.currency)}
                  </p>
                )}
              </div>
            );
          })}
          <Field label="Notes / declaration"><textarea rows={2} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></Field>
          <p style={{ fontSize: 13, margin: "12px 0" }}>
            Subtotal <b>{inr(sum("taxable"), form.currency)}</b> · Estimated GST <b>{inr(sum("tax"), form.currency)}</b> · Total <b>{inr(sum("total"), form.currency)}</b>
          </p>
          <p style={{ fontSize: 12, color: "#667085" }}>A proforma is an estimate, not a tax invoice. GST rates come only from CA-approved tax rules; the final split (CGST+SGST / IGST) is decided on the tax invoice.</p>
          <div className="bill-actions">
            <button type="button" onClick={() => setForm({ ...form, lines: [...form.lines, emptyLine()] })}>+ Line</button>
            <button className="primary" type="button" onClick={save} disabled={act.busy || !form.client_id || missingRate || form.lines.some((l) => !l.service_item_id)}>Save draft</button>
            <button type="button" onClick={() => setForm(null)}>Cancel</button>
          </div>
        </section>
      )}
      <Card title="Proforma invoices" actions={canMake && !form && <button className="primary" onClick={startNew}>+ New proforma</button>}>
        <Table rows={list.data} columns={[
          { label: "Number", key: "invoice_number" },
          { label: "Date", key: "issue_date" },
          { label: "Client", key: "client_name" },
          { label: "Valid until", render: (r) => r.valid_until || "-" },
          { label: "Subtotal", right: true, render: (r) => inr(Number(r.subtotal) - Number(r.discount_total), r.currency) },
          { label: "Est. GST", right: true, render: (r) => inr(r.estimated_tax_total, r.currency) },
          { label: "Total", right: true, render: (r) => inr(r.total_amount, r.currency) },
          { label: "Status", render: (r) => <Badge value={r.status} /> },
          { label: "Actions", render: (r) => (
            <div className="bill-actions">
              {r.status === "DRAFT" && canMake && <><button onClick={() => setStatus(r, "PENDING_APPROVAL", "Submitted for approval")}>Submit</button><button onClick={() => setStatus(r, "CANCELLED", "Cancelled")}>Cancel</button></>}
              {r.status === "PENDING_APPROVAL" && canApprove && <><button onClick={() => setStatus(r, "APPROVED", "Approved")}>Approve</button><button onClick={() => reject(r)}>Reject</button></>}
              {r.status === "REJECTED" && canMake && <button onClick={() => setStatus(r, "PENDING_APPROVAL", "Resubmitted")}>Resubmit</button>}
              {r.status === "APPROVED" && canMake && <button onClick={() => setStatus(r, "ISSUED", "Marked as issued")}>Issue</button>}
              {(r.status === "APPROVED" || r.status === "ISSUED") && <a href={fileUrl(`/api/proforma-invoices/${r.id}/pdf`)} target="_blank" rel="noreferrer">PDF</a>}
            </div>
          ) },
        ]} />
      </Card>
    </>
  );
}
