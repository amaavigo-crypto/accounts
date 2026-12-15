import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import App from "./App.jsx";
import FinanceApp from "./finance/FinanceApp.jsx";
import Login from "./Login.jsx";
import SessionBar from "./SessionBar.jsx";
import { getSession } from "./services/session";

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
      <SessionBar key={session.companyId} />
      <Routes>
        <Route path="/finance/*" element={<FinanceApp />} />
        <Route path="*" element={<App />} />
      </Routes>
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
