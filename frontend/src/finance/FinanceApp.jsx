import { useLocation, useNavigate } from "react-router-dom";
import { Banking, Compliance, Governance, PayablesPosting, TallySync } from "./Ops";
import { Dashboard, Journals, Reports } from "./Books";
import { Receipts, TaxInvoices } from "./Sales";
import { ProformaInvoices } from "./Proforma";
import { Setup } from "./Setup";
import { ClientOnboarding } from "./Clients";
import { RevenueOps } from "./Revenue";
import { Forex } from "./Forex";
import { Budgets, Gstr2b, Tds } from "./Statutory";

export const FINANCE_PAGES = [
  { slug: "dashboard", label: "Dashboard", icon: "◫", title: "Finance dashboard", sub: "Books, receivables, sync health", el: Dashboard },
  { slug: "clients", label: "Client Onboarding", icon: "◎", title: "Client onboarding", sub: "KYC, credit, finance approval, Tally mapping → ACTIVE", el: ClientOnboarding },
  { slug: "proforma", label: "Proforma Invoices", icon: "▧", title: "Proforma invoices", sub: "Estimates before billing: pick a service, rate and GST fill in", el: ProformaInvoices },
  { slug: "tax-invoices", label: "Tax Invoices", icon: "₹", title: "GST tax invoices & credit notes", sub: "Draft → approve → issue → books → Tally", el: TaxInvoices },
  { slug: "contracts", label: "Contracts & Billing", icon: "▤", title: "Contracts, orders & recurring billing", sub: "Milestones and retainers create draft invoices", el: RevenueOps },
  { slug: "receipts", label: "Receipts & Advances", icon: "⇣", title: "Receipts, TDS and advances", sub: "Allocate bank credits to invoices", el: Receipts },
  { slug: "payables-posting", label: "Bills → Books", icon: "⇡", title: "Vendor bill & payment posting", sub: "Input GST, TDS payable, maker-checker", el: PayablesPosting },
  { slug: "forex", label: "Forex & Remittance", icon: "$", title: "Foreign currency receipts", sub: "Remittances, gain/loss, FIRC, revaluation, LUT", el: Forex },
  { slug: "journals", label: "Journals", icon: "≡", title: "Journals & day book", sub: "Balanced, approved, immutable", el: Journals },
  { slug: "reports", label: "Reports", icon: "▥", title: "Reports & registers", sub: "Trial balance, P&L, balance sheet, GST, TDS", el: Reports },
  { slug: "gstr2b", label: "GSTR-2B Matching", icon: "⇋", title: "GSTR-2B vs purchase books", sub: "Match supplier-reported invoices; ITC at risk", el: Gstr2b },
  { slug: "tds", label: "TDS Returns", icon: "%", title: "TDS deposits and Form 26Q", sub: "Deductions, challans, quarterly return", el: Tds },
  { slug: "budgets", label: "Budgets", icon: "◔", title: "Budgets vs actuals", sub: "Approved budgets, variance and overspend alerts", el: Budgets },
  { slug: "banking", label: "Bank Reconciliation", icon: "⇄", title: "Bank reconciliation", sub: "Import, suggest, confirm", el: Banking },
  { slug: "compliance", label: "Compliance", icon: "⚑", title: "Statutory compliance calendar", sub: "CA-confirmed obligations, evidence to close", el: Compliance },
  { slug: "tally", label: "Tally Sync", icon: "⟳", title: "TallyPrime sync", sub: "Outbox, connectors, read-back verification", el: TallySync },
  { slug: "governance", label: "Exceptions & Audit", icon: "!", title: "Exceptions & audit log", sub: "Everything that needs a human", el: Governance },
  { slug: "setup", label: "Setup", icon: "⚙", title: "Finance setup", sub: "Company, ledgers, tax rules, users", el: Setup },
];

const LEGACY = [
  { path: "/payables", label: "Accounts Payable", icon: "▤" },
  { path: "/vendor-management", label: "Vendor Management", icon: "♧" },
  { path: "/client-management", label: "Client Management", icon: "◎" },
  { path: "/accounts-receivable", label: "Accounts Receivable", icon: "₹" },
];

export function FinanceNav() {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  return (
    <>
      <div className="sidebar-section-label" style={{ marginTop: 18 }}>BOOKS & COMPLIANCE</div>
      <nav className="sidebar-nav">
        {FINANCE_PAGES.map((p) => (
          <div key={p.slug} className={`nav-item ${pathname === `/finance/${p.slug}` ? "active" : ""}`} onClick={() => navigate(`/finance/${p.slug}`)}>
            <span className="nav-icon">{p.icon}</span><span>{p.label}</span>
          </div>
        ))}
      </nav>
    </>
  );
}

export default function FinanceApp() {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const slug = pathname.split("/")[2] || "dashboard";
  const page = FINANCE_PAGES.find((p) => p.slug === slug) || FINANCE_PAGES[0];
  const Page = page.el;
  return (
    <div className="app-layout">
      <aside className="sidebar">
        <div className="brand-lockup">
          <div className="brand-mark brand-logo">
            <img src="https://www.amaavigo.com/public/images/seomodules/meta_image/13/logoimg.jpg" alt="Amaavigo logo" />
          </div>
          <div className="brand-copy"><h2>Amaavigo</h2><p>FINANCE WORKSPACE</p></div>
        </div>
        <div className="sidebar-section-label">WORKSPACE</div>
        <nav className="sidebar-nav">
          {LEGACY.map((l) => (
            <div key={l.path} className="nav-item" onClick={() => navigate(l.path)}><span className="nav-icon">{l.icon}</span><span>{l.label}</span></div>
          ))}
        </nav>
        <FinanceNav />
      </aside>
      <main className="main-content">
        <header className="page-header">
          <div className="page-title-copy">
            <div className="page-eyebrow">FINANCE OPERATIONS / BOOKS</div>
            <h1>{page.title}</h1>
            <p>{page.sub}</p>
          </div>
        </header>
        <Page key={slug} />
      </main>
    </div>
  );
}
