import { useState } from "react";
import { get, post } from "./api";
import { ask } from "../app/ask";
import { niceDate, word } from "../app/words";
import { Badge, Card, Field, Grid, Msg, Stat, Table, Tabs, inr, today, useAction, useLoad } from "./ui";
import { authFetch, API_BASE, fileUrl, hasRole, scopeQuery } from "../services/session";

const fyNow = () => { const d = new Date(); const y = d.getMonth() >= 3 ? d.getFullYear() : d.getFullYear() - 1; return `${y}-${String(y + 1).slice(-2)}`; };
const fyList = () => { const y = Number(fyNow().slice(0, 4)); return [y - 1, y, y + 1].map((x) => `${x}-${String(x + 1).slice(-2)}`); };
const tone = { MATCHED: "MATCHED", AMOUNT_MISMATCH: "REVIEW", PROBABLE: "PENDING", MISSING_IN_BOOKS: "OVERDUE", REVIEW: "REVIEW" };

export function Gstr2b() {
  const imports = useLoad(() => get("/api/gstr2b/imports"));
  const [sel, setSel] = useState(null);
  const [filter, setFilter] = useState("");
  const detail = useLoad(() => (sel ? get(`/api/gstr2b/imports/${sel}`, { status: filter }) : Promise.resolve(null)), [sel, filter]);
  const risk = useLoad(() => (sel ? get(`/api/gstr2b/imports/${sel}/books-not-in-2b`) : Promise.resolve(null)), [sel]);
  const act = useAction(async () => { await Promise.all([imports.reload(), detail.reload(), risk.reload()]); });

  const upload = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    act.run(async () => {
      const fd = new FormData();
      fd.append("file", file);
      const res = await authFetch(`${API_BASE}/api/gstr2b/upload?${scopeQuery()}`, { method: "POST", body: fd });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Upload failed");
      setSel(data.id);
    }, "GSTR-2B imported and matched");
    e.target.value = "";
  };
  const link = async (r) => {
    const bills = (await get("/api/payables/bills")).filter((b) => b.payment_status !== "CANCELLED");
    const x = await ask({ title: "Which of your bills is this?", text: `${r.supplier_name || r.supplier_gstin}, ${r.doc_no}, ${inr(r.taxable)} before tax`, ok: "Link", fields: [
      { name: "id", label: "Bill", type: "select", required: true, options: bills.map((b) => ({ value: b.id, label: `${b.vendor}, ${b.bill_number}, ${inr(b.total_amount)}` })) }] });
    x && act.run(() => post(`/api/gstr2b/rows/${r.id}/link`, { vendor_bill_id: Number(x.id) }), "Linked");
  };
  const s = detail.data?.summary || {};
  return (
    <>
      <Msg msg={act.msg} error={imports.error || detail.error} />
      <Card title="GSTR-2B imports" actions={hasRole("ACCOUNTS", "FINANCE_REVIEWER", "CA") && <label className="button-like" style={{ cursor: "pointer" }}>Upload GSTR-2B JSON<input type="file" accept=".json,application/json" onChange={upload} style={{ display: "none" }} /></label>}>
        <p style={{ color: "#667085", fontSize: 12 }}>Download the JSON from the GST portal (Returns → GSTR-2B → Download). This only compares: whether to claim ITC is the CA's decision.</p>
        <Table rows={imports.data} columns={[{ label: "Period", key: "period" }, { label: "GSTIN", key: "portal_gstin" }, { label: "Status", render: (r) => <Badge value={r.status} /> },
          { label: "Uploaded by", key: "uploaded_by" }, { label: "", render: (r) => <button onClick={() => setSel(r.id)}>Open</button> }]} />
      </Card>
      {detail.data && (
        <>
          <Grid cols={4}>
            <Stat label="ITC shown in 2B" value={inr(s.itc_in_2b)} />
            <Stat label="Matched to books" value={inr(s.itc_matched)} />
            <Stat label="Not matched" value={Object.entries(s.counts || {}).filter(([k]) => k !== "MATCHED").reduce((a, [, v]) => a + Number(v), 0)} />
            <Stat label="In books, not in 2B (ITC at risk)" value={inr(risk.data?.itc_at_risk)} />
          </Grid>
          <Card title={`Period ${detail.data.period}`} actions={<>
            <select value={filter} onChange={(e) => setFilter(e.target.value)}><option value="">All</option><option value="MATCHED">Matched</option><option value="AMOUNT_MISMATCH">Amount mismatch</option><option value="PROBABLE">Probable</option><option value="MISSING_IN_BOOKS">Missing in books</option></select>
            <button onClick={() => act.run(() => post(`/api/gstr2b/imports/${sel}/rematch`), "Matched again")}>Match again</button></>}>
            <Table rows={detail.data.rows} columns={[
              { label: "Supplier", render: (r) => `${r.supplier_name || ""} ${r.supplier_gstin}` }, { label: "Doc no.", key: "doc_no" }, { label: "Date", key: "doc_date" },
              { label: "Taxable", right: true, render: (r) => inr(r.taxable) }, { label: "Tax", right: true, render: (r) => inr(Number(r.igst) + Number(r.cgst) + Number(r.sgst)) },
              { label: "Result", render: (r) => <Badge value={tone[r.match_status] === "MATCHED" ? "MATCHED" : r.match_status} /> }, { label: "Note", render: (r) => r.resolution ? `${word(r.resolution)}: ${r.resolution_note || ""}` : r.note || "-" },
              { label: "", render: (r) => r.match_status !== "MATCHED" && hasRole("ACCOUNTS", "FINANCE_REVIEWER", "CA") && (
                <div className="bill-actions">
                  <button onClick={async () => { const x = await ask({ title: "What did you decide?", fields: [{ name: "resolution", label: "Decision", type: "select", required: true, value: "DISPUTED", options: [{ value: "DISPUTED", label: "Asked the supplier to correct it" }, { value: "ACCEPTED", label: "Accept as it is" }, { value: "IGNORED", label: "Ignore, not ours" }] }, { name: "note", label: "Note (optional)" }] }); x && act.run(() => post(`/api/gstr2b/rows/${r.id}/resolve`, x), "Saved"); }}>Resolve</button>
                  <button onClick={() => link(r)}>Link bill</button>
                </div>) },
            ]} />
          </Card>
          <Card title="In your books but not in this GSTR-2B">
            <Table rows={risk.data?.rows} empty="Every bill for the period appears in 2B" rowKey="vendor_bill_id" columns={[
              { label: "Vendor", key: "vendor_name" }, { label: "Bill no.", key: "bill_number" }, { label: "Date", key: "bill_date" }, { label: "ITC", right: true, render: (r) => inr(r.tax) }]} />
          </Card>
        </>
      )}
    </>
  );
}

export function Tds() {
  const [fy, setFy] = useState(fyNow());
  const [q, setQ] = useState(["Q4", "Q1", "Q2", "Q3"][Math.floor(new Date().getMonth() / 3)]);
  const [tab, setTab] = useState("Summary");
  const sum = useLoad(() => get("/api/tds/summary", { fy }), [fy]);
  const ded = useLoad(() => get("/api/tds/deductions", { fy, quarter: q }), [fy, q]);
  const ch = useLoad(() => get("/api/tds/challans", { fy }), [fy]);
  const act = useAction(async () => { await Promise.all([sum.reload(), ch.reload()]); });
  const [form, setForm] = useState(null);
  const startChallan = (sec = "") => setForm({ fy_code: fy, quarter: q, section: sec, bsr_code: "", challan_serial: "", deposit_date: today(), tax_amount: "" });
  const save = () => act.run(async () => { await post("/api/tds/challans", { ...form, tax_amount: form.tax_amount }); setForm(null); }, "Challan saved");
  const download = async () => {
    const res = await authFetch(`${API_BASE}/api/tds/export?${scopeQuery()}&fy=${fy}&quarter=${q}`);
    if (!res.ok) return act.setMsg({ ok: "", err: "Export failed" });
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a"); a.href = url; a.download = `26Q_${fy}_${q}.csv`; a.click(); URL.revokeObjectURL(url);
  };
  const file = async () => {
    const r = await ask({ title: `Mark ${q} return as filed`, ok: "Mark as filed", fields: [{ name: "token", label: "Acknowledgement number from TRACES", required: true }] });
    if (!r) return;
    const token = r.token;
    act.run(() => post("/api/tds/returns", { fy_code: fy, quarter: q, status: "FILED", token_number: token, filed_on: today() }), "Return marked as filed");
  };
  const cur = sum.data?.quarters?.find((x) => x.quarter === q);
  return (
    <>
      <Msg msg={act.msg} error={sum.error || ded.error} />
      <div className="bill-actions" style={{ marginBottom: 12 }}>
        <select value={fy} onChange={(e) => setFy(e.target.value)}>{fyList().map((x) => <option key={x}>{x}</option>)}</select>
        <select value={q} onChange={(e) => setQ(e.target.value)}>{["Q1", "Q2", "Q3", "Q4"].map((x) => <option key={x}>{x}</option>)}</select>
      </div>
      <Tabs tabs={["Summary", "Deductions", "Challans", "Return 26Q"]} value={tab} onChange={setTab} />
      {tab === "Summary" && (
        <Card title={`TDS on payments, FY ${fy}`}>
          <Table rows={sum.data?.quarters} rowKey="quarter" columns={[
            { label: "Quarter", render: (r) => `${r.quarter}, ${niceDate(r.range[0])} to ${niceDate(r.range[1])}` }, { label: "Deducted", right: true, render: (r) => inr(r.deducted) },
            { label: "Deposited", right: true, render: (r) => inr(r.deposited) }, { label: "Unpaid", right: true, render: (r) => <b style={{ color: Number(r.unpaid) > 0 ? "#b42318" : undefined }}>{inr(r.unpaid)}</b> },
            { label: "PAN issues", key: "pan_issues" }, { label: "Return", render: (r) => <Badge value={r.return_status} /> }, { label: "Return due", key: "filing_due" }]} />
        </Card>
      )}
      {tab === "Deductions" && (
        <Card title={`Deductions ${q}`} actions={<button onClick={download}>Download 26Q data (CSV)</button>}>
          <Table rows={ded.data} rowKey="bill_number" columns={[{ label: "Deductee", key: "deductee_name" }, { label: "PAN", render: (r) => r.pan || "MISSING" }, { label: "Section", key: "section" },
            { label: "Date", key: "deduction_date" }, { label: "Paid/credited", right: true, render: (r) => inr(r.amount_credited) }, { label: "TDS", right: true, render: (r) => inr(r.tds) },
            { label: "Deposit due", key: "deposit_due" }, { label: "Issue", render: (r) => r.issues[0] || "-" }]} />
        </Card>
      )}
      {tab === "Challans" && (<>
        <Card title="Deposit challans" actions={<button onClick={() => startChallan(cur?.sections?.find((s) => Number(s.unpaid) > 0)?.section || "")}>Record challan</button>}>
          {cur?.sections?.map((s) => <p key={s.section} style={{ margin: "2px 0" }}>{q} {s.section}: deducted {inr(s.deducted)}, deposited {inr(s.deposited)}, unpaid <b>{inr(s.unpaid)}</b></p>)}
          <Table rows={ch.data} columns={[{ label: "Quarter", key: "quarter" }, { label: "Section", key: "section" }, { label: "BSR", key: "bsr_code" }, { label: "Serial", key: "challan_serial" }, { label: "Date", key: "deposit_date" },
            { label: "Tax", right: true, render: (r) => inr(r.tax_amount) }, { label: "Interest", right: true, render: (r) => inr(r.interest) }]} />
        </Card>
        {form && (
          <section className="form-card"><h3>Record challan (from the bank / OLTAS receipt)</h3>
            <Grid cols={4}>
              <Field label="Quarter"><select value={form.quarter} onChange={(e) => setForm({ ...form, quarter: e.target.value })}>{["Q1", "Q2", "Q3", "Q4"].map((x) => <option key={x}>{x}</option>)}</select></Field>
              <Field label="Section (e.g. 194J)"><input value={form.section} onChange={(e) => setForm({ ...form, section: e.target.value })} /></Field>
              <Field label="BSR code (7 digits)"><input value={form.bsr_code} onChange={(e) => setForm({ ...form, bsr_code: e.target.value })} /></Field>
              <Field label="Challan serial (5 digits)"><input value={form.challan_serial} onChange={(e) => setForm({ ...form, challan_serial: e.target.value })} /></Field>
              <Field label="Deposit date"><input type="date" value={form.deposit_date} onChange={(e) => setForm({ ...form, deposit_date: e.target.value })} /></Field>
              <Field label="TDS amount"><input type="number" value={form.tax_amount} onChange={(e) => setForm({ ...form, tax_amount: e.target.value })} /></Field>
            </Grid>
            <div className="bill-actions"><button className="primary" onClick={save} disabled={act.busy}>Save</button><button onClick={() => setForm(null)}>Cancel</button></div>
          </section>
        )}
      </>)}
      {tab === "Return 26Q" && (
        <Card title={`Form 26Q, ${q} FY ${fy}`}>
          <p>Status: <Badge value={cur?.return_status} /> Due: {niceDate(cur?.filing_due)}. {cur?.token_number && `Token: ${cur.token_number}`}</p>
          <p style={{ color: "#667085", fontSize: 12 }}>The return itself is prepared and filed on the TRACES / e-filing utility using the CSV from the Deductions tab. Mark it filed here after you get the token. It is blocked until all deducted TDS is deposited.</p>
          <div className="bill-actions"><button onClick={download}>Download data (CSV)</button>{cur?.return_status !== "FILED" && <button onClick={file}>Mark as filed</button>}</div>
        </Card>
      )}
    </>
  );
}

export function Budgets() {
  const list = useLoad(() => get("/api/budgets"));
  const accounts = useLoad(() => get("/api/foundation/accounts"));
  const act = useAction(() => list.reload());
  const [form, setForm] = useState(null);
  const [sel, setSel] = useState(null);
  const [month, setMonth] = useState(today().slice(0, 7) + "-01");
  const va = useLoad(() => (sel ? get(`/api/budgets/${sel}/vs-actual`, { month }) : Promise.resolve(null)), [sel, month]);
  const pl = (accounts.data || []).filter((a) => ["INCOME", "EXPENSE"].includes(a.account_type) && a.is_active && !a.system_role);
  const startNew = () => setForm({ fy_code: fyNow(), name: "", lines: [{ account_id: "", annual_amount: "" }] });
  const setLine = (i, p) => setForm({ ...form, lines: form.lines.map((l, j) => (j === i ? { ...l, ...p } : l)) });
  const save = () => act.run(async () => {
    await post("/api/budgets", { fy_code: form.fy_code, name: form.name, lines: form.lines.filter((l) => l.account_id && l.annual_amount).map((l) => ({ account_id: Number(l.account_id), annual_amount: l.annual_amount })) });
    setForm(null);
  }, "Budget saved as DRAFT. A different person must approve it.");
  const flagColor = { OVER: "#b42318", WARNING: "#b54708", BELOW_TARGET: "#b54708" };
  return (
    <>
      <Msg msg={act.msg} error={list.error || va.error} />
      <Card title="Budgets" actions={<button className="primary" onClick={startNew}>New budget</button>}>
        <Table rows={list.data} columns={[{ label: "FY", key: "fy_code" }, { label: "Name", key: "name" }, { label: "Accounts", key: "accounts" }, { label: "Total", right: true, render: (r) => inr(r.total) },
          { label: "Status", render: (r) => <Badge value={r.status} /> },
          { label: "", render: (r) => (<div className="bill-actions">
            {r.status === "DRAFT" && hasRole("APPROVER", "FINANCE_REVIEWER") && <button onClick={() => act.run(() => post(`/api/budgets/${r.id}/approve`), "Approved")}>Approve</button>}
            {r.status !== "DRAFT" && <button onClick={() => setSel(r.id)}>Budget vs actual</button>}</div>) }]} />
      </Card>
      {form && (
        <section className="form-card"><h3>New budget (annual amount is spread evenly over 12 months)</h3>
          <Grid cols={2}>
            <Field label="Financial year"><select value={form.fy_code} onChange={(e) => setForm({ ...form, fy_code: e.target.value })}>{fyList().map((x) => <option key={x}>{x}</option>)}</select></Field>
            <Field label="Name"><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
          </Grid>
          {form.lines.map((l, i) => (
            <Grid key={i} cols={2}>
              <Field label="Account"><select value={l.account_id} onChange={(e) => setLine(i, { account_id: e.target.value })}><option value="">Select</option>{pl.map((a) => <option key={a.id} value={a.id}>{a.code} {a.name}</option>)}</select></Field>
              <Field label="Annual amount"><input type="number" value={l.annual_amount} onChange={(e) => setLine(i, { annual_amount: e.target.value })} /></Field>
            </Grid>))}
          <div className="bill-actions"><button onClick={() => setForm({ ...form, lines: [...form.lines, { account_id: "", annual_amount: "" }] })}>Add account</button><button className="primary" onClick={save} disabled={act.busy || !form.name}>Save draft</button><button onClick={() => setForm(null)}>Cancel</button></div>
        </section>
      )}
      {va.data && (
        <Card title={`${va.data.budget.name}: budget vs actual`} actions={<><input type="month" value={month.slice(0, 7)} onChange={(e) => setMonth(e.target.value + "-01")} />
          <button onClick={() => act.run(async () => { const r = await post(`/api/budgets/${sel}/check`, {}, { month }); return r; }, "Checked: overspends are listed on Home")}>Raise alerts</button></>}>
          <Table rows={va.data.rows} rowKey="account_id" columns={[{ label: "Account", render: (r) => `${r.code} ${r.name}` }, { label: "Budget (month)", right: true, render: (r) => inr(r.budget_month) }, { label: "Actual (month)", right: true, render: (r) => inr(r.actual_month) },
            { label: "Budget YTD", right: true, render: (r) => inr(r.budget_ytd) }, { label: "Actual YTD", right: true, render: (r) => inr(r.actual_ytd) }, { label: "Variance", right: true, render: (r) => inr(r.variance_ytd) },
            { label: "Used", render: (r) => (r.used_pct == null ? "-" : `${r.used_pct}%`) }, { label: "Flag", render: (r) => <b style={{ color: flagColor[r.flag] }}>{word(r.flag)}</b> }]} />
        </Card>
      )}
    </>
  );
}
