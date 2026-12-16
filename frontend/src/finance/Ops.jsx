import { useState } from "react";
import { call, get, patch, post } from "./api";
import { ask } from "../app/ask";
import { actionWord, niceDate, niceTime, word } from "../app/words";
import { Badge, Card, Field, Grid, Msg, Table, Tabs, inr, today, useAction, useLoad } from "./ui";
import { hasRole } from "../services/session";

export function PayablesPosting() {
  const bills = useLoad(() => get("/api/payables/bills"));
  const reqs = useLoad(() => get("/api/payables-posting"));
  const accounts = useLoad(() => get("/api/foundation/accounts"));
  const [form, setForm] = useState(null);
  const act = useAction(async () => { await bills.reload(); await reqs.reload(); });
  const requested = new Set((reqs.data || []).filter((r) => r.kind === "BILL" && !["REJECTED", "REVERSED"].includes(r.status)).map((r) => r.vendor_bill_id));
  const debitAccounts = (accounts.data || []).filter((a) => ["EXPENSE", "ASSET"].includes(a.account_type) && !a.system_role && !a.is_bank);
  const banks = (accounts.data || []).filter((a) => a.is_bank);
  const payBill = async (bill) => {
    const detail = await get(`/api/payables/bills/${bill.id}`);
    const pays = (detail.payments || []).filter((p) => !p.journal_id);
    if (!pays.length) return act.setMsg({ ok: "", err: "No unposted payments on this bill" });
    const r = await ask({ title: "Paid from which bank account?", ok: "Send for approval", fields: [{ name: "bank", label: "Bank account", type: "select", required: true, value: banks[0]?.id, options: banks.map((b) => ({ value: b.id, label: b.name })) }] });
    if (!r) return;
    const bank = r.bank;
    for (const p of pays) await act.run(() => post(`/api/payables-posting/payments/${p.id}`, { bank_account_id: Number(bank) }), "Payment posting sent for approval");
  };
  return (
    <>
      <Msg msg={act.msg} error={bills.error} />
      {form && (
        <section className="form-card">
          <h3>Book vendor bill {form.bill.bill_number} · {form.bill.vendor} · tax {inr(form.bill.tax_amount)}</h3>
          <Grid cols={4}>
            <Field label="Expense / asset account"><select value={form.expense_account_id} onChange={(e) => setForm({ ...form, expense_account_id: e.target.value })}><option value="">Select</option>{debitAccounts.map((a) => <option key={a.id} value={a.id}>{a.code} {a.name}</option>)}</select></Field>
            <Field label="Cost centre"><input value={form.cost_centre} onChange={(e) => setForm({ ...form, cost_centre: e.target.value })} /></Field>
            <Field label="CGST"><input value={form.cgst} onChange={(e) => setForm({ ...form, cgst: e.target.value })} /></Field>
            <Field label="SGST"><input value={form.sgst} onChange={(e) => setForm({ ...form, sgst: e.target.value })} /></Field>
            <Field label="IGST"><input value={form.igst} onChange={(e) => setForm({ ...form, igst: e.target.value })} /></Field>
            <Field label="TDS to deduct"><input value={form.tds_amount} onChange={(e) => setForm({ ...form, tds_amount: e.target.value })} /></Field>
            <Field label="TDS section"><input value={form.tds_section} onChange={(e) => setForm({ ...form, tds_section: e.target.value })} /></Field>
          </Grid>
          <div className="bill-actions">
            <button disabled={act.busy} onClick={() => act.run(async () => {
              const { bill, ...b } = form;
              await post(`/api/payables-posting/bills/${bill.id}`, { ...b, expense_account_id: Number(b.expense_account_id), cgst: b.cgst || "0", sgst: b.sgst || "0", igst: b.igst || "0", tds_amount: b.tds_amount || "0", tds_section: b.tds_section || null, cost_centre: b.cost_centre || null });
              setForm(null);
            }, "Posting sent for approval")}>Submit for approval</button>
            <button onClick={() => setForm(null)}>Cancel</button>
          </div>
        </section>
      )}
      <Card title="Vendor bills → books">
        <Table rows={bills.data} columns={[
          { label: "Bill", key: "bill_number" }, { label: "Vendor", key: "vendor" }, { label: "Date", key: "bill_date" },
          { label: "Total", right: true, render: (r) => inr(r.total_amount) }, { label: "TDS", right: true, render: (r) => inr(r.tds_amount) },
          { label: "Books", render: (r) => <Badge value={r.journal_id ? "POSTED" : requested.has(r.id) ? "PENDING_APPROVAL" : "NOT_POSTED"} /> },
          { label: "", render: (r) => hasRole("ACCOUNTS", "FINANCE_REVIEWER") && (
            <div className="bill-actions">
              {!r.journal_id && !requested.has(r.id) && r.payment_status !== "CANCELLED" && <button onClick={() => setForm({ bill: r, expense_account_id: "", cost_centre: "", cgst: "", sgst: "", igst: "", tds_amount: "", tds_section: "" })}>Book</button>}
              {r.journal_id && <button onClick={() => payBill(r)}>Post payments</button>}
            </div>) },
        ]} />
      </Card>
      <Card title="Posting requests">
        <Table rows={reqs.data} columns={[
          { label: "#", key: "id" }, { label: "Kind", key: "kind" }, { label: "Bill", key: "vendor_bill_id" }, { label: "Payment", key: "vendor_payment_id" },
          { label: "TDS", right: true, render: (r) => inr(r.tds_amount) }, { label: "By", key: "created_by" }, { label: "Status", render: (r) => <Badge value={r.status} /> },
          { label: "", render: (r) => r.status === "PENDING_APPROVAL" && hasRole("APPROVER") && (
            <div className="bill-actions"><button onClick={() => act.run(() => post(`/api/payables-posting/${r.id}/approve`), "Posted to books")}>Approve</button>
              <button onClick={() => act.run(() => post(`/api/payables-posting/${r.id}/reject`), "Rejected")}>Reject</button></div>) },
        ]} />
      </Card>
    </>
  );
}

export function Banking() {
  const accounts = useLoad(() => get("/api/foundation/accounts"));
  const banks = (accounts.data || []).filter((a) => a.is_bank);
  const [bank, setBank] = useState("");
  const [tab, setTab] = useState("To do");
  const bankId = bank || banks[0]?.id;
  const lines = useLoad(() => (bankId ? get("/api/banking/lines", { bank_account_id: bankId }) : Promise.resolve([])), [bankId]);
  const summary = useLoad(() => (bankId ? get("/api/banking/reconciliation-summary", { bank_account_id: bankId }) : Promise.resolve(null)), [bankId]);
  const act = useAction(async () => { await lines.reload(); await summary.reload(); });
  const canPrepare = hasRole("ACCOUNTS", "FINANCE_REVIEWER");
  const canConfirm = hasRole("FINANCE_REVIEWER", "APPROVER");
  const suggest = () => post("/api/banking/reconcile/auto", undefined, { bank_account_id: bankId });
  const upload = (file) => act.run(async () => {
    const f = new FormData();
    f.append("bank_account_id", bankId);
    f.append("file", file);
    const r = await call("POST", "/api/banking/statements/import", undefined, { form: f });
    await suggest();
    return r;
  }, "Statement added and matches suggested");

  const book = summary.data?.book_items_not_in_statement || [];
  const entry = (id) => book.find((b) => b.journal_line_id === id);
  const all = lines.data || [];
  const suggested = all.filter((l) => l.status === "SUGGESTED");
  const todo = all.filter((l) => l.status !== "MATCHED");
  const amountOf = (l) => Number(l.deposit) || Number(l.withdrawal);
  const taken = new Set(suggested.map((l) => l.journal_line_id));

  const find = async (l) => {
    const same = book.filter((b) => !taken.has(b.journal_line_id) && Number(Number(l.deposit) ? b.debit : b.credit) === amountOf(l));
    if (!same.length) return act.setMsg({ ok: "", err: `No entry of ${inr(amountOf(l))} is waiting in your books. Record the ${Number(l.deposit) ? "money received" : "payment"} first. If the bank took charges, record those too.` });
    const r = await ask({ title: "Which entry is this?", text: `${l.description || "Bank line"}, ${inr(amountOf(l))}`, ok: "Match", fields: [
      { name: "id", label: "Entry in your books", type: "select", required: true, value: same.length === 1 ? same[0].journal_line_id : "", options: same.map((b) => ({ value: b.journal_line_id, label: `${niceDate(b.date)}, ${b.reference || "no reference"}` })) }] });
    r && act.run(() => post(`/api/banking/lines/${l.id}/match`, { journal_line_id: Number(r.id) }), "Match suggested. A reviewer confirms it.");
  };
  const confirmAll = () => act.run(async () => { for (const l of suggested) await post(`/api/banking/lines/${l.id}/confirm`); }, "All matches confirmed");

  if (accounts.data && !banks.length) return <Card title="Bank"><p>Add a bank account first, in Settings, Company setup, Chart of accounts.</p></Card>;
  return (
    <>
      <Msg msg={act.msg} error={lines.error} />
      <div className="nx-row">
        {banks.length > 1 && <label className="nx-field">Bank account<select value={bankId || ""} onChange={(e) => setBank(e.target.value)}>{banks.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></label>}
        {canPrepare && <label className="button-like primary">Upload bank statement (CSV)<input type="file" accept=".csv" disabled={act.busy} onChange={(e) => { e.target.files[0] && upload(e.target.files[0]); e.target.value = ""; }} /></label>}
        {canPrepare && todo.some((l) => l.status === "UNMATCHED") && <button type="button" disabled={act.busy} onClick={() => act.run(suggest, "Looked for matches")}>Look for matches</button>}
        {canConfirm && suggested.length > 1 && <button type="button" disabled={act.busy} onClick={confirmAll}>Confirm all {suggested.length}</button>}
      </div>
      <p className="nx-muted">The CSV needs these columns: date, description, reference, withdrawal, deposit, balance.</p>
      {summary.data && (
        <div className="nx-figures">
          <div><span>In your books</span><strong>{inr(summary.data.book_balance)}</strong></div>
          <div><span>On the statement</span><strong>{summary.data.statement_balance == null ? "No balance yet" : inr(summary.data.statement_balance)}</strong></div>
          <div><span>Still to match</span><strong>{todo.length}</strong></div>
        </div>
      )}
      <Tabs tabs={["To do", "Matched", "In books, not on statement"]} value={tab} onChange={setTab} />
      {tab === "To do" && (
        <section className="table-card nx-match">
          {!todo.length && <p>{all.length ? "Everything is matched." : "Upload a bank statement to begin."}</p>}
          {todo.map((l) => {
            const b = entry(l.journal_line_id);
            return (
              <div key={l.id} className="nx-match-row">
                <div><strong>{l.description || l.reference || "Bank line"}</strong><span>{niceDate(l.txn_date)}{l.reference ? `, ${l.reference}` : ""}</span></div>
                <div className="nx-amount">{Number(l.deposit) ? "+ " : "− "}{inr(amountOf(l))}</div>
                <div>{l.status === "SUGGESTED" ? <><strong>{b?.reference || "Entry in your books"}</strong><span>{b ? niceDate(b.date) : ""}, {l.match_method === "REFERENCE" ? "reference matches" : l.match_method === "MANUAL" ? "chosen by hand" : "amount and date match"}</span></> : <span>No match yet</span>}</div>
                <div className="bill-actions">
                  {l.status === "UNMATCHED" && canPrepare && <button type="button" onClick={() => find(l)}>Find match</button>}
                  {l.status === "SUGGESTED" && canConfirm && <><button type="button" className="primary" disabled={act.busy} onClick={() => act.run(() => post(`/api/banking/lines/${l.id}/confirm`), "Matched")}>Confirm</button><button type="button" onClick={() => act.run(() => post(`/api/banking/lines/${l.id}/unmatch`), "Match removed")}>Not this</button></>}
                </div>
              </div>);
          })}
        </section>
      )}
      {tab === "Matched" && (
        <Card title="Matched lines">
          <Table rows={all.filter((l) => l.status === "MATCHED")} columns={[
            { label: "Date", render: (r) => niceDate(r.txn_date) }, { label: "Description", key: "description" }, { label: "Reference", key: "reference" },
            { label: "Amount", right: true, render: (r) => `${Number(r.deposit) ? "+ " : "− "}${inr(amountOf(r))}` }, { label: "Confirmed by", key: "matched_by" },
            { label: "", render: (r) => canConfirm && <button type="button" onClick={() => act.run(() => post(`/api/banking/lines/${r.id}/unmatch`), "Match removed")}>Undo</button> }]} />
        </Card>
      )}
      {tab === "In books, not on statement" && (
        <Card title="In your books, not on a statement yet">
          <Table rowKey="journal_line_id" rows={book} columns={[{ label: "Date", render: (r) => niceDate(r.date) }, { label: "Reference", key: "reference" },
            { label: "Money in", right: true, render: (r) => (Number(r.debit) ? inr(r.debit) : "") }, { label: "Money out", right: true, render: (r) => (Number(r.credit) ? inr(r.credit) : "") }]} />
        </Card>
      )}
    </>
  );
}

export function Compliance() {
  const [tab, setTab] = useState("Upcoming");
  const obligations = useLoad(() => get("/api/compliance/obligations"));
  const tasks = useLoad(() => get("/api/compliance/tasks", tab === "Upcoming" ? { upcoming_days: 45 } : {}), [tab]);
  const act = useAction(async () => { await obligations.reload(); await tasks.reload(); });
  const update = async (t) => {
    const r = await ask({ title: `Mark ${t.obligation_name} as done`, text: "Keep the proof with it, so anyone can check later.", ok: "Mark as done", fields: [
      { name: "filing", label: "Filing number (ARN, SRN or acknowledgement)", value: t.filing_reference || "", required: !t.requires_payment },
      ...(t.requires_payment ? [{ name: "pay", label: "Payment number (challan or CIN)", value: t.payment_reference || "", required: true }] : [])] });
    if (!r) return;
    act.run(() => patch(`/api/compliance/tasks/${t.id}`, { filing_reference: r.filing || null, payment_reference: r.pay || null, status: "CLOSED" }), "Marked as done");
  };
  return (
    <>
      <Msg msg={act.msg} error={tasks.error} />
      <Tabs tabs={["Upcoming", "All tasks", "Obligations"]} value={tab} onChange={setTab} />
      {tab !== "Obligations" && (
        <Card title="Compliance tasks" actions={<button onClick={() => act.run(() => post("/api/compliance/tasks/generate"), "Tasks generated")}>Generate next 3 months</button>}>
          <Table rows={tasks.data} columns={[
            { label: "Obligation", key: "obligation_name" }, { label: "Period", key: "period_label" }, { label: "Due", key: "due_date" },
            { label: "Days", render: (r) => (r.status === "CLOSED" ? "" : r.days_left) }, { label: "Who", render: (r) => word(r.owner_role) },
            { label: "Status", render: (r) => <Badge value={r.days_left < 0 && r.status !== "CLOSED" ? "OVERDUE" : r.status} /> },
            { label: "Evidence", render: (r) => [r.filing_reference, r.payment_reference].filter(Boolean).join(" / ") || "-" },
            { label: "", render: (r) => r.status !== "CLOSED" && <button onClick={() => update(r)}>Mark as done</button> },
          ]} />
        </Card>
      )}
      {tab === "Obligations" && (
        <Card title="Obligations (CA confirms each one)" actions={hasRole("ADMIN", "CA") && <button onClick={() => act.run(() => post("/api/compliance/obligations/load-baseline"), "Baseline loaded (inactive)")}>Load baseline calendar</button>}>
          <Table rows={obligations.data} columns={[
            { label: "Code", key: "code" }, { label: "Name", key: "name" }, { label: "Authority", key: "authority" },
            { label: "Schedule", render: (r) => (r.schedule.type === "MONTHLY" ? `Monthly, day ${r.schedule.day}` : r.schedule.dates.map(([m, d]) => `${d}/${m}`).join(", ")) },
            { label: "Applicable", render: (r) => <Badge value={r.applicable ? "APPROVED" : "PENDING"} /> }, { label: "Confirmed by", key: "confirmed_by" },
            { label: "", render: (r) => hasRole("CA") && <button onClick={() => act.run(() => post(`/api/compliance/obligations/${r.id}/confirm`, { applicable: !r.applicable }), "Updated")}>{r.applicable ? "Mark not applicable" : "Confirm applicable"}</button> },
          ]} />
        </Card>
      )}
    </>
  );
}

export function TallySync() {
  const out = useLoad(() => get("/api/integrations/tally/outbox"));
  const conns = useLoad(() => get("/api/integrations/tally/connectors"));
  const act = useAction(async () => { await out.reload(); await conns.reload(); });
  const [token, setToken] = useState(null);
  return (
    <>
      <Msg msg={act.msg} error={out.error} />
      {token && <div className="success-message">Connector token (shown once — paste into connector.ini): <code style={{ userSelect: "all" }}>{token}</code></div>}
      <Card title="Connectors (Windows PC running TallyPrime)" actions={hasRole("ADMIN") && <button onClick={async () => { const r = await ask({ title: "Connect a Tally computer", ok: "Create", fields: [{ name: "name", label: "Name for this computer", required: true, min: 2 }] }); r && act.run(async () => setToken((await post("/api/integrations/tally/connectors", { name: r.name })).token), "Connection created"); }}>+ Connector</button>}>
        <Table rows={conns.data} columns={[{ label: "Name", key: "name" }, { label: "Active", render: (r) => <Badge value={r.is_active ? "APPROVED" : "REJECTED"} /> },
          { label: "Last seen", key: "last_seen_at" }, { label: "Tally version", key: "tally_version" },
          { label: "", render: (r) => r.is_active && hasRole("ADMIN") && <button onClick={() => act.run(() => post(`/api/integrations/tally/connectors/${r.id}/revoke`), "Revoked")}>Revoke</button> }]} />
      </Card>
      <Card title="Voucher outbox" actions={<button onClick={out.reload}>Refresh</button>}>
        <Table rows={out.data} columns={[{ label: "Reference", key: "external_reference" }, { label: "Type", key: "voucher_type" }, { label: "Journal", key: "journal_id" },
          { label: "Status", render: (r) => <Badge value={r.status} /> }, { label: "Attempts", key: "attempts" }, { label: "Tally No.", key: "tally_voucher_number" },
          { label: "Error", key: "last_error" },
          { label: "", render: (r) => ["FAILED", "UNCERTAIN", "REVIEW"].includes(r.status) && hasRole("ACCOUNTS", "FINANCE_REVIEWER") &&
            <button onClick={() => act.run(() => post(`/api/integrations/tally/outbox/${r.id}/retry`), r.status === "FAILED" ? "Re-queued" : "Queued for reconcile-then-post")}>{r.status === "FAILED" ? "Retry" : "Reconcile"}</button> }]} />
        <p style={{ fontSize: 12, color: "#667085" }}>UNCERTAIN/REVIEW items are never re-posted blindly: the connector first searches Tally for the reference.</p>
      </Card>
    </>
  );
}

function SelfApproved() {
  const [month, setMonth] = useState(today().slice(0, 7));
  const list = useLoad(() => get("/api/governance/self-approved", { month }), [month]);
  return (
    <Card title="Approved by the person who made them" actions={<input type="month" aria-label="Month" value={month} onChange={(e) => e.target.value && setMonth(e.target.value)} />}>
      <Msg error={list.error} />
      <p className="nx-muted">Only happens when solo approval is on. Give this list to your CA every month.</p>
      <Table rows={list.data} empty="None this month" columns={[{ label: "When", render: (r) => niceTime(r.created_at) }, { label: "Who", key: "actor" }, { label: "What", render: (r) => word(r.details?.type) },
        { label: "Amount or name", render: (r) => (r.details?.amount ? inr(r.details.amount) : r.details?.contract || r.details?.budget || r.details?.proforma || "-") }]} />
    </Card>
  );
}

export function Governance({ only }) {
  const [tab, setTab] = useState(only === "activity" ? "Audit log" : "Open exceptions");
  const exc = useLoad(() => get("/api/governance/exceptions", { status: tab === "Open exceptions" ? "OPEN" : "ALL" }), [tab]);
  const audit = useLoad(() => (tab === "Audit log" && hasRole("AUDITOR", "FINANCE_REVIEWER", "APPROVER", "CA") ? get("/api/governance/audit", { limit: 300 }) : Promise.resolve([])), [tab]);
  const act = useAction(() => exc.reload());
  return (
    <>
      <Msg msg={act.msg} error={exc.error || audit.error} />
      {!only && <Tabs tabs={["Open exceptions", "All exceptions", "Audit log"]} value={tab} onChange={setTab} />}
      {only === "problems" && <Tabs tabs={["Open exceptions", "All exceptions"]} value={tab} onChange={setTab} names={{ "Open exceptions": "To fix", "All exceptions": "All" }} />}
      {only === "activity" && <Tabs tabs={["Audit log", "Self-approved"]} value={tab} onChange={setTab} names={{ "Audit log": "Everything" }} />}
      {tab === "Self-approved" && <SelfApproved />}
      {tab.includes("exceptions") && (
        <Card title="Finance exceptions">
          <Table rows={exc.data} columns={[{ label: "When", render: (r) => niceTime(r.created_at) }, { label: "Severity", render: (r) => <Badge value={r.severity} /> },
            { label: "Code", key: "code" }, { label: "Message", key: "message" }, { label: "Who", render: (r) => word(r.owner_role) }, { label: "Status", render: (r) => <Badge value={r.status} /> },
            { label: "", render: (r) => r.status === "OPEN" && <button onClick={async () => { const x = await ask({ title: "How was this fixed?", text: r.message, ok: "Mark as fixed", fields: [{ name: "note", label: "Note", type: "textarea", required: true }] }); x && act.run(() => post(`/api/governance/exceptions/${r.id}/resolve`, { status: "RESOLVED", note: x.note }), "Marked as fixed"); }}>Mark as fixed</button> }]} />
        </Card>
      )}
      {tab === "Audit log" && (
        <Card title="Audit log (append-only)">
          <Table rows={audit.data} columns={[{ label: "When", render: (r) => niceTime(r.created_at) }, { label: "Who", key: "actor" },
            { label: "Action", render: (r) => actionWord(r.action) }, { label: "Entity", render: (r) => `${word(r.entity_type.toUpperCase())} ${r.entity_id ?? ""}` },
            { label: "Details", render: (r) => <code style={{ fontSize: 10 }}>{JSON.stringify(r.details).slice(0, 160)}</code> }]} />
        </Card>
      )}
    </>
  );
}
