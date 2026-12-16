// Small shared pieces for the new pages.
import { get } from "../finance/api";
import { useLoad } from "../finance/ui";
import { actionWord, niceTime } from "./words";

export const Title = ({ over, title, sub, children }) => (
  <header className="nx-title"><div>{over && <p>{over}</p>}<h1>{title}</h1>{sub && <p className="sub">{sub}</p>}</div>{children && <div className="nx-row">{children}</div>}</header>
);

export const Steps = ({ names, at }) => (
  <ol className="nx-steps" aria-label="Progress">{names.map((n, i) => <li key={n} className={i <= at ? "on" : ""} aria-current={i === at ? "step" : undefined}>{n}</li>)}</ol>
);

export const Sum = ({ rows }) => (
  <dl className="nx-sum">{rows.filter(Boolean).map(([k, v, big]) => <div key={k} className={big ? "big" : ""}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
);

export function History({ type, id, stamp }) {
  const h = useLoad(() => get("/api/workspace/history", { entity_type: type, entity_id: id }), [type, id, stamp]);
  if (!h.data?.length) return null;
  return <section className="nx-card"><h2>History</h2><ul className="nx-history">{h.data.map((r) => <li key={r.id}><strong>{actionWord(r.action)}</strong><span>{r.who}, {niceTime(r.at)}</span></li>)}</ul></section>;
}

export const Empty = ({ title, children }) => <div className="nx-empty"><h2>{title}</h2>{children}</div>;

// Keeps an unfinished form in this browser. Safe when storage is blocked.
export const draftStore = (key) => ({
  read() { try { return JSON.parse(localStorage.getItem(key)); } catch { return null; } },
  write(v) { try { localStorage.setItem(key, JSON.stringify(v)); } catch { /* storage blocked */ } },
  clear() { try { localStorage.removeItem(key); } catch { /* storage blocked */ } },
});
