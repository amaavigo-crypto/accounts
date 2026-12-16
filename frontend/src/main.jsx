import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Link, Route, Routes } from "react-router-dom";
import App from "./App.jsx";
import Login from "./Login.jsx";
import SessionBar from "./SessionBar.jsx";
import NewApp from "./app/NewApp.jsx";
import { AskHost } from "./app/ask.jsx";
import FinanceApp from "./finance/FinanceApp.jsx";
import { getSession } from "./services/session";

// The old screens keep their addresses until the new ones replace them for good.
const Old = ({ children }) => <><Link to="/" className="back-to-new">Back to the new app</Link><SessionBar />{children}</>;

function Root() {
  const [session, setSession] = useState(getSession());
  useEffect(() => {
    const on = () => setSession(getSession());
    window.addEventListener("session-changed", on);
    return () => window.removeEventListener("session-changed", on);
  }, []);
  if (!session) return <Login />;
  return (
    <>
      <Routes>
        <Route path="/finance/*" element={<Old><FinanceApp /></Old>} />
        {["/payables", "/vendor-management", "/client-management", "/accounts-receivable"].map((p) => <Route key={p} path={p} element={<Old><App /></Old>} />)}
        <Route path="*" element={<NewApp key={session.companyId} />} />
      </Routes>
      <AskHost />
    </>
  );
}

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <BrowserRouter>
      <Root />
    </BrowserRouter>
  </React.StrictMode>
);
