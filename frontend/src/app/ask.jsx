// In-page dialogs that replace window.prompt / window.confirm.
//   const r = await ask({ title, text, ok, fields: [{ name, label, type, options, value, required, hint }] })
// Resolves to an object of values, or null if the person closed it.
import { useEffect, useRef, useState } from "react";

let open = null;

export const ask = (config) => new Promise((resolve) => (open ? open({ ...config, resolve }) : resolve(null)));
export const askReason = (title, ok = "Send back") =>
  ask({ title, ok, fields: [{ name: "reason", label: "Reason", type: "textarea", required: true, min: 3 }] }).then((r) => r?.reason || null);
export const confirmAsk = (title, text, ok = "Yes") => ask({ title, text, ok }).then(Boolean);

export function AskHost() {
  const [cfg, setCfg] = useState(null);
  const [values, setValues] = useState({});
  const ref = useRef(null);

  useEffect(() => {
    open = (c) => {
      setValues(Object.fromEntries((c.fields || []).map((f) => [f.name, f.value ?? (f.type === "checks" ? [] : "")])));
      setCfg((old) => { old?.resolve(null); return c; });
    };
    return () => { open = null; };
  }, []);
  useEffect(() => { if (cfg && ref.current && !ref.current.open) ref.current.showModal(); }, [cfg]);

  if (!cfg) return null;
  const finish = (result) => { ref.current?.close(); setCfg(null); cfg.resolve(result); };
  const set = (name, v) => setValues((x) => ({ ...x, [name]: v }));
  const submit = (e) => {
    e.preventDefault();
    finish(values);
  };
  return (
    <dialog ref={ref} className="nx-dialog nx" onCancel={(e) => { e.preventDefault(); finish(null); }} aria-labelledby="ask-title">
      <form onSubmit={submit}>
        <h2 id="ask-title">{cfg.title}</h2>
        {cfg.text && <p>{cfg.text}</p>}
        {(cfg.fields || []).map((f, i) => (
          f.type === "checks" ? (
            <fieldset key={f.name}><legend>{f.label}</legend>
              {f.options.map((o) => <label key={o.value} className="nx-check"><input type="checkbox" checked={values[f.name].includes(o.value)}
                onChange={() => set(f.name, values[f.name].includes(o.value) ? values[f.name].filter((x) => x !== o.value) : [...values[f.name], o.value])} /><span>{o.label}</span></label>)}
            </fieldset>
          ) : (
            <label key={f.name} className="nx-field">{f.label}
              {f.type === "select" ? (
                <select value={values[f.name]} required={f.required} autoFocus={i === 0} onChange={(e) => set(f.name, e.target.value)}>
                  <option value="">Select</option>
                  {f.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              ) : f.type === "textarea" ? (
                <textarea rows={f.rows || 3} value={values[f.name]} required={f.required} minLength={f.min} autoFocus={i === 0} onChange={(e) => set(f.name, e.target.value)} />
              ) : (
                <input type={f.type || "text"} step={f.type === "number" ? "any" : undefined} value={values[f.name]} required={f.required} minLength={f.min} pattern={f.pattern}
                  autoFocus={i === 0} onChange={(e) => set(f.name, e.target.value)} />
              )}
              {f.hint && <small>{f.hint}</small>}
            </label>
          )
        ))}
        <div className="nx-row end">
          <button type="button" onClick={() => finish(null)}>Cancel</button>
          <button type="submit" className={cfg.danger ? "primary danger" : "primary"}>{cfg.ok || "Save"}</button>
        </div>
      </form>
    </dialog>
  );
}

// E-invoice (IRN) questions, used on more than one screen.
export const askIrn = () => ask({ title: "Add the e-invoice number", text: "Copy these from the government e-invoice portal.", fields: [
  { name: "irn", label: "IRN", required: true, min: 10 }, { name: "ack", label: "Acknowledgement number", required: true }] })
  .then((r) => r && { irn: r.irn.trim(), ack_no: r.ack.trim(), ack_date: new Date().toISOString() });
export const askIrnCancel = () => ask({ title: "Cancel the e-invoice?", text: "The invoice is cancelled with it. Its number cannot be used again.", ok: "Cancel e-invoice", danger: true, fields: [
  { name: "reason_code", label: "Why?", type: "select", required: true, value: "2", options: [["1", "Duplicate"], ["2", "Data entry mistake"], ["3", "Order cancelled"], ["4", "Other"]].map(([value, label]) => ({ value, label })) },
  { name: "remark", label: "Remark", required: true, min: 3 }] });
