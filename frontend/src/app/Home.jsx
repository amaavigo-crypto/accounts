import { Link } from "react-router-dom";
import { get } from "../finance/api";
import { Msg, inr, useLoad } from "../finance/ui";
import { Empty, Title } from "./bits";

export default function Home() {
  const h = useLoad(() => get("/api/workspace/home"));
  const todos = h.data?.todos || [];
  const m = h.data?.money;
  const now = new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" });
  const count = todos.length;
  const late = Number(m?.owed_to_you_late || 0), owed = Number(m?.owed_to_you || 0);
  return (
    <>
      <Title title={!h.data ? (h.error ? "Home" : "Loading…") : count ? `${count} ${count === 1 ? "thing needs" : "things need"} you` : "All done for now"} sub={now} />
      <Msg error={h.error} />
      {h.data && !count && <Empty title="Nothing is waiting for you"><p>New approvals, late payments and tax dates show up here.</p></Empty>}
      {count > 0 && (
        <ul className="nx-todos">
          {todos.map((t) => (
            <li key={t.key}>
              <div><strong>{t.title}</strong>{t.why && <span>{t.why}</span>}</div>
              <div className="nx-amount">{t.amount != null && inr(t.amount, t.currency)}</div>
              <Link className={t.rank <= 2 ? "button-like primary" : "button-like"} to={t.path} aria-label={`${t.action}: ${t.title}`}>{t.action}</Link>
            </li>
          ))}
        </ul>
      )}
      {m && (
        <section className="nx-card">
          <h2>Money</h2>
          <div className="nx-figures">
            <div><span>In the bank</span><strong>{inr(m.bank)}</strong><small>As per your books</small></div>
            <div><span>Clients owe you</span><strong>{inr(m.owed_to_you)}</strong><small className={late ? "bad" : ""}>{late ? `${inr(late)} is late` : "Nothing is late"}{m.foreign_open ? `. Plus ${m.foreign_open} foreign invoice${m.foreign_open > 1 ? "s" : ""}` : ""}</small></div>
            <div><span>You owe</span><strong>{inr(m.you_owe)}</strong><small>{Number(m.you_owe_week) ? `${inr(m.you_owe_week)} due within a week` : "Nothing due this week"}</small></div>
          </div>
          {owed > 0 && <><div className="nx-bar" role="img" aria-label={`${inr(late)} late out of ${inr(owed)}`}>{late > 0 && <i className="late" style={{ flexGrow: late }} />}{owed > late && <i style={{ flexGrow: owed - late }} />}</div>
            <div className="nx-bar-key"><span>Late {inr(late)}</span><span>Not due yet {inr(owed - late)}</span></div></>}
        </section>
      )}
    </>
  );
}
