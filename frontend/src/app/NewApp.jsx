import { Link, Navigate, Route, Routes } from "react-router-dom";
import { Journals, Reports } from "../finance/Books";
import { Forex } from "../finance/Forex";
import { Banking, Compliance, Governance, TallySync } from "../finance/Ops";
import { ProformaInvoices } from "../finance/Proforma";
import { RevenueOps } from "../finance/Revenue";
import { Setup } from "../finance/Setup";
import { Budgets, Gstr2b, Tds } from "../finance/Statutory";
import { BillForm, BillList, BillPage, Upload, Vendors } from "./Bills";
import { ClientForm, ClientList, ClientPage } from "./Clients";
import Home from "./Home";
import { InvoiceForm, InvoiceList, InvoicePage } from "./Invoices";
import { Owed, Received } from "./Money";
import Shell from "./Shell";
import { Empty, Title } from "./bits";
import { MENU, allowed, visibleTabs } from "./menu";
import "./app.css";

const page = (title, sub, El, props) => <><Title title={title} sub={sub} /><El {...props} /></>;

function Guard({ section, slug, children }) {
  const s = MENU.find((m) => m.key === section);
  const tab = slug && s.tabs.find((t) => t.slug === slug);
  if (allowed(s) && (!tab || allowed(tab))) return children;
  return <Empty title="This page is not part of your role"><p>Ask an admin if you need it.</p><Link className="button-like" to="/">Go to Home</Link></Empty>;
}

const OLD = [["Accounts Payable", "/payables"], ["Vendor Management", "/vendor-management"], ["Client Management", "/client-management"], ["Accounts Receivable", "/accounts-receivable"], ["All finance modules", "/finance/dashboard"]];
const Classic = () => (
  <><Title title="Old screens" sub="Kept until everyone is happy with the new ones. They use the same data." />
    <section className="nx-card"><ul className="nx-links">{OLD.map(([n, p]) => <li key={p}><Link to={p}>{n}</Link></li>)}</ul></section></>
);

const PAGES = [
  ["sales", "invoices", <InvoiceList />], ["sales", "invoices/new", <InvoiceForm key="new" />], ["sales", "invoices/:id", <InvoicePage />], ["sales", "invoices/:id/edit", <InvoiceForm key="edit" />],
  ["sales", "owed", <Owed />], ["sales", "received", <Received />], ["sales", "clients", <ClientList />], ["sales", "clients/new", <ClientForm key="new" />], ["sales", "clients/:id", <ClientPage />], ["sales", "clients/:id/edit", <ClientForm key="edit" />],
  ["sales", "proforma", page("Proforma invoices", "Estimates before the real invoice. They never touch your books.", ProformaInvoices)], ["sales", "contracts", page("Contracts and repeat billing", "Makes draft invoices on the dates you set.", RevenueOps)], ["sales", "foreign", page("Foreign payments", "Money received in other currencies.", Forex)],
  ["purchases", "bills", <BillList />], ["purchases", "bills/new", <BillForm key="new" />], ["purchases", "bills/:id", <BillPage />], ["purchases", "bills/:id/edit", <BillForm key="edit" />], ["purchases", "upload", <Upload />], ["purchases", "vendors", <Vendors />],
  ["tax", "dates", page("Tax due dates", "Your CA confirms which ones apply to you.", Compliance)], ["tax", "gst", page("GST credit check", "Compares your bills with what suppliers reported (GSTR-2B).", Gstr2b)], ["tax", "tds", page("TDS", "What you held back, what you paid to the government, and the quarterly return.", Tds)],
  ["reports", "summary", page("Reports", "", Reports)], ["reports", "budgets", page("Budgets", "Planned against actual.", Budgets)], ["reports", "journals", page("Journals", "Every entry in your books.", Journals)],
  ["settings", "setup", page("Company setup", "", Setup)], ["settings", "tally", page("Tally", "Entries sent to TallyPrime, and whether they arrived.", TallySync)], ["settings", "activity", page("Activity log", "Who did what. It cannot be changed.", Governance, { only: "activity" })], ["settings", "classic", <Classic />],
];

export default function NewApp() {
  return (
    <Shell>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/problems" element={page("Problems to fix", "Things the system noticed that need a person.", Governance, { only: "problems" })} />
        <Route path="/bank" element={<Guard section="bank">{page("Bank", "Match your bank statement with your books.", Banking)}</Guard>} />
        {PAGES.map(([s, p, el]) => <Route key={`${s}/${p}`} path={`/${s}/${p}`} element={<Guard section={s} slug={p.split("/")[0]}>{el}</Guard>} />)}
        {MENU.filter((m) => m.tabs.length && visibleTabs(m).length).map((m) => <Route key={m.key} path={m.path} element={<Navigate to={`${m.path}/${visibleTabs(m)[0].slug}`} replace />} />)}
        <Route path="*" element={<Empty title="Page not found"><Link className="button-like" to="/">Go to Home</Link></Empty>} />
      </Routes>
    </Shell>
  );
}
