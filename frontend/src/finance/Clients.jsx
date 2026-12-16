import { useState } from "react";
import { call, get, post, put } from "./api";
import { Badge, Card, Msg, Table, useAction, useLoad } from "./ui";
import { hasRole } from "../services/session";

export const DOC_TYPES = ["PAN", "GST Certificate", "Incorporation Certificate", "Contract", "Other"];

export function Step({ done, title, children }) {
  return (
    <div style={{ display: "flex", gap: 12, padding: "12px 0", borderBottom: "1px solid #e6ebf3" }}>
      <div style={{ width: 22, fontWeight: 800, color: done ? "#1b9e68" : "#9aa7bd" }}>{done ? "✓" : "○"}</div>
      <div style={{ flex: 1 }}>
        <strong style={{ fontSize: 13 }}>{title}</strong>
        <div style={{ marginTop: 6 }}>{children}</div>
      </div>
    </div>
  );
}

export function ClientOnboarding() {
  const list = useLoad(() => get("/api/clients/"));
  const [selected, setSelected] = useState(null);
  const [docType, setDocType] = useState(DOC_TYPES[0]);
  const [file, setFile] = useState(null);
  const [ledger, setLedger] = useState("");
  const act = useAction(() => list.reload());

  const client = (list.data || []).find((c) => c.id === selected) || null;
  const docs = client?.documents || [];
  const verified = docs.some((d) => d.verification_status === "VERIFIED");
  const credit = client?.credit_terms?.approval_status === "APPROVED";
  const financeOk = Boolean(client?.finance_approved_at);
  const mapped = client?.tally_mapping?.mapping_status === "MAPPED";
  const hasEmail = Boolean(client?.billing_profile?.billing_email);
  const canFinance = hasRole("FINANCE_REVIEWER", "APPROVER");
  const canMap = hasRole("ACCOUNTS", "FINANCE_REVIEWER");
  const base = client ? `/api/clients/${client.id}` : "";

  const upload = () => {
    const form = new FormData();
    form.append("file", file);
    return call("POST", `${base}/documents`, undefined, { query: { document_type: docType }, form });
  };

  return (
    <>
      <Msg msg={act.msg} error={list.error} />
      <Card title="Clients (create new ones in Client Management, then activate them here)">
        <Table
          rows={list.data}
          empty="No clients yet. Create one in Client Management first."
          columns={[
            { label: "Code", key: "client_code" },
            { label: "Name", key: "legal_name" },
            { label: "GSTIN", render: (r) => r.tax_profile?.gstin || "-" },
            { label: "Status", render: (r) => <Badge value={r.status} /> },
            { label: "Stage", key: "onboarding_stage" },
            { label: "", render: (r) => <button onClick={() => { setSelected(r.id); setLedger(r.tally_mapping?.tally_party_ledger || r.legal_name); }}>Open</button> },
          ]}
        />
      </Card>

      {client && (
        <Card title={`Activate: ${client.legal_name}  (${client.status})`}>
          <Step done={hasEmail} title="1. Billing email on file">
            {hasEmail ? client.billing_profile.billing_email : "Missing. Add it in Client Management."}
          </Step>

          <Step done={verified} title="2. KYC document uploaded and verified">
            <Table
              rows={docs}
              empty="No documents yet"
              columns={[
                { label: "Type", key: "document_type" },
                { label: "File", key: "original_filename" },
                { label: "Status", render: (d) => <Badge value={d.verification_status} /> },
                { label: "", render: (d) => d.verification_status !== "VERIFIED" && (
                  <button onClick={() => act.run(() => call("PATCH", `${base}/documents/${d.id}?verification_status=VERIFIED`), "Document verified")}>Verify</button>
                ) },
              ]}
            />
            <div className="bill-filters" style={{ marginTop: 10 }}>
              <select value={docType} onChange={(e) => setDocType(e.target.value)}>{DOC_TYPES.map((t) => <option key={t}>{t}</option>)}</select>
              <input type="file" onChange={(e) => setFile(e.target.files?.[0] || null)} />
              <button disabled={!file} onClick={() => act.run(upload, "Document uploaded")}>Upload</button>
            </div>
          </Step>

          <Step done={credit} title="3. Credit terms approved (Finance reviewer or Approver)">
            {client.credit_terms ? `Payment terms: ${client.credit_terms.payment_terms_days} days` : "-"}
            {!credit && canFinance && (
              <div><button onClick={() => act.run(() => post(`${base}/approve-credit`), "Credit terms approved")}>Approve credit terms</button></div>
            )}
            {!credit && !canFinance && <div style={{ color: "#8a6d00" }}>Needs a Finance reviewer or Approver login.</div>}
          </Step>

          <Step done={financeOk} title="4. Finance approval (Finance reviewer or Approver)">
            {financeOk ? `Approved by ${client.finance_approved_by}` : "Needs steps 1-3 first."}
            {!financeOk && canFinance && (
              <div><button onClick={() => act.run(() => post(`${base}/approve-finance`), "Finance approval recorded")}>Approve finance</button></div>
            )}
          </Step>

          <Step done={mapped} title="5. Tally mapping (Accounts or Finance reviewer): the client's ledger name in Tally">
            <div className="bill-filters">
              <input style={{ minWidth: 280 }} value={ledger} onChange={(e) => setLedger(e.target.value)} placeholder="Exact ledger name in Tally" />
              {canMap && <button disabled={!ledger.trim()} onClick={() => act.run(() => put(`${base}/tally-mapping`, { tally_party_ledger: ledger.trim() }), "Tally mapping saved")}>Save mapping</button>}
            </div>
            {!canMap && <div style={{ color: "#8a6d00" }}>Needs an Accounts or Finance reviewer login.</div>}
          </Step>

          <p style={{ marginTop: 12, fontSize: 12 }}>
            When all five steps are done the client becomes <b>ACTIVE</b> and appears in the Tax Invoices client list.
          </p>
        </Card>
      )}
    </>
  );
}
