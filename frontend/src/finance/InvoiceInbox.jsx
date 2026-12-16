import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { API_BASE, authFetch, fileUrl, hasRole, scopeQuery } from "../services/session";
import { get, post } from "./api";
import { ask, askReason } from "../app/ask";
import { inr } from "./ui";

const BASE = "/api/invoice-processing";
const ACCEPT = ".pdf,.png,.jpg,.jpeg,.tif,.tiff";
const CHUNK = 20;

const STATUS_LABEL = { QUEUED: "Waiting", PROCESSING: "Reading…", READY: "Ready", FAILED: "Failed" };
const TABS = [["PENDING", "To review"], ["BILL_CREATED", "Bills created"], ["DISCARDED", "Discarded"], ["", "All"]];

// form field -> extracted field
const FORM_FIELDS = [
  ["bill_number", "invoice_number", "Bill / invoice number", "text"],
  ["bill_date", "invoice_date", "Bill date", "date"],
  ["due_date", "due_date", "Due date", "date"],
  ["subtotal", "taxable_amount", "Taxable value (₹)", "money"],
  ["cgst_amount", "cgst_amount", "CGST (₹)", "money"],
  ["sgst_amount", "sgst_amount", "SGST (₹)", "money"],
  ["igst_amount", "igst_amount", "IGST (₹)", "money"],
  ["cess_amount", "cess_amount", "Cess (₹)", "money"],
  ["round_off", "round_off", "Round off (₹)", "money"],
];
const CONF_HINT = {
  high: "Read and cross-checked",
  medium: "Read from a label: check it",
  low: "Guessed: please verify",
  missing: "Not found: enter it",
};

const num = (v) => (v === "" || v === null || v === undefined || isNaN(Number(v)) ? 0 : Number(v));
const fieldVal = (d, k) => d?.fields?.[k]?.value ?? "";

function formFromDoc(d) {
  const f = {};
  FORM_FIELDS.forEach(([k, src, , kind]) => {
    const v = fieldVal(d, src);
    f[k] = v === null ? "" : kind === "money" && v === "" && src !== "taxable_amount" ? "0" : String(v ?? "");
  });
  f.vendor_id = d.fields?.vendor_id?.value ? String(d.fields.vendor_id.value) : d.matched_vendor_id ? String(d.matched_vendor_id) : "";
  f.description = "";
  f.currency = fieldVal(d, "currency") || "INR";
  return f;
}

async function uploadChunk(files) {
  const fd = new FormData();
  files.forEach((f) => fd.append("files", f));
  const res = await authFetch(`${API_BASE}${BASE}/upload?${scopeQuery()}`, { method: "POST", body: fd });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return data;
}

function Notice({ items, tone }) {
  if (!items?.length) return null;
  const color = tone === "bad" ? "#b42318" : tone === "warn" ? "#8a6d00" : "#1b7a4e";
  const bg = tone === "bad" ? "#fff1f0" : tone === "warn" ? "#fff8e1" : "#ecfbf3";
  return (
    <ul style={{ margin: "0 0 10px", padding: "8px 12px 8px 28px", background: bg, color, borderRadius: 8, fontSize: 12 }}>
      {items.map((m, i) => <li key={i}>{typeof m === "string" ? m : m.message}</li>)}
    </ul>
  );
}

// -------------------------------------------------------------- page viewer with box drawing

function PageViewer({ doc, page, setPage, drawField, onBox, highlight }) {
  const wrap = useRef(null);
  const [drag, setDrag] = useState(null);
  const pages = doc.page_count || doc.pages?.length || 1;
  const src = fileUrl(`${BASE}/${doc.id}/pages/${page}/image`);

  const pos = (e) => {
    const r = wrap.current.getBoundingClientRect();
    return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))];
  };
  const down = (e) => { if (!drawField) return; e.preventDefault(); const p = pos(e); setDrag({ a: p, b: p }); };
  const move = (e) => { if (drag) setDrag({ ...drag, b: pos(e) }); };
  const up = () => {
    if (!drag) return;
    const [x0, y0] = drag.a, [x1, y1] = drag.b;
    setDrag(null);
    if (Math.abs(x1 - x0) > 0.01 && Math.abs(y1 - y0) > 0.005) onBox(page, [Math.min(x0, x1), Math.min(y0, y1), Math.max(x0, x1), Math.max(y0, y1)]);
  };
  const rect = (b, style) => (
    <div style={{ position: "absolute", left: `${b[0] * 100}%`, top: `${b[1] * 100}%`, width: `${(b[2] - b[0]) * 100}%`,
      height: `${(b[3] - b[1]) * 100}%`, pointerEvents: "none", ...style }} />
  );
  const dragBox = drag && [Math.min(drag.a[0], drag.b[0]), Math.min(drag.a[1], drag.b[1]), Math.max(drag.a[0], drag.b[0]), Math.max(drag.a[1], drag.b[1])];

  return (
    <div>
      <div className="bill-filters" style={{ marginBottom: 8, alignItems: "center" }}>
        <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)}>‹ Prev</button>
        <span style={{ fontSize: 12 }}>Page {page} of {pages} {doc.pages?.[page - 1] && <em>({doc.pages[page - 1].method === "OCR" ? "scanned, OCR" : doc.pages[page - 1].method === "TEXT" ? "digital text" : "not readable"})</em>}</span>
        <button type="button" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next ›</button>
        {!doc.masked && <a href={fileUrl(`${BASE}/${doc.id}/file`)} target="_blank" rel="noreferrer" style={{ fontSize: 12 }}>Open original</a>}
      </div>
      {drawField && <div style={{ fontSize: 12, color: "#2448bd", marginBottom: 6 }}>Drag a box around the <b>{drawField.label}</b> on the page.</div>}
      <div ref={wrap} onMouseDown={down} onMouseMove={move} onMouseUp={up} onMouseLeave={up}
        style={{ position: "relative", border: "1px solid #dfe5ef", borderRadius: 8, overflow: "hidden", cursor: drawField ? "crosshair" : "default", userSelect: "none" }}>
        <img src={src} alt={`Page ${page}`} draggable={false} style={{ width: "100%", display: "block" }} />
        {highlight && highlight.page === page && highlight.box && rect(highlight.box, { border: "2px solid #f59e0b", background: "rgba(245,158,11,.15)" })}
        {dragBox && rect(dragBox, { border: "2px dashed #2448bd", background: "rgba(36,72,189,.12)" })}
      </div>
      {doc.masked && <p className="muted" style={{ fontSize: 11 }}>Bank details, PAN and similar numbers are blacked out for your role.</p>}
    </div>
  );
}

// -------------------------------------------------------------- review form

function Review({ docId, vendors, reloadVendors, onClose, onSaved, onNext }) {
  const [doc, setDoc] = useState(null);
  const [form, setForm] = useState(null);
  const [zones, setZones] = useState({});
  const [page, setPage] = useState(1);
  const [drawField, setDrawField] = useState(null);
  const [focus, setFocus] = useState(null);
  const [msg, setMsg] = useState({ ok: "", err: "" });
  const [busy, setBusy] = useState(false);
  const canEdit = hasRole("ACCOUNTS", "FINANCE_REVIEWER", "APPROVER");

  const load = useCallback(async () => {
    const d = await get(`${BASE}/${docId}`);
    setDoc(d);
    if (d.automation_status === "READY" || d.automation_status === "FAILED") {
      setForm((cur) => cur || formFromDoc(d));
    }
    return d;
  }, [docId]);

  useEffect(() => { setForm(null); setZones({}); setPage(1); setMsg({ ok: "", err: "" }); load().catch((e) => setMsg({ ok: "", err: e.message })); }, [docId, load]);
  useEffect(() => {
    if (!doc || !["QUEUED", "PROCESSING"].includes(doc.automation_status)) return;
    const t = setInterval(() => load().catch(() => {}), 2500);
    return () => clearInterval(t);
  }, [doc, load]);

  const totals = useMemo(() => {
    if (!form) return {};
    const tax = num(form.cgst_amount) + num(form.sgst_amount) + num(form.igst_amount) + num(form.cess_amount);
    const total = num(form.subtotal) + tax + num(form.round_off);
    const printed = num(fieldVal(doc, "grand_total"));
    return { tax, total, printed, diff: printed ? Math.round((total - printed) * 100) / 100 : null };
  }, [form, doc]);

  if (!doc) return <section className="form-card"><p>Loading…</p></section>;

  const set = (k, v) => setForm({ ...form, [k]: v });
  const conf = (src) => doc.fields?.[src]?.confidence || "missing";
  const statusBusy = ["QUEUED", "PROCESSING"].includes(doc.automation_status);
  const v = doc.validation || {};
  const locked = doc.review_status !== "PENDING";

  const onBox = async (pg, box) => {
    const f = drawField;
    setDrawField(null);
    try {
      const r = await post(`${BASE}/${doc.id}/zone-read`, { field: f.src, page: pg, box });
      setZones((z) => ({ ...z, [f.src]: r.zone }));
      if (r.value !== null && r.value !== undefined) {
        if (f.key === "vendor_name") return;
        setForm((cur) => ({ ...cur, [f.key]: r.value }));
        setMsg({ ok: `${f.label}: read "${r.value}" from the box. Saved with the bill, it teaches the system this vendor's layout.`, err: "" });
      } else {
        setMsg({ ok: "", err: `Nothing usable in that box (text: "${(r.text || "").slice(0, 60)}"). Try a slightly bigger box.` });
      }
    } catch (e) { setMsg({ ok: "", err: e.message }); }
  };

  const createVendor = async () => {
    const x = await ask({ title: "Add this vendor", ok: "Add vendor", fields: [{ name: "name", label: "Vendor name", required: true, value: fieldVal(doc, "vendor_name") || "" }] });
    if (!x) return;
    const name = x.name;
    setBusy(true);
    try {
      const r = await post("/api/vendors/", { name, gstin: fieldVal(doc, "vendor_gstin") || null });
      const id = r.id || r.vendor?.id;
      await reloadVendors();
      if (id) set("vendor_id", String(id));
      setMsg({ ok: `Vendor "${name}" created`, err: "" });
    } catch (e) { setMsg({ ok: "", err: e.message }); } finally { setBusy(false); }
  };

  const save = async (andNext) => {
    setBusy(true);
    setMsg({ ok: "", err: "" });
    try {
      const body = {
        vendor_id: Number(form.vendor_id), bill_number: form.bill_number, bill_date: form.bill_date, due_date: form.due_date,
        description: form.description || null, subtotal: form.subtotal || "0", currency: form.currency || "INR", zones,
        ...Object.fromEntries(["cgst_amount", "sgst_amount", "igst_amount", "cess_amount", "round_off"].map((k) => [k, form[k] === "" ? "0" : form[k]])),
      };
      if (!body.vendor_id) throw new Error("Select the vendor");
      const r = await post(`${BASE}/${doc.id}/create-bill`, body);
      onSaved(r);
      if (andNext) onNext(doc.id); else await load();
    } catch (e) { setMsg({ ok: "", err: e.message }); } finally { setBusy(false); }
  };

  const discard = async () => {
    const reason = await askReason("Why discard this file?", "Discard");
    if (!reason) return;
    try { await post(`${BASE}/${doc.id}/discard`, { reason }); onSaved(null); onNext(doc.id); } catch (e) { setMsg({ ok: "", err: e.message }); }
  };

  const reread = async () => {
    try { await post(`${BASE}/${doc.id}/reprocess`); setForm(null); await load(); } catch (e) { setMsg({ ok: "", err: e.message }); }
  };

  const inputStyle = (src) => {
    const c = conf(src);
    return c === "missing" ? { borderColor: "#e5484d", background: "#fff6f6" } : c === "low" ? { borderColor: "#f5a524", background: "#fffaf0" } : {};
  };
  const hl = focus && doc.fields?.[focus]?.box ? { page: doc.fields[focus].page, box: doc.fields[focus].box } : null;

  return (
    <section className="form-card">
      <div className="section-header">
        <div>
          <h2>Review invoice: {doc.original_filename}</h2>
          <p>
            {doc.page_count} page(s) · read by {doc.extraction_method === "OCR" ? "OCR (scan)" : doc.extraction_method === "MIXED" ? "text + OCR" : doc.extraction_method === "TEXT" ? "digital text" : "-"}
            {doc.template && ` · using this vendor's saved layout (${doc.template.fields.length} fields)`}
            {doc.review_status !== "PENDING" && ` · ${doc.review_status.replace("_", " ")}`}
          </p>
        </div>
        <div className="bill-actions">
          <button type="button" onClick={onClose}>Close</button>
        </div>
      </div>

      {msg.err && <div className="error-message">{msg.err}</div>}
      {msg.ok && <div className="success-message">{msg.ok}</div>}

      {statusBusy && <p>Reading the invoice… scanned pages take a few seconds each.</p>}
      {doc.automation_status === "FAILED" && <div className="error-message">Could not read this file: {doc.automation_error}. You can still type the bill by hand, or Re-read.</div>}
      {doc.extraction_note && <Notice items={[doc.extraction_note]} tone="warn" />}

      {!statusBusy && form && (
        <div style={{ display: "grid", gridTemplateColumns: "minmax(0,1.15fr) minmax(320px,1fr)", gap: 20, alignItems: "start" }}>
          <PageViewer doc={doc} page={page} setPage={setPage} drawField={drawField} onBox={onBox} highlight={hl} />

          <div>
            <Notice items={v.issues} tone="bad" />
            <Notice items={v.warnings} tone="warn" />
            <Notice items={v.checks_passed} tone="ok" />

            <label>Vendor</label>
            <div style={{ display: "flex", gap: 8 }}>
              <select value={form.vendor_id} onChange={(e) => set("vendor_id", e.target.value)} disabled={locked} style={form.vendor_id ? {} : { borderColor: "#e5484d" }}>
                <option value="">Select vendor</option>
                {vendors.map((x) => <option key={x.id} value={x.id}>{x.name}{x.gstin ? ` · ${x.gstin}` : ""}</option>)}
              </select>
              {!locked && canEdit && !form.vendor_id && <button type="button" onClick={createVendor} disabled={busy}>+ New vendor</button>}
            </div>
            <p className="muted" style={{ fontSize: 11, marginTop: 4 }}>
              On invoice: {fieldVal(doc, "vendor_name") || "name not found"} · GSTIN {fieldVal(doc, "vendor_gstin") || "not found"}
              {doc.fields?.vendor_gstin?.note && ` · ${doc.fields.vendor_gstin.note}`}
            </p>

            <div className="form-grid">
              {FORM_FIELDS.map(([key, src, label, kind]) => (
                <div key={key}>
                  <label style={{ display: "flex", justifyContent: "space-between" }}>
                    <span>{label}</span>
                    {!locked && canEdit && (
                      <button type="button" title="Draw a box on the page to read this field" onClick={() => setDrawField({ key, src, label })}
                        style={{ padding: "0 6px", minHeight: 0, fontSize: 11, lineHeight: "18px" }}>⌖ pick</button>
                    )}
                  </label>
                  <input
                    type={kind === "date" ? "date" : kind === "money" ? "number" : "text"}
                    step={kind === "money" ? "0.01" : undefined}
                    value={form[key]} disabled={locked}
                    onChange={(e) => set(key, e.target.value)}
                    onFocus={() => { setFocus(src); const p = doc.fields?.[src]?.page; if (p) setPage(p); }}
                    style={inputStyle(src)} />
                  <small style={{ fontSize: 10, color: "#7b8aa3" }}>
                    {CONF_HINT[conf(src)]}{doc.fields?.[src]?.source ? ` · ${doc.fields[src].source}` : ""}{doc.fields?.[src]?.note ? ` · ${doc.fields[src].note}` : ""}
                  </small>
                </div>
              ))}
            </div>

            <label>Description</label>
            <input value={form.description} disabled={locked} onChange={(e) => set("description", e.target.value)} placeholder="Optional, e.g. Cloud hosting Dec 2026" />

            <div style={{ margin: "12px 0", padding: 12, background: "#f4f6fa", borderRadius: 8, fontSize: 13 }}>
              <div>Total GST: <b>{inr(totals.tax)}</b></div>
              <div>Bill total: <b>{inr(totals.total)}</b></div>
              {totals.printed ? (
                <div style={{ color: totals.diff === 0 ? "#1b7a4e" : "#b42318" }}>
                  Invoice says {inr(totals.printed)} {totals.diff === 0 ? "✓ matches" : `⚠ differs by ${inr(totals.diff)}`}
                </div>
              ) : <div className="muted">Grand total not read from the invoice</div>}
            </div>

            {!locked && canEdit && (
              <div className="bill-actions">
                <button type="button" disabled={busy} onClick={() => save(true)}>{busy ? "Saving…" : "Save bill & next"}</button>
                <button type="button" disabled={busy} onClick={() => save(false)}>Save bill</button>
                <button type="button" disabled={busy} onClick={() => onNext(doc.id)}>Skip</button>
                <button type="button" disabled={busy} onClick={reread}>Re-read</button>
                <button type="button" disabled={busy} onClick={discard}>Discard</button>
              </div>
            )}
            {doc.review_status === "BILL_CREATED" && <div className="success-message">Bill created. <a href={`/purchases/bills/${doc.vendor_bill_id}`}>Open the bill</a> to send it for approval.</div>}
            {doc.review_status === "DISCARDED" && <p className="muted">Discarded: {doc.discard_reason}</p>}
            <p className="muted" style={{ fontSize: 11 }}>
              Read by fixed rules and OCR, no AI. Saving creates the vendor bill; posting it to the books still needs a second person's approval.
            </p>
          </div>
        </div>
      )}
    </section>
  );
}

// -------------------------------------------------------------- inbox

export default function InvoiceInbox({ onBillCreated }) {
  const [docs, setDocs] = useState([]);
  const [tab, setTab] = useState("PENDING");
  const [openId, setOpenId] = useState(null);
  const [vendors, setVendors] = useState([]);
  const [upload, setUpload] = useState({ busy: false, done: 0, total: 0, rejected: [], ocr: true });
  const [err, setErr] = useState("");
  const [dragOver, setDragOver] = useState(false);
  const input = useRef(null);
  const canUpload = hasRole("ACCOUNTS", "FINANCE_REVIEWER", "APPROVER");

  const load = useCallback(async () => {
    try { setDocs(await get(`${BASE}/`)); } catch (e) { setErr(e.message); }
  }, []);
  const loadVendors = useCallback(async () => {
    try { setVendors(await get("/api/vendors/")); } catch { /* vendor list optional */ }
  }, []);

  useEffect(() => { load(); loadVendors(); }, [load, loadVendors]);
  useEffect(() => {
    if (!docs.some((d) => ["QUEUED", "PROCESSING"].includes(d.automation_status))) return;
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [docs, load]);

  const shown = docs.filter((d) => !tab || d.review_status === tab);
  const counts = Object.fromEntries(TABS.map(([k]) => [k, docs.filter((d) => !k || d.review_status === k).length]));

  const sendFiles = async (fileList) => {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    setErr("");
    setUpload({ busy: true, done: 0, total: files.length, rejected: [], ocr: true });
    const rejected = [];
    let ocr = true;
    let firstNew = null;
    for (let i = 0; i < files.length; i += CHUNK) {
      try {
        const r = await uploadChunk(files.slice(i, i + CHUNK));
        rejected.push(...r.rejected);
        ocr = ocr && r.ocr_available;
        if (!firstNew && r.accepted.length) firstNew = r.accepted[0].id;
      } catch (e) {
        files.slice(i, i + CHUNK).forEach((f) => rejected.push({ filename: f.name, reason: e.message }));
      }
      setUpload((u) => ({ ...u, done: Math.min(files.length, i + CHUNK) }));
    }
    setUpload({ busy: false, done: files.length, total: files.length, rejected, ocr });
    setTab("PENDING");
    await load();
    if (firstNew && !openId) setOpenId(firstNew);
  };

  const nextAfter = (id) => {
    const queue = docs.filter((d) => d.review_status === "PENDING" && d.id !== id && d.automation_status !== "FAILED");
    setOpenId(queue.length ? queue[queue.length - 1].id : null);
    load();
  };

  const retry = async (id) => { try { await post(`${BASE}/${id}/reprocess`); load(); } catch (e) { setErr(e.message); } };

  return (
    <>
      {openId && (
        <Review docId={openId} vendors={vendors} reloadVendors={loadVendors}
          onClose={() => { setOpenId(null); load(); }}
          onSaved={(r) => { if (r) onBillCreated?.(); load(); }}
          onNext={nextAfter} />
      )}

      <section className="table-card">
        <div className="section-header">
          <div>
            <h2>Vendor invoice inbox</h2>
            <p>Upload PDFs or photos (many at once). Details are read automatically, without AI; you check them and save the bill.</p>
          </div>
          {canUpload && (
            <div className="bill-actions">
              <input ref={input} type="file" multiple accept={ACCEPT} style={{ display: "none" }}
                onChange={(e) => { sendFiles(e.target.files); e.target.value = ""; }} />
              <button type="button" disabled={upload.busy} onClick={() => input.current?.click()}>
                {upload.busy ? `Uploading ${upload.done}/${upload.total}…` : "+ Upload invoices"}
              </button>
            </div>
          )}
        </div>

        {canUpload && (
          <div onDragOver={(e) => { e.preventDefault(); setDragOver(true); }} onDragLeave={() => setDragOver(false)}
            onDrop={(e) => { e.preventDefault(); setDragOver(false); sendFiles(e.dataTransfer.files); }}
            style={{ border: `2px dashed ${dragOver ? "#2448bd" : "#cfd8e6"}`, borderRadius: 10, padding: 14, textAlign: "center",
              fontSize: 12, color: "#6b7a93", marginBottom: 12, background: dragOver ? "#eef3ff" : "transparent" }}>
            Drop invoice files here · PDF, PNG, JPG, TIFF · up to 25 MB and 50 pages each
          </div>
        )}

        {err && <div className="error-message">{err}</div>}
        {!upload.ocr && <div className="error-message">OCR (Tesseract) is not installed on the server: scanned invoices and photos can't be read, only digital PDFs.</div>}
        {upload.rejected.length > 0 && (
          <Notice tone="bad" items={upload.rejected.map((r) => `${r.filename}: ${r.reason}`)} />
        )}

        <div className="bill-filters" style={{ marginBottom: 10 }}>
          {TABS.map(([k, label]) => (
            <button key={k || "all"} type="button" onClick={() => setTab(k)} className={tab === k ? "active" : ""}
              style={tab === k ? { background: "#2448bd", color: "#fff" } : { background: "#fff", color: "#2448bd", border: "1px solid #cfd8e6", boxShadow: "none" }}>{label} ({counts[k]})</button>
          ))}
        </div>

        <table>
          <thead>
            <tr><th>File</th><th>Pages</th><th>Status</th><th>Vendor</th><th>Invoice no.</th><th>Date</th><th>Total</th><th>Checks</th><th>Action</th></tr>
          </thead>
          <tbody>
            {shown.map((d) => (
              <tr key={d.id} style={openId === d.id ? { background: "#eef3ff" } : {}}>
                <td title={d.original_filename}>{d.original_filename.length > 28 ? d.original_filename.slice(0, 26) + "…" : d.original_filename}</td>
                <td>{d.page_count ?? "-"}{d.ocr_page_count ? <span className="muted" style={{ fontSize: 10 }}> (OCR {d.ocr_page_count})</span> : null}</td>
                <td>
                  <span className={`status-badge ${d.automation_status === "READY" ? "paid" : d.automation_status === "FAILED" ? "overdue" : "pending"}`}>
                    {d.review_status === "BILL_CREATED" ? "Bill created" : d.review_status === "DISCARDED" ? "Discarded" : STATUS_LABEL[d.automation_status] || d.automation_status}
                  </span>
                </td>
                <td>{d.vendor_name || "-"}{d.vendor_match_status !== "MATCHED" && d.automation_status === "READY" && <div style={{ fontSize: 10, color: "#b42318" }}>no vendor match</div>}</td>
                <td>{d.invoice_number || "-"}</td>
                <td>{d.invoice_date || "-"}</td>
                <td>{d.grand_total ? inr(d.grand_total) : "-"}</td>
                <td>
                  {d.automation_status !== "READY" ? "-" : d.issue_count ? <span style={{ color: "#b42318" }}>{d.issue_count} to fix</span>
                    : d.warning_count ? <span style={{ color: "#8a6d00" }}>{d.warning_count} warning(s)</span> : <span style={{ color: "#1b7a4e" }}>All good</span>}
                </td>
                <td className="bill-actions">
                  {["QUEUED", "PROCESSING"].includes(d.automation_status) ? <span className="muted">Reading…</span> : (
                    <>
                      <button type="button" onClick={() => setOpenId(d.id)}>{d.review_status === "PENDING" ? "Review" : "View"}</button>
                      {d.automation_status === "FAILED" && d.review_status === "PENDING" && canUpload && <button type="button" onClick={() => retry(d.id)}>Retry</button>}
                    </>
                  )}
                </td>
              </tr>
            ))}
            {shown.length === 0 && <tr><td colSpan="9">{tab === "PENDING" ? "Nothing to review. Upload invoices to begin." : "Nothing here."}</td></tr>}
          </tbody>
        </table>
      </section>
    </>
  );
}
