import { useEffect, useRef, useState } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { get } from "../finance/api";
import { inr } from "../finance/ui";
import { clearSession, currentCompany, getSession, hasRole, saveSession } from "../services/session";
import { MENU, allowed, visibleTabs } from "./menu";
import { word } from "./words";

const ICONS = {
  home: "M4 11l8-7 8 7v9h-5v-6H9v6H4z", sales: "M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6", purchases: "M4 7h16l-1.5 13h-13zM9 10V6a3 3 0 016 0v4",
  bank: "M3 10l9-6 9 6zM5 10v8M10 10v8M14 10v8M19 10v8M3 20h18", tax: "M6 18L18 6M5 7.5a2.5 2.5 0 105 0 2.5 2.5 0 10-5 0M14 16.5a2.5 2.5 0 105 0 2.5 2.5 0 10-5 0",
  reports: "M4 20V10M10 20V4M16 20v-7M21 20H3", settings: "M4 7h9M17 7h3M4 17h3M11 17h9M13 7a2 2 0 104 0 2 2 0 10-4 0M7 17a2 2 0 104 0 2 2 0 10-4 0",
};
const Icon = ({ name }) => <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d={ICONS[name]} /></svg>;

// Closes a popup on outside click or Escape.
function usePopup() {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return;
    const out = (e) => { if (!ref.current?.contains(e.target)) setOpen(false); };
    const esc = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", out);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", out); document.removeEventListener("keydown", esc); };
  }, [open]);
  return { open, setOpen, ref };
}

function Search() {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState(null);
  const pop = usePopup();
  const { setOpen } = pop;
  const navigate = useNavigate();
  useEffect(() => {
    if (q.trim().length < 2) { setRows(null); return; }
    let live = true;
    const t = setTimeout(() => get("/api/workspace/search", { q }).then((r) => { if (live) { setRows(r); setOpen(true); } }).catch(() => live && setRows([])), 250);
    return () => { live = false; clearTimeout(t); };
  }, [q, setOpen]);
  const go = (path) => { setOpen(false); setQ(""); navigate(path); };
  return (
    <div className="nx-search" ref={pop.ref}>
      <form onSubmit={(e) => { e.preventDefault(); rows?.[0] && go(rows[0].path); }}>
        <input type="search" aria-label="Search" placeholder="Search name, number or amount" value={q} onChange={(e) => setQ(e.target.value)} onFocus={() => rows && setOpen(true)} />
      </form>
      {pop.open && rows && (
        <div className="nx-pop">
          {!rows.length && <p>Nothing found for “{q}”</p>}
          {rows.map((r, i) => <button key={i} type="button" onClick={() => go(r.path)}><span><strong>{r.title}</strong><small>{r.type}{r.sub ? `, ${r.sub}` : ""}</small></span>{r.amount != null && <span>{inr(r.amount, r.currency)}</span>}</button>)}
        </div>
      )}
    </div>
  );
}

function NewMenu() {
  const pop = usePopup();
  const items = [
    hasRole("ACCOUNTS", "SALES", "FINANCE_REVIEWER") && ["Invoice", "/sales/invoices/new"],
    hasRole("ACCOUNTS", "FINANCE_REVIEWER") && ["Money received", "/sales/received?new=1"],
    hasRole("ACCOUNTS", "FINANCE_REVIEWER", "APPROVER") && ["Bill to pay", "/purchases/upload"],
    hasRole("ACCOUNTS", "SALES", "FINANCE_REVIEWER") && ["Client", "/sales/clients/new"],
    hasRole("ACCOUNTS", "SALES", "FINANCE_REVIEWER") && ["Proforma", "/sales/proforma"],
  ].filter(Boolean);
  if (!items.length) return null;
  return (
    <div className="nx-new" ref={pop.ref}>
      <button type="button" className="primary" aria-expanded={pop.open} onClick={() => pop.setOpen(!pop.open)}>+ New</button>
      {pop.open && <div className="nx-pop">{items.map(([label, path]) => <Link key={path} to={path} onClick={() => pop.setOpen(false)}>{label}</Link>)}</div>}
    </div>
  );
}

function Account() {
  const s = getSession();
  const c = currentCompany();
  const pop = usePopup();
  return (
    <div className="nx-account" ref={pop.ref}>
      <button type="button" className="nx-company" aria-expanded={pop.open} onClick={() => pop.setOpen(!pop.open)}><strong>{c?.name}</strong><span>{s.user.full_name}</span></button>
      {pop.open && (
        <div className="nx-pop">
          {s.user.companies.length > 1 && <><small>Switch company</small>{s.user.companies.map((co) => (
            <button key={co.company_id} type="button" aria-current={co.company_id === s.companyId} onClick={() => { saveSession({ ...s, companyId: co.company_id }); window.location.assign("/"); }}>{co.name}{co.company_id === s.companyId ? " (now)" : ""}</button>))}</>}
          <small>You are: {c?.roles.map(word).join(", ")}</small>
          <button type="button" onClick={clearSession}>Sign out</button>
        </div>
      )}
    </div>
  );
}

export default function Shell({ children }) {
  const { pathname } = useLocation();
  const section = MENU.find((m) => m.path !== "/" && pathname.startsWith(m.path)) || MENU[0];
  const tabs = visibleTabs(section);
  const main = useRef(null);
  useEffect(() => {
    window.scrollTo(0, 0);
    // On a phone the menus scroll sideways: keep the current item in view.
    document.querySelectorAll(".nx-shell nav").forEach((n) => { const a = n.querySelector(".on, .active"); if (a && n.scrollWidth > n.clientWidth) n.scrollLeft = a.offsetLeft - n.offsetLeft - 40; });
  }, [pathname]);
  return (
    <div className="nx nx-shell">
      <a className="nx-skip" href="#main">Skip to content</a>
      <aside>
        <Account />
        <nav aria-label="Main">
          {MENU.filter(allowed).map((m) => (
            <NavLink key={m.key} to={m.tabs.length ? `${m.path}/${visibleTabs(m)[0].slug}` : m.path} end={m.path === "/"} className={section.key === m.key ? "on" : ""} aria-current={section.key === m.key ? "page" : undefined}><Icon name={m.key} />{m.label}</NavLink>
          ))}
        </nav>
      </aside>
      <main id="main" ref={main} tabIndex={-1}>
        <div className="nx-top"><Search /><NewMenu /></div>
        {tabs.length > 1 && <nav className="nx-tabs" aria-label={section.label}>{tabs.map((t) => <NavLink key={t.slug} to={`${section.path}/${t.slug}`}>{t.label}</NavLink>)}</nav>}
        {children}
      </main>
    </div>
  );
}
