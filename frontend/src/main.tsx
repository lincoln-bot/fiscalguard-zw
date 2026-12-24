import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  CalendarDays,
  ChevronDown,
  CircleCheck,
  CircleHelp,
  ClipboardList,
  Download,
  FileSpreadsheet,
  Inbox,
  Plus,
  Search,
  ShieldCheck,
  TriangleAlert,
  X,
} from "lucide-react";
import "@fontsource-variable/dm-sans";
import "./style.css";
import { json, money, type Dashboard, type QueueItem } from "./api";
import { InstallApp } from "./InstallApp";
import { Dialog, type Panel } from "./Dialog";

function harareMonth() {
  return new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Africa/Harare",
    year: "numeric",
    month: "2-digit",
  }).format(new Date());
}

function Period({
  value,
  change,
}: {
  value: string;
  change: (month: string) => void;
}) {
  const current = harareMonth();
  const [year, month] = current.split("-").map(Number);
  const months = new Set([value]);
  // Include the next month for receipts dated just across a month boundary.
  for (let i = 0; i <= (year - 2024) * 12 + month; i++) {
    months.add(
      new Date(Date.UTC(year, month - i, 1)).toISOString().slice(0, 7),
    );
  }
  return (
    <label className="period">
      <CalendarDays size={17} /> VAT period:
      <select
        aria-label="VAT period"
        value={value}
        onChange={(e) => change(e.target.value)}
      >
        {[...months]
          .sort()
          .reverse()
          .map((m) => (
            <option key={m}>{m}</option>
          ))}
      </select>
      <ChevronDown size={16} />
    </label>
  );
}

const groups = [
  "All items",
  "Needs review",
  "At risk",
  "Ready to claim",
  "Schedule only",
];
function Summary({ data }: { data: Dashboard }) {
  const count = data.counts["Needs review"];
  return (
    <section className="summary panel" aria-label="VAT summary">
      {(
        [
          ["Ready to claim", data.ready_to_claim, CircleCheck, "ready"],
          ["At risk", data.at_risk, TriangleAlert, "risk"],
        ] as const
      ).map(([title, amounts, Icon, tone]) => (
        <div key={title}>
          <h2>
            <Icon className={tone} size={19} />
            {title}
          </h2>
          <div className="amounts">
            {(["USD", "ZiG"] as const).map((c) => (
              <strong key={c}>
                <span>{c}</span> {money(amounts[c])}
              </strong>
            ))}
          </div>
        </div>
      ))}
      <div>
        <h2>
          <ClipboardList className="review" size={19} />
          Needs review
        </h2>
        <strong>
          {count} <span>{count === 1 ? "item" : "items"}</span>
        </strong>
      </div>
    </section>
  );
}

function Queue({
  data,
  open,
}: {
  data: Dashboard;
  open: (panel: Panel) => void;
}) {
  const [group, setGroup] = useState(groups[0]);
  const [search, setSearch] = useState("");
  const query = search.trim().toLowerCase();
  const rows = data.items.filter(
    (item) =>
      (group === groups[0] ||
        group ===
          (item.invoice_id === null ? "Schedule only" : item.category)) &&
      [
        item.supplier_name,
        item.supplier_tin,
        item.invoice_number,
        item.receipt_counter,
      ].some((field) =>
        String(field ?? "")
          .toLowerCase()
          .includes(query),
      ),
  );
  return (
    <>
      <Summary data={data} />
      <section className="panel queue" aria-label="Work queue">
        <div className="toolbar">
          <div className="filters" role="group" aria-label="Filter by status">
            {groups.map((label) => (
              <button
                key={label}
                aria-pressed={group === label}
                onClick={() => setGroup(label)}
              >
                {label}
                {label === groups[0] && <span>{data.items.length}</span>}
              </button>
            ))}
          </div>
          <label className="search">
            <Search size={17} />
            <input
              type="search"
              aria-label="Search supplier or invoice"
              placeholder="Search supplier or invoice"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </label>
        </div>
        <table>
          <thead>
            <tr>
              {["Supplier", "Invoice", "VAT", "Problem", "Next action"].map(
                (title) => (
                  <th key={title}>{title}</th>
                ),
              )}
            </tr>
          </thead>
          <tbody>
            {rows.map((item, i) => {
              const only = item.invoice_id === null;
              const tone = only
                ? "neutral"
                : item.category === "Ready to claim"
                  ? "ready"
                  : item.category === "At risk"
                    ? "risk"
                    : "review";
              const inspect = () => open(item);
              return (
                <tr key={item.invoice_id ?? "schedule-" + i}>
                  <td>
                    <button className="supplier" onClick={inspect}>
                      {item.supplier_name ||
                        item.supplier_tin ||
                        "Unknown supplier"}
                    </button>
                    {item.supplier_name && item.supplier_tin && (
                      <small>TIN {item.supplier_tin}</small>
                    )}
                  </td>
                  <td>
                    {item.invoice_number ||
                      (item.receipt_counter
                        ? "Receipt " + item.receipt_counter
                        : "No number")}
                    <small>{item.invoice_date || "Undated"}</small>
                  </td>
                  <td className="vat">
                    {item.currency}{" "}
                    {money(item.vat_amount ?? Number(item.tarms_vat))}
                    {only && <small>TaRMS only</small>}
                  </td>
                  <td>
                    <span className={"problem " + tone}>{item.problem}</span>
                  </td>
                  <td>
                    <button
                      className="action"
                      onClick={() =>
                        open(
                          item.next_action === "Upload receipt"
                            ? "Add receipts"
                            : item,
                        )
                      }
                    >
                      {item.next_action}
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {!rows.length && (
          <div className="empty">
            <Inbox size={32} />
            {data.items.length ? (
              <>
                <h2>No matching items</h2>
                <button
                  onClick={() => {
                    setSearch("");
                    setGroup(groups[0]);
                  }}
                >
                  Clear filters
                </button>
              </>
            ) : (
              <>
                <h2>No receipts for {data.period}</h2>
                <p>
                  Import a TaRMS schedule or add receipts to start reconciling
                  VAT.
                </p>
              </>
            )}
          </div>
        )}
      </section>
      <p className="note">
        {data.schedule_imported
          ? "TaRMS schedule imported. Schedule-only rows are excluded from totals."
          : "No TaRMS schedule imported for this period. Receipts that pass checks stay at risk until matched."}
      </p>
    </>
  );
}

function App() {
  const [period, setPeriod] = useState(harareMonth);
  const [data, setData] = useState<Dashboard>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [panel, setPanel] = useState<Panel>();
  const [version, reload] = useState(0);
  useEffect(() => {
    let active = true;
    json<Dashboard>("dashboard?period=" + period)
      .then((d) => {
        if (active) setData(d);
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, [period, version]);
  function refresh(month = period, message = "") {
    setPanel(undefined);
    setNotice(message);
    setData(undefined);
    setError("");
    setPeriod(month);
    reload((v) => v + 1);
  }
  return (
    <>
      <header>
        <div className="shell">
          <div className="brand">
            <ShieldCheck size={26} />
            FiscalGuard <span>ZW</span>
          </div>
          <InstallApp />
          <button className="help" onClick={() => setPanel("Queue guide")}>
            <CircleHelp size={17} />
            Help
          </button>
        </div>
      </header>
      <main className="shell">
        <div className="heading">
          <h1>Accountant Work Queue</h1>
          <div className="actions">
            <Period value={period} change={refresh} />
            <button onClick={() => setPanel("Import TaRMS")}>
              <FileSpreadsheet />
              Import TaRMS
            </button>
            <button
              className="primary"
              onClick={() => setPanel("Add receipts")}
            >
              <Plus />
              Add receipts
            </button>
            <button
              disabled={!data?.items.length}
              onClick={() => setPanel("Export schedule")}
            >
              <Download />
              Export schedule
            </button>
          </div>
        </div>
        {notice && (
          <div className="notice" role="status">
            {notice}
            <button aria-label="Dismiss" onClick={() => setNotice("")}>
              <X />
            </button>
          </div>
        )}
        {error ? (
          <div role="alert">
            {error} <button onClick={() => refresh()}>Retry</button>
          </div>
        ) : data ? (
          <Queue data={data} open={setPanel} />
        ) : (
          <p role="status">Loading queue…</p>
        )}
      </main>
      {panel && (
        <Dialog
          key={typeof panel === "string" ? panel : "detail"}
          panel={panel}
          period={period}
          open={setPanel}
          close={() => setPanel(undefined)}
          refresh={refresh}
        />
      )}
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
