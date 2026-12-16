import { useState } from "react";
import { call, get, patch, post } from "./api";
import { Badge, Card, Field, Grid, Msg, Table, Tabs, inr, useAction, useLoad } from "./ui";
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
    const bank = prompt(`Bank account id (${banks.map((b) => `${b.id}=${b.name}`).join(", ")})`);
    if (!bank) return;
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
  const bankId = bank || banks[0]?.id;
  const lines = useLoad(() => (bankId ? get("/api/banking/lines", { bank_account_id: bankId }) : Promise.resolve([])), [bankId]);
  const summary = useLoad(() => (bankId ? get("/api/banking/reconciliation-summary", { bank_account_id: bankId }) : Promise.resolve(null)), [bankId]);
  const act = useAction(async () => { await lines.reload(); await summary.reload(); });
  const upload = (file) => act.run(() => {
    const f = new FormData();
    f.append("bank_account_id", bankId);
    f.append("file", file);
    return call("POST", "/api/banking/statements/import", undefined, { form: f });
  }, "Statement imported");
  return (
    <>
      <Msg msg={act.msg} error={lines.error} />
      <Grid cols={4}>
        <Field label="Bank account"><select value={bankId || ""} onChange={(e) => setBank(e.target.value)}>{banks.map((b) => <option key={b.id} value={b.id}>{b.code} {b.name}</option>)}</select></Field>
        <Field label="Import CSV (date, description, reference, withdrawal, deposit, balance)"><input type="file" accept=".csv" onChange={(e) => e.target.files[0] && upload(e.target.files[0])} /></Field>
        <Field label=" "><button onClick={() => act.run(() => post("/api/banking/reconcile/auto", undefined, { bank_account_id: bankId }), "Suggestions ready — review and confirm")}>Auto-suggest matches</button></Field>
      </Grid>
      {summary.data && <p>Book balance <strong>{inr(summary.data.book_balance)}</strong> · statement balance <strong>{inr(summary.data.statement_balance)}</strong> · {summary.data.statement_items_not_in_books.length} bank lines not in books · {summary.data.book_items_not_in_statement.length} book entries not in statement</p>}
      <Card title="Statement lines">
        <Table rows={lines.data} columns={[
          { label: "Date", key: "txn_date" }, { label: "Description", key: "description" }, { label: "Ref", key: "reference" },
          { label: "Withdrawal", right: true, render: (r) => (Number(r.withdrawal) ? inr(r.withdrawal) : "") },
          { label: "Deposit", right: true, render: (r) => (Number(r.deposit) ? inr(r.deposit) : "") },
          { label: "Status", render: (r) => <><Badge value={r.status} /> {r.match_method}</> },
          { label: "", render: (r) => (
            <div className="bill-actions">
              {r.status === "UNMATCHED" && hasRole("ACCOUNTS", "FINANCE_REVIEWER") && <button onClick={() => { const id = prompt("Journal line ID to match (see book items below)"); id && act.run(() => post(`/api/banking/lines/${r.id}/match`, { journal_line_id: Number(id) }), "Suggested"); }}>Match…</button>}
              {r.status === "SUGGESTED" && hasRole("FINANCE_REVIEWER", "APPROVER") && <button onClick={() => act.run(() => post(`/api/banking/lines/${r.id}/confirm`), "Matched")}>Confirm</button>}
              {r.status !== "UNMATCHED" && hasRole("FINANCE_REVIEWER", "APPROVER") && <button onClick={() => act.run(() => post(`/api/banking/lines/${r.id}/unmatch`), "Unmatched")}>Unmatch</button>}
            </div>) },
        ]} />
      </Card>
      <Card title="Book entries not yet in a statement">
        <Table rowKey="journal_line_id" rows={summary.data?.book_items_not_in_statement} columns={[
          { label: "Journal line ID", key: "journal_line_id" }, { label: "Date", key: "date" }, { label: "Ref", key: "reference" },
          { label: "Receipt (Dr)", right: true, render: (r) => (Number(r.debit) ? inr(r.debit) : "") }, { label: "Payment (Cr)", right: true, render: (r) => (Number(r.credit) ? inr(r.credit) : "") }]} />
      </Card>
    </>
  );
}

export function Compliance() {
  const [tab, setTab] = useState("Upcoming");
  const obligations = useLoad(() => get("/api/compliance/obligations"));
  const tasks = useLoad(() => get("/api/compliance/tasks", tab === "Upcoming" ? { upcoming_days: 45 } : {}), [tab]);
  const act = useAction(async () => { await obligations.reload(); await tasks.reload(); });
  const update = (t) => {
    const filing = prompt("Filing reference (ARN/SRN/ack)", t.filing_reference || "");
    const pay = t.requires_payment ? prompt("Payment reference (challan/CIN)", t.payment_reference || "") : null;
    act.run(() => patch(`/api/compliance/tasks/${t.id}`, { filing_reference: filing || null, payment_reference: pay || null, status: "CLOSED" }), "Closed with evidence");
  };
  return (
    <>
      <Msg msg={act.msg} error={tasks.error} />
      <Tabs tabs={["Upcoming", "All tasks", "Obligations"]} value={tab} onChange={setTab} />
      {tab !== "Obligations" && (
        <Card title="Compliance tasks" actions={<button onClick={() => act.run(() => post("/api/compliance/tasks/generate"), "Tasks generated")}>Generate next 3 months</button>}>
          <Table rows={tasks.data} columns={[
            { label: "Obligation", key: "obligation_name" }, { label: "Period", key: "period_label" }, { label: "Due", key: "due_date" },
            { label: "Days", render: (r) => (r.status === "CLOSED" ? "" : r.days_left) }, { label: "Owner", key: "owner_role" },
            { label: "Status", render: (r) => <Badge value={r.days_left < 0 && r.status !== "CLOSED" ? "OVERDUE" : r.status} /> },
            { label: "Evidence", render: (r) => [r.filing_reference, r.payment_reference].filter(Boolean).join(" / ") || "-" },
            { label: "", render: (r) => r.status !== "CLOSED" && <button onClick={() => update(r)}>Close with evidence</button> },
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
      <Card title="Connectors (Windows PC running TallyPrime)" actions={hasRole("ADMIN") && <button onClick={() => { const name = prompt("Connector name"); name && act.run(async () => setToken((await post("/api/integrations/tally/connectors", { name })).token), "Connector created"); }}>+ Connector</button>}>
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

export function Governance() {
  const [tab, setTab] = useState("Open exceptions");
  const exc = useLoad(() => get("/api/governance/exceptions", { status: tab === "Open exceptions" ? "OPEN" : "ALL" }), [tab]);
  const audit = useLoad(() => (tab === "Audit log" && hasRole("AUDITOR", "FINANCE_REVIEWER", "APPROVER", "CA") ? get("/api/governance/audit", { limit: 300 }) : Promise.resolve([])), [tab]);
  const act = useAction(() => exc.reload());
  return (
    <>
      <Msg msg={act.msg} error={exc.error || audit.error} />
      <Tabs tabs={["Open exceptions", "All exceptions", "Audit log"]} value={tab} onChange={setTab} />
      {tab !== "Audit log" && (
        <Card title="Finance exceptions">
          <Table rows={exc.data} columns={[{ label: "When", render: (r) => new Date(r.created_at).toLocaleString("en-IN") }, { label: "Severity", render: (r) => <Badge value={r.severity} /> },
            { label: "Code", key: "code" }, { label: "Message", key: "message" }, { label: "Owner", key: "owner_role" }, { label: "Status", render: (r) => <Badge value={r.status} /> },
            { label: "", render: (r) => r.status === "OPEN" && <button onClick={() => { const note = prompt("Resolution note"); note && act.run(() => post(`/api/governance/exceptions/${r.id}/resolve`, { status: "RESOLVED", note }), "Resolved"); }}>Resolve</button> }]} />
        </Card>
      )}
      {tab === "Audit log" && (
        <Card title="Audit log (append-only)">
          <Table rows={audit.data} columns={[{ label: "When", render: (r) => new Date(r.created_at).toLocaleString("en-IN") }, { label: "Who", key: "actor" },
            { label: "Action", key: "action" }, { label: "Entity", render: (r) => `${r.entity_type} ${r.entity_id ?? ""}` },
            { label: "Details", render: (r) => <code style={{ fontSize: 10 }}>{JSON.stringify(r.details).slice(0, 160)}</code> }]} />
        </Card>
      )}
    </>
  );
}
