import { useState } from "react";
import { get, post } from "./api";
import { askReason } from "../app/ask";
import { word } from "../app/words";
import { Badge, Card, Field, Grid, Msg, Table, Tabs, inr, today, useAction, useLoad } from "./ui";
import { hasRole } from "../services/session";

const blankMs = () => ({ description: "", service_item_id: "", quantity: "1", unit_price: "", bill_on: today() });

export function Contracts() {
  const list = useLoad(() => get("/api/contracts"));
  const clients = useLoad(() => get("/api/clients/", { status: "ACTIVE" }));
  const services = useLoad(() => get("/api/foundation/services", { on: today() }));
  const act = useAction(() => list.reload());
  const [form, setForm] = useState(null);
  const [open, setOpen] = useState(null);
  const cname = (id) => clients.data?.find((c) => c.id === id)?.legal_name || `#${id}`;
  const svc = (id) => services.data?.find((s) => s.id === Number(id));
  const setMs = (i, p) => setForm((f) => ({ ...f, milestones: f.milestones.map((m, j) => (j === i ? { ...m, ...p } : m)) }));
  const pick = (i, id) => { const s = svc(id); setMs(i, { service_item_id: id, description: s?.name || "", unit_price: s?.default_rate != null ? String(s.default_rate) : "" }); };
  const startNew = () => setForm({ kind: "CONTRACT", client_id: "", title: "", start_date: today(), end_date: "", currency: "INR", value_cap: "", po_reference: "", milestones: [blankMs()] });
  const save = () => act.run(async () => {
    await post("/api/contracts", {
      ...form, client_id: Number(form.client_id), end_date: form.end_date || null, value_cap: form.value_cap || null, po_reference: form.po_reference || null,
      milestones: form.milestones.map((m) => ({ ...m, service_item_id: Number(m.service_item_id) })),
    });
    setForm(null);
  }, "Saved. It starts once it is activated.");
  const detail = open ? list.data?.find((c) => c.id === open) : null;

  return (
    <>
      <Msg msg={act.msg} error={list.error} />
      <Card title="Contracts & orders" actions={<button className="primary" onClick={startNew}>New contract / order</button>}>
        <Table rows={list.data} columns={[
          { label: "No.", key: "contract_no" }, { label: "Type", render: (r) => word(r.kind) }, { label: "Client", render: (r) => cname(r.client_id) }, { label: "Title", key: "title" },
          { label: "Billed", right: true, render: (r) => inr(r.billed_value, r.currency) }, { label: "Still to bill", right: true, render: (r) => inr(r.planned_value, r.currency) },
          { label: "Status", render: (r) => <Badge value={r.status} /> },
          { label: "", render: (r) => <button onClick={() => setOpen(open === r.id ? null : r.id)}>{open === r.id ? "Close" : "Open"}</button> },
        ]} />
      </Card>
      {detail && (
        <Card title={`${detail.contract_no}: milestones`} actions={<>
          {detail.status === "DRAFT" && hasRole("APPROVER", "FINANCE_REVIEWER") && <button onClick={() => act.run(() => post(`/api/contracts/${detail.id}/activate`), "Activated")}>Activate</button>}
          {["DRAFT", "ACTIVE"].includes(detail.status) && hasRole("APPROVER", "FINANCE_REVIEWER") && <button onClick={async () => { const reason = await askReason("End this contract early?", "End contract"); reason && act.run(() => post(`/api/contracts/${detail.id}/terminate`, { reason }), "Terminated"); }}>Terminate</button>}
        </>}>
          <Table rows={detail.milestones} columns={[
            { label: "Description", key: "description" }, { label: "Bill on", key: "bill_on" },
            { label: "Amount (before GST)", right: true, render: (m) => inr(Number(m.quantity) * Number(m.unit_price), detail.currency) },
            { label: "Status", render: (m) => <Badge value={m.status} /> },
            { label: "", render: (m) => (
              <div className="bill-actions">
                {detail.status === "ACTIVE" && m.status === "PLANNED" && <button onClick={() => act.run(() => post(`/api/contracts/${detail.id}/milestones/${m.id}/bill`, {}), "Draft invoice created: see Tax Invoices")}>Bill now</button>}
                {m.status === "PLANNED" && detail.status !== "TERMINATED" && <button onClick={() => act.run(() => post(`/api/contracts/${detail.id}/milestones/${m.id}/cancel`), "Milestone cancelled")}>Cancel</button>}
                {m.tax_invoice_id && <span><a href={`/sales/invoices/${m.tax_invoice_id}`}>Open invoice</a></span>}
              </div>) },
          ]} />
        </Card>
      )}
      {form && (
        <section className="form-card">
          <h3>New contract / order</h3>
          <Grid cols={3}>
            <Field label="Type"><select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}><option value="CONTRACT">Contract</option><option value="ORDER">Order</option></select></Field>
            <Field label="Client"><select value={form.client_id} onChange={(e) => setForm({ ...form, client_id: e.target.value })}><option value="">Select</option>{clients.data?.map((c) => <option key={c.id} value={c.id}>{c.legal_name}</option>)}</select></Field>
            <Field label="Title"><input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /></Field>
            <Field label="Start"><input type="date" value={form.start_date} onChange={(e) => setForm({ ...form, start_date: e.target.value })} /></Field>
            <Field label="End (optional)"><input type="date" value={form.end_date} onChange={(e) => setForm({ ...form, end_date: e.target.value })} /></Field>
            <Field label="Value cap (optional)"><input type="number" value={form.value_cap} onChange={(e) => setForm({ ...form, value_cap: e.target.value })} /></Field>
            <Field label="Currency"><input maxLength={3} value={form.currency} onChange={(e) => setForm({ ...form, currency: e.target.value.toUpperCase() })} /></Field>
            <Field label="Client PO / reference"><input value={form.po_reference} onChange={(e) => setForm({ ...form, po_reference: e.target.value })} /></Field>
          </Grid>
          <h4>Milestones</h4>
          {form.milestones.map((m, i) => (
            <Grid key={i} cols={5}>
              <Field label="Service"><select value={m.service_item_id} onChange={(e) => pick(i, e.target.value)}><option value="">Select</option>{services.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></Field>
              <Field label="Description"><input value={m.description} onChange={(e) => setMs(i, { description: e.target.value })} /></Field>
              <Field label="Qty"><input type="number" value={m.quantity} onChange={(e) => setMs(i, { quantity: e.target.value })} /></Field>
              <Field label="Rate (before GST)"><input type="number" value={m.unit_price} onChange={(e) => setMs(i, { unit_price: e.target.value })} /></Field>
              <Field label="Bill on"><input type="date" value={m.bill_on} onChange={(e) => setMs(i, { bill_on: e.target.value })} /></Field>
            </Grid>
          ))}
          <div className="bill-actions"><button onClick={() => setForm({ ...form, milestones: [...form.milestones, blankMs()] })}>Add milestone</button><button className="primary" onClick={save} disabled={act.busy}>Save draft</button><button onClick={() => setForm(null)}>Cancel</button></div>
        </section>
      )}
    </>
  );
}

export function Recurring() {
  const list = useLoad(() => get("/api/recurring"));
  const clients = useLoad(() => get("/api/clients/", { status: "ACTIVE" }));
  const services = useLoad(() => get("/api/foundation/services", { on: today() }));
  const act = useAction(() => list.reload());
  const [form, setForm] = useState(null);
  const [ran, setRan] = useState(null);
  const cname = (id) => clients.data?.find((c) => c.id === id)?.legal_name || `#${id}`;
  const sname = (id) => services.data?.find((s) => s.id === Number(id))?.name || `#${id}`;
  const startNew = () => setForm({ client_id: "", name: "", frequency: "MONTHLY", day_of_month: "1", start_date: today(), end_date: "", currency: "INR", service_item_id: "", unit_price: "" });
  const pick = (id) => { const s = services.data?.find((x) => x.id === Number(id)); setForm({ ...form, service_item_id: id, unit_price: s?.default_rate != null ? String(s.default_rate) : form.unit_price, name: form.name || (s ? `${s.name} retainer` : "") }); };
  const save = () => act.run(async () => {
    await post("/api/recurring", { client_id: Number(form.client_id), name: form.name, frequency: form.frequency, day_of_month: Number(form.day_of_month), start_date: form.start_date,
      end_date: form.end_date || null, currency: form.currency, lines: [{ service_item_id: Number(form.service_item_id), unit_price: form.unit_price }] });
    setForm(null);
  }, "Plan saved");
  return (
    <>
      <Msg msg={act.msg} error={list.error} />
      <Card title="Recurring billing plans" actions={<><button className="primary" onClick={startNew}>New plan</button>{hasRole("ACCOUNTS", "FINANCE_REVIEWER", "ADMIN") && <button onClick={() => act.run(async () => setRan(await post("/api/recurring/run-due")), "Run complete")}>Run due plans now</button>}</>}>
        <p style={{ color: "#667085", fontSize: 12 }}>Runs automatically every day. It only creates DRAFT invoices: a person still submits and approves each one.</p>
        <Table rows={list.data} columns={[
          { label: "Plan", key: "name" }, { label: "Client", render: (r) => cname(r.client_id) }, { label: "Every", render: (r) => `${word(r.frequency)}, day ${r.day_of_month}` },
          { label: "Lines", render: (r) => r.lines.map((l) => `${sname(l.service_item_id)} @ ${l.unit_price}`).join(", ") },
          { label: "Next run", key: "next_run_date" }, { label: "Runs", key: "runs" },
          { label: "Status", render: (r) => <Badge value={r.status} /> },
          { label: "Last problem", render: (r) => r.last_error || "-" },
          { label: "", render: (r) => (
            <div className="bill-actions">
              {r.status === "ACTIVE" && <button onClick={() => act.run(() => post(`/api/recurring/${r.id}/pause`), "Paused")}>Pause</button>}
              {r.status === "PAUSED" && <button onClick={() => act.run(() => post(`/api/recurring/${r.id}/resume`), "Resumed")}>Resume</button>}
              {r.status !== "ENDED" && <button onClick={() => act.run(() => post(`/api/recurring/${r.id}/end`), "Ended")}>End</button>}
            </div>) },
        ]} />
      </Card>
      {ran && <Card title="Last run"><Table rows={ran.results} empty="Nothing was due" columns={[{ label: "Plan", key: "plan_id" }, { label: "Cycle", key: "run_date" }, { label: "Invoice", render: (r) => r.tax_invoice_id ? <a href={`/sales/invoices/${r.tax_invoice_id}`}>Open invoice</a> : "-" }, { label: "Problem", render: (r) => r.error || "-" }]} rowKey="run_date" /></Card>}
      {form && (
        <section className="form-card">
          <h3>New recurring plan</h3>
          <Grid cols={3}>
            <Field label="Client"><select value={form.client_id} onChange={(e) => setForm({ ...form, client_id: e.target.value })}><option value="">Select</option>{clients.data?.map((c) => <option key={c.id} value={c.id}>{c.legal_name}</option>)}</select></Field>
            <Field label="Service"><select value={form.service_item_id} onChange={(e) => pick(e.target.value)}><option value="">Select</option>{services.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></Field>
            <Field label="Rate (before GST)"><input type="number" value={form.unit_price} onChange={(e) => setForm({ ...form, unit_price: e.target.value })} /></Field>
            <Field label="Plan name"><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
            <Field label="Frequency"><select value={form.frequency} onChange={(e) => setForm({ ...form, frequency: e.target.value })}><option value="MONTHLY">Monthly</option><option value="QUARTERLY">Quarterly</option><option value="HALF_YEARLY">Half-yearly</option><option value="YEARLY">Yearly</option></select></Field>
            <Field label="Day of month (1-28)"><input type="number" min="1" max="28" value={form.day_of_month} onChange={(e) => setForm({ ...form, day_of_month: e.target.value })} /></Field>
            <Field label="Start"><input type="date" value={form.start_date} onChange={(e) => setForm({ ...form, start_date: e.target.value })} /></Field>
            <Field label="End (optional)"><input type="date" value={form.end_date} onChange={(e) => setForm({ ...form, end_date: e.target.value })} /></Field>
            <Field label="Currency"><input maxLength={3} value={form.currency} onChange={(e) => setForm({ ...form, currency: e.target.value.toUpperCase() })} /></Field>
          </Grid>
          <div className="bill-actions"><button className="primary" onClick={save} disabled={act.busy}>Save plan</button><button onClick={() => setForm(null)}>Cancel</button></div>
        </section>
      )}
    </>
  );
}

export function RevenueOps() {
  const [tab, setTab] = useState("Contracts & orders");
  return (<><Tabs tabs={["Contracts & orders", "Recurring billing"]} value={tab} onChange={setTab} />{tab === "Contracts & orders" ? <Contracts /> : <Recurring />}</>);
}
