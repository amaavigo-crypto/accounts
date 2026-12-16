import { useState } from "react";
import { get, post } from "./api";
import { ask } from "../app/ask";
import { Badge, Card, Field, Grid, Msg, Table, Tabs, inr, today, uid, useAction, useLoad } from "./ui";
import { hasRole } from "../services/session";

export function Forex() {
  const [tab, setTab] = useState("Receive money");
  const open = useLoad(() => get("/api/forex/open-invoices"));
  const rem = useLoad(() => get("/api/forex/remittances"));
  const rates = useLoad(() => get("/api/forex/rates"));
  const accounts = useLoad(() => get("/api/foundation/accounts"));
  const [asOf, setAsOf] = useState(today());
  const reval = useLoad(() => get("/api/forex/revaluation", { as_of: asOf }), [asOf]);
  const lut = useLoad(() => get("/api/forex/lut-check"));
  const act = useAction(async () => { await Promise.all([open.reload(), rem.reload(), rates.reload()]); });
  const banks = (accounts.data || []).filter((a) => a.is_bank && a.is_active);
  const [form, setForm] = useState(null);
  const [rate, setRate] = useState({ currency: "USD", rate_date: today(), rate: "", source: "" });

  const start = (inv) => setForm({ inv, receipt_date: today(), bank_account_id: banks[0]?.id || "", bank_reference: "", foreign_amount: String(inv.outstanding_foreign), inr_received: "", bank_charges: "0", idempotency_key: uid("FX") });
  const book = form ? (Number(form.foreign_amount) === Number(form.inv.outstanding_foreign) ? Number(form.inv.carrying_inr) : Number(form.foreign_amount) * Number(form.inv.booked_rate)) : 0;
  const diff = form ? Number(form.inr_received || 0) - book : 0;
  const save = () => act.run(async () => {
    await post("/api/forex/remittances", { ar_invoice_id: form.inv.ar_invoice_id, receipt_date: form.receipt_date, bank_account_id: Number(form.bank_account_id), bank_reference: form.bank_reference,
      foreign_amount: form.foreign_amount, inr_received: form.inr_received, bank_charges: form.bank_charges || "0", idempotency_key: form.idempotency_key });
    setForm(null);
  }, "Remittance saved. A different person must approve it.");

  return (
    <>
      <Msg msg={act.msg} error={open.error || rem.error} />
      <Tabs tabs={["Receive money", "Remittances", "Rates", "Year-end revaluation", "LUT check"]} value={tab} onChange={setTab} />
      {tab === "Receive money" && (<>
        <Card title="Open foreign-currency invoices">
          <Table rows={open.data} empty="No open foreign invoices" rowKey="ar_invoice_id" columns={[
            { label: "Invoice", key: "invoice_number" }, { label: "Client", key: "client_name" }, { label: "Due", key: "due_date" },
            { label: "Outstanding", right: true, render: (r) => inr(r.outstanding_foreign, r.currency) }, { label: "Booked rate", key: "booked_rate" },
            { label: "Carrying (INR)", right: true, render: (r) => inr(r.carrying_inr) },
            { label: "", render: (r) => hasRole("ACCOUNTS", "FINANCE_REVIEWER") && <button onClick={() => start(r)}>Record receipt</button> },
          ]} />
        </Card>
        {form && (
          <section className="form-card">
            <h3>Receipt for {form.inv.invoice_number} ({form.inv.currency})</h3>
            <Grid cols={3}>
              <Field label="Date received"><input type="date" value={form.receipt_date} onChange={(e) => setForm({ ...form, receipt_date: e.target.value })} /></Field>
              <Field label="Bank account"><select value={form.bank_account_id} onChange={(e) => setForm({ ...form, bank_account_id: e.target.value })}>{banks.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></Field>
              <Field label="Bank reference / UTR"><input value={form.bank_reference} onChange={(e) => setForm({ ...form, bank_reference: e.target.value })} /></Field>
              <Field label={`Amount settled (${form.inv.currency})`}><input type="number" value={form.foreign_amount} onChange={(e) => setForm({ ...form, foreign_amount: e.target.value })} /></Field>
              <Field label="INR credited by bank"><input type="number" value={form.inr_received} onChange={(e) => setForm({ ...form, inr_received: e.target.value })} /></Field>
              <Field label="Bank charges (INR)"><input type="number" value={form.bank_charges} onChange={(e) => setForm({ ...form, bank_charges: e.target.value })} /></Field>
            </Grid>
            <p>Book value cleared: <b>{inr(book)}</b>. Exchange {diff >= 0 ? "gain" : "loss"}: <b>{inr(Math.abs(diff))}</b> (before charges). Paying the full balance clears the invoice with no rounding leftovers.</p>
            <div className="bill-actions"><button className="primary" onClick={save} disabled={act.busy || !form.inr_received || !form.bank_reference}>Save</button><button onClick={() => setForm(null)}>Cancel</button></div>
          </section>
        )}
      </>)}
      {tab === "Remittances" && (
        <Card title="Remittances">
          <Table rows={rem.data} columns={[
            { label: "No.", key: "receipt_number" }, { label: "Date", key: "receipt_date" }, { label: "Ref", key: "bank_reference" },
            { label: "Foreign", right: true, render: (r) => inr(r.foreign_amount, r.currency) }, { label: "INR received", right: true, render: (r) => inr(r.inr_received) },
            { label: "Gain / (loss)", right: true, render: (r) => inr(r.fx_difference) }, { label: "FIRC", render: (r) => r.firc_number || "missing" },
            { label: "Status", render: (r) => <Badge value={r.status} /> },
            { label: "", render: (r) => (
              <div className="bill-actions">
                {r.status === "PENDING_APPROVAL" && hasRole("APPROVER", "FINANCE_REVIEWER") && <><button onClick={() => act.run(() => post(`/api/forex/remittances/${r.id}/approve`), "Approved and posted")}>Approve</button><button onClick={() => act.run(() => post(`/api/forex/remittances/${r.id}/reject`), "Rejected")}>Reject</button></>}
                {!r.firc_number && r.status !== "REJECTED" && <button onClick={async () => { const x = await ask({ title: "Add the bank certificate", text: "The FIRC or FIRA proves the export money came in.", fields: [{ name: "firc_number", label: "FIRC / FIRA number", required: true, min: 3 }, { name: "firc_date", label: "Date on it", type: "date", required: true, value: today() }] }); x && act.run(() => post(`/api/forex/remittances/${r.id}/firc`, x), "Certificate saved"); }}>Add FIRC</button>}
              </div>) },
          ]} />
        </Card>
      )}
      {tab === "Rates" && (<>
        <section className="form-card">
          <h3>Add an exchange rate (INR per 1 unit)</h3>
          <Grid cols={4}>
            <Field label="Currency"><input maxLength={3} value={rate.currency} onChange={(e) => setRate({ ...rate, currency: e.target.value.toUpperCase() })} /></Field>
            <Field label="Date"><input type="date" value={rate.rate_date} onChange={(e) => setRate({ ...rate, rate_date: e.target.value })} /></Field>
            <Field label="Rate"><input type="number" value={rate.rate} onChange={(e) => setRate({ ...rate, rate: e.target.value })} /></Field>
            <Field label="Source (RBI, bank...)"><input value={rate.source} onChange={(e) => setRate({ ...rate, source: e.target.value })} /></Field>
          </Grid>
          <button onClick={() => act.run(() => post("/api/forex/rates", { ...rate, source: rate.source || null }), "Rate saved")} disabled={!rate.rate}>Save rate</button>
        </section>
        <Card title="Stored rates"><Table rows={rates.data} columns={[{ label: "Date", key: "rate_date" }, { label: "Currency", key: "currency" }, { label: "Rate", key: "rate" }, { label: "Source", key: "source" }]} /></Card>
      </>)}
      {tab === "Year-end revaluation" && (
        <Card title="Unrealised gain / loss (report only)" actions={<input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} />}>
          <p style={{ color: "#667085", fontSize: 12 }}>{reval.data?.note}</p>
          <Table rows={reval.data?.rows} empty="No open foreign invoices" rowKey="invoice_number" columns={[
            { label: "Invoice", key: "invoice_number" }, { label: "Client", key: "client_name" }, { label: "Outstanding", right: true, render: (r) => inr(r.outstanding_foreign, r.currency) },
            { label: "Carrying (INR)", right: true, render: (r) => inr(r.carrying_inr) }, { label: "Closing rate", render: (r) => r.closing_rate ?? "no rate" },
            { label: "Unrealised", right: true, render: (r) => (r.unrealised == null ? r.note : inr(r.unrealised)) },
          ]} />
          <p><b>Total unrealised: {inr(reval.data?.total_unrealised)}</b></p>
        </Card>
      )}
      {tab === "LUT check" && (
        <Card title="Export invoices vs LUT validity">
          <p>LUT: <b>{lut.data?.lut_number || "not recorded"}</b> ({lut.data?.valid_from || "-"} to {lut.data?.valid_to || "-"}). Checked {lut.data?.export_invoices_checked ?? 0} export invoices.</p>
          <Table rows={lut.data?.problems} empty="No problems found" rowKey="invoice_id" columns={[{ label: "Invoice", key: "invoice_number" }, { label: "Date", key: "invoice_date" }, { label: "Client", key: "client_name" }, { label: "Problem", key: "problem" }]} />
        </Card>
      )}
    </>
  );
}
