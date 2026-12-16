// The whole menu in one place. `roles` = who sees it; leave out = everyone. ADMIN and AUDITOR always see everything.
// Hiding is for simplicity only: the server checks permissions on every request.
import { currentCompany } from "../services/session";

const FIN = ["ACCOUNTS", "FINANCE_REVIEWER", "APPROVER", "CA"];

export const MENU = [
  { key: "home", label: "Home", path: "/", tabs: [] },
  { key: "sales", label: "Sales", path: "/sales", tabs: [
    { slug: "invoices", label: "Invoices" },
    { slug: "owed", label: "Owed to you" },
    { slug: "received", label: "Money received", roles: FIN },
    { slug: "clients", label: "Clients" },
    { slug: "proforma", label: "Proforma" },
    { slug: "contracts", label: "Contracts and repeat billing" },
    { slug: "foreign", label: "Foreign payments", roles: FIN },
  ] },
  { key: "purchases", label: "Purchases", path: "/purchases", roles: FIN, tabs: [
    { slug: "bills", label: "Bills" },
    { slug: "upload", label: "Upload" },
    { slug: "vendors", label: "Vendors" },
  ] },
  { key: "bank", label: "Bank", path: "/bank", roles: FIN, tabs: [] },
  { key: "tax", label: "Tax", path: "/tax", roles: FIN, tabs: [
    { slug: "dates", label: "Due dates" },
    { slug: "gst", label: "GST credit check" },
    { slug: "tds", label: "TDS" },
  ] },
  { key: "reports", label: "Reports", path: "/reports", roles: FIN, tabs: [
    { slug: "summary", label: "Reports" },
    { slug: "budgets", label: "Budgets" },
    { slug: "journals", label: "Journals" },
  ] },
  { key: "settings", label: "Settings", path: "/settings", roles: FIN, tabs: [
    { slug: "setup", label: "Company setup" },
    { slug: "tally", label: "Tally" },
    { slug: "activity", label: "Activity log" },
    { slug: "classic", label: "Old screens" },
  ] },
];

export const allowed = (item) => {
  const roles = currentCompany()?.roles || [];
  return !item.roles || roles.includes("ADMIN") || roles.includes("AUDITOR") || item.roles.some((r) => roles.includes(r));
};
export const visibleTabs = (section) => section.tabs.filter(allowed);
