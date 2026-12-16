import { Fragment, useState } from "react";
import { get, post } from "./api";
import { askReason } from "../app/ask";
import { niceDate, word } from "../app/words";
import { Badge, Card, Field, Grid, Msg, Stat, Table, Tabs, inr, today, uid, useAction, useLoad } from "./ui";
import { hasRole } from "../services/session";

const AGE = { not_due: "Not due", "1_30": "1–30 days late", "31_60": "31–60", "61_90": "61–90", "90_plus": "Over 90" };

export function Dashboard() {
  const d = useLoad(() => get("/api/reports/dashboard"));
  const ageing = useLoad(() => get("/api/reports/receivables-ageing"));
  const x = d.data || {};
  const inrAge = ageing.data?.totals_by_currency?.INR || {};
  return (
    <>
      <Msg error={d.error} />
      <div className="stats-grid" style={{ display: "grid", gridTemplateColumns: "repeat(4, minmax(0,1fr))" }}>
        <Stat label="Bank balance (books)" value={inr(x.bank_balance)} />
        <Stat label="Receivables" value={inr(x.receivables)} sub={`Overdue ${inr(x.receivables_overdue_inr_open_items)}`} />
        <Stat label="Payables" value={inr(x.payables)} />
        <Stat label="Customer advances" value={inr(x.customer_advances)} />
        <Stat label="Income this month" value={inr(x.month_income)} />
        <Stat label="Expenses this month" value={inr(x.month_expenses)} />
        <Stat label="Surplus this month" value={inr(x.month_surplus)} sub="Not audited profit" />
        <Stat label="Output GST balance" value={inr(x.output_gst_balance)} sub={`TDS receivable ${inr(x.tds_receivable)}`} />
      </div>
      <Card title="Receivables ageing (INR)">
        <Table rowKey="b" rows={[inrAge].map((a) => ({ b: 1, ...a }))} columns={Object.keys(AGE).map((k) => ({ label: AGE[k], right: true, render: (r) => inr(r[k]) }))} />
      </Card>
      <Card title="Tally sync & exceptions">
        <p>Sync: {Object.entries(x.tally_sync || {}).map(([k, v]) => <span key={k} style={{ marginRight: 12 }}><Badge value={k} /> {v}</span>)}{!Object.keys(x.tally_sync || {}).length && "nothing queued"}</p>
        <p>Open exceptions: {Object.entries(x.open_exceptions || {}).map(([k, v]) => <span key={k} style={{ marginRight: 12 }}><Badge value={k} /> {v}</span>)}{!Object.keys(x.open_exceptions || {}).length && "none"}</p>
        <p style={{ fontSize: 12, color: "#667085" }}>{x.note}</p>
      </Card>
    </>
  );
}

export function Journals() {
  const list = useLoad(() => get("/api/ledger/journals"));
  const accounts = useLoad(() => get("/api/foundation/accounts"));
  const [open, setOpen] = useState(null);
  const [form, setForm] = useState(null);
  const act = useAction(() => list.reload());
  const line = () => ({ account_id: "", debit: "", credit: "", memo: "" });
  const dr = form ? form.lines.reduce((a, l) => a + Number(l.debit || 0), 0) : 0;
  const cr = form ? form.lines.reduce((a, l) => a + Number(l.credit || 0), 0) : 0;
  const setLine = (i, k, v) => setForm({ ...form, lines: form.lines.map((l, j) => (j === i ? { ...l, [k]: v } : l)) });
  return (
    <>
      <Msg msg={act.msg} error={list.error} />
      {form && (
        <section className="form-card">
          <h3>Manual journal</h3>
          <Grid cols={3}>
            <Field label="Date"><input type="date" value={form.entry_date} onChange={(e) => setForm({ ...form, entry_date: e.target.value })} /></Field>
            <Field label="Type"><select value={form.voucher_type} onChange={(e) => setForm({ ...form, voucher_type: e.target.value })}><option>Journal</option><option>Contra</option></select></Field>
            <Field label="Narration"><input value={form.narration} onChange={(e) => setForm({ ...form, narration: e.target.value })} /></Field>
          </Grid>
          {form.lines.map((l, i) => (
            <Grid cols={4} key={i}>
              <Field label="Account"><select value={l.account_id} onChange={(e) => setLine(i, "account_id", e.target.value)}><option value="">Select</option>{accounts.data?.filter((a) => a.is_active).map((a) => <option key={a.id} value={a.id}>{a.code} {a.name}</option>)}</select></Field>
              <Field label="Debit"><input value={l.debit} onChange={(e) => setLine(i, "debit", e.target.value)} /></Field>
              <Field label="Credit"><input value={l.credit} onChange={(e) => setLine(i, "credit", e.target.value)} /></Field>
              <Field label="Memo"><input value={l.memo} onChange={(e) => setLine(i, "memo", e.target.value)} /></Field>
            </Grid>
          ))}
          <p style={{ fontWeight: 700, color: dr.toFixed(2) === cr.toFixed(2) ? "#067647" : "#b42318" }}>Debit {inr(dr)} · Credit {inr(cr)}</p>
          <div className="bill-actions">
            <button onClick={() => setForm({ ...form, lines: [...form.lines, line()] })}>+ Line</button>
            <button disabled={act.busy} onClick={() => act.run(async () => {
              await post("/api/ledger/journals", { ...form, lines: form.lines.filter((l) => l.account_id).map((l) => ({ account_id: Number(l.account_id), debit: l.debit || "0", credit: l.credit || "0", memo: l.memo || null })) });
              setForm(null);
            }, "Journal sent for approval")}>Submit for approval</button>
            <button onClick={() => setForm(null)}>Cancel</button>
          </div>
        </section>
      )}
      <Card title="Journals (day book)" actions={hasRole("ACCOUNTS", "FINANCE_REVIEWER") && !form && <button className="primary" onClick={() => setForm({ entry_date: today(), voucher_type: "Journal", narration: "", idempotency_key: uid("JV"), lines: [line(), line()] })}>+ Manual journal</button>}>
        <div className="table-scroll"><table>
          <thead><tr><th>No.</th><th>Date</th><th>Type</th><th>Source</th><th>Reference</th><th>Narration</th><th style={{ textAlign: "right" }}>Amount</th><th>Status</th><th>Tally</th><th></th></tr></thead>
          <tbody>
            {list.data?.map((j) => (
              <Fragment key={j.id}>
                <tr onClick={() => setOpen(open === j.id ? null : j.id)} style={{ cursor: "pointer" }}>
                  <td>{j.entry_number || `#${j.id}`}</td><td>{niceDate(j.entry_date)}</td><td>{j.voucher_type}</td><td>{word(j.source_type)}</td>
                  <td>{j.source_reference || "-"}</td><td>{j.narration}</td><td style={{ textAlign: "right" }}>{inr(j.total_amount)}</td>
                  <td><Badge value={j.status} /></td><td><Badge value={j.sync_status} /></td>
                  <td onClick={(e) => e.stopPropagation()}>
                    {j.status === "PENDING_APPROVAL" && hasRole("APPROVER") && <div className="bill-actions">
                      <button onClick={() => act.run(() => post(`/api/ledger/journals/${j.id}/approve`), "Approved")}>Approve</button>
                      <button onClick={async () => { const reason = await askReason("Send this journal back?"); reason && act.run(() => post(`/api/ledger/journals/${j.id}/reject`, { reason }), "Rejected"); }}>Reject</button></div>}
                    {j.status === "APPROVED" && !j.reversed_by_id && !j.reversal_of_id && ["MANUAL", "OPENING", "VENDOR_BILL", "VENDOR_PAYMENT", "ADVANCE_APPLICATION"].includes(j.source_type) && hasRole("APPROVER", "FINANCE_REVIEWER") &&
                      <button onClick={async () => { const reason = await askReason("Reverse this entry?", "Reverse"); reason && act.run(() => post(`/api/ledger/journals/${j.id}/reverse`, { reversal_date: today(), reason }), "Reversed"); }}>Reverse</button>}
                  </td>
                </tr>
                {open === j.id && j.lines.map((l) => (
                  <tr key={`${j.id}-${l.line_no}`} style={{ background: "#f8faff", fontSize: 12 }}>
                    <td></td><td colSpan={4}>{l.account_code} {l.account_name}{l.party_ledger_name ? ` · ${l.party_ledger_name}` : ""}{l.bill_reference ? ` · ${l.bill_type} ${l.bill_reference}` : ""}</td>
                    <td>{l.memo}</td><td style={{ textAlign: "right" }}>{Number(l.debit) ? `Dr ${inr(l.debit)}` : `Cr ${inr(l.credit)}`}</td><td colSpan={3}></td>
                  </tr>
                ))}
              </Fragment>
            ))}
          </tbody>
        </table></div>
      </Card>
    </>
  );
}

export function Reports() {
  const [tab, setTab] = useState("Trial balance");
  const [asOf, setAsOf] = useState(today());
  const [from, setFrom] = useState(`${new Date().getMonth() >= 3 ? new Date().getFullYear() : new Date().getFullYear() - 1}-04-01`);
  const r = useLoad(() => {
    if (tab === "Trial balance") return get("/api/ledger/reports/trial-balance", { as_of: asOf });
    if (tab === "Profit & loss") return get("/api/ledger/reports/profit-loss", { date_from: from, date_to: asOf });
    if (tab === "Balance sheet") return get("/api/ledger/reports/balance-sheet", { as_of: asOf });
    if (tab === "Receivables ageing") return get("/api/reports/receivables-ageing", { as_of: asOf });
    if (tab === "GST output register") return get("/api/reports/gst-output-register", { date_from: from, date_to: asOf });
    if (tab === "TDS receivable") return get("/api/receipts/tds-receivable");
    return Promise.resolve(null);
  }, [tab, asOf, from]);
  const d = r.data;
  const clients = useLoad(() => get("/api/clients/"));
  const lines = (rows) => <Table rowKey="code" rows={rows} columns={[{ label: "Code", key: "code" }, { label: "Account", key: "name" }, { label: "Amount", right: true, render: (x) => inr(x.amount) }]} />;
  return (
    <>
      <Tabs tabs={["Trial balance", "Profit & loss", "Balance sheet", "Receivables ageing", "GST output register", "TDS receivable"]} value={tab} onChange={setTab} />
      <Grid cols={4}>
        {["Profit & loss", "GST output register"].includes(tab) && <Field label="From"><input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></Field>}
        <Field label={["Profit & loss", "GST output register"].includes(tab) ? "To" : "As of"}><input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} /></Field>
      </Grid>
      <Msg error={r.error} />
      {d && tab === "Trial balance" && (
        <Card title={`Trial balance — ${d.balanced ? "balanced" : "NOT BALANCED"}`}>
          <Table rowKey="code" rows={[...d.rows, { code: "", name: "Total", debit: d.total_debit, credit: d.total_credit }]} columns={[
            { label: "Code", key: "code" }, { label: "Account", key: "name" }, { label: "Type", render: (x) => word(x.type) },
            { label: "Debit", right: true, render: (x) => inr(x.debit) }, { label: "Credit", right: true, render: (x) => inr(x.credit) }]} />
        </Card>
      )}
      {d && tab === "Profit & loss" && (
        <Card title={`Net ${Number(d.net_profit) >= 0 ? "surplus" : "deficit"}: ${inr(d.net_profit)}`}>
          <h4>Income ({inr(d.total_income)})</h4>{lines(d.income)}
          <h4>Expenses ({inr(d.total_expenses)})</h4>{lines(d.expenses)}
        </Card>
      )}
      {d && tab === "Balance sheet" && (
        <Card title={`Balance sheet — ${d.balanced ? "balanced" : "NOT BALANCED"}`}>
          <h4>Assets ({inr(d.total_assets)})</h4>{lines(d.assets)}
          <h4>Liabilities</h4>{lines(d.liabilities)}
          <h4>Equity</h4>{lines(d.equity)}
          <p><strong>Liabilities + equity: {inr(d.total_liabilities_and_equity)}</strong></p>
        </Card>
      )}
      {d && tab === "Receivables ageing" && (
        <Card title="By client">
          <Table rowKey="client_id" rows={d.clients} columns={[{ label: "Client", key: "client_name" }, { label: "Cur", key: "currency" },
            ...["not_due", "1_30", "31_60", "61_90", "90_plus"].map((k) => ({ label: AGE[k], right: true, render: (x) => inr(x[k], x.currency) }))]} />
        </Card>
      )}
      {d && tab === "GST output register" && (
        <Card title={`Summary (INR): taxable ${inr(d.summary_inr.taxable)} · CGST ${inr(d.summary_inr.cgst)} · SGST ${inr(d.summary_inr.sgst)} · IGST ${inr(d.summary_inr.igst)}`}>
          <Table rowKey="number" rows={d.rows} columns={[{ label: "Type", render: (x) => word(x.doc_type) }, { label: "Section", key: "section" }, { label: "No.", key: "number" },
            { label: "Date", key: "date" }, { label: "Client", key: "client" }, { label: "GSTIN", key: "gstin" }, { label: "POS", key: "place_of_supply" },
            { label: "Taxable", right: true, render: (x) => inr(x.taxable, x.currency) }, { label: "CGST", right: true, render: (x) => inr(x.cgst, x.currency) },
            { label: "SGST", right: true, render: (x) => inr(x.sgst, x.currency) }, { label: "IGST", right: true, render: (x) => inr(x.igst, x.currency) }]} />
          <p style={{ fontSize: 12, color: "#667085" }}>Working register for GSTR-1. CA reviews before filing.</p>
        </Card>
      )}
      {d && tab === "TDS receivable" && (
        <Card title="TDS deducted by clients">
          <Table rowKey="receipt_number" rows={d} columns={[{ label: "Receipt", key: "receipt_number" }, { label: "Date", key: "receipt_date" },
            { label: "Client", render: (x) => clients.data?.find((c) => c.id === x.client_id)?.legal_name || x.client_id }, { label: "Section", key: "tds_section" }, { label: "UTR", key: "bank_reference" }, { label: "TDS", right: true, render: (x) => inr(x.tds_amount) }]} />
        </Card>
      )}
    </>
  );
}
