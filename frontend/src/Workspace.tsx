import { exposure } from "./workflow";
import { useState } from "react";
import { FileSpreadsheet, History, Inbox, Search } from "lucide-react";
import { money, type Dashboard, type AuditEntry, type QueueItem } from "./api";
import type { Panel } from "./Dialog";
import type { Page } from "./main";
import { Summary } from "./Overview";

const groups = [
  "All items",
  "Needs review",
  "At risk",
  "Ready to claim",
  "Schedule only",
];
const pageSize = 50;

function SearchBox({
  label,
  value,
  change,
}: {
  label: string;
  value: string;
  change: (text: string) => void;
}) {
  return (
    <label className="search">
      <Search />
      <input
        type="search"
        aria-label={label}
        placeholder={label}
        value={value}
        onChange={(e) => change(e.target.value)}
      />
    </label>
  );
}

function Pagination({
  total,
  page,
  change,
}: {
  total: number;
  page: number;
  change: (page: number) => void;
}) {
  return (
    total > pageSize && (
      <div className="pagination">
        <button disabled={!page} onClick={() => change(page - 1)}>
          Previous
        </button>
        {page * pageSize + 1}–{Math.min(total, (page + 1) * pageSize)} of{" "}
        {total}
        <button
          disabled={(page + 1) * pageSize >= total}
          onClick={() => change(page + 1)}
        >
          Next
        </button>
      </div>
    )
  );
}

function ReceiptRow({
  item,
  open,
  reconcile,
}: {
  item: QueueItem;
  open: (panel: Panel) => void;
  reconcile: boolean;
}) {
  const only = item.invoice_id === null;
  const flagged = item.category === "Needs review";
  const discrepancy =
    item.problem.startsWith("Differs:") || item.problem === "Currency differs";
  const inspect = () => open(item);
  return (
    <tr>
      <td>
        <button className="supplier" onClick={inspect}>
          {item.supplier_name || "Unknown supplier"}
        </button>
        {item.supplier_tin && (
          <small className="mono">TIN {item.supplier_tin}</small>
        )}
      </td>
      <td className="mono">
        {item.invoice_number ||
          (item.receipt_counter
            ? "Receipt " + item.receipt_counter
            : "No number")}
        <small>{item.invoice_date || "Undated"}</small>
      </td>
      <td className="mono amount">
        {only && reconcile ? (
          "—"
        ) : (
          <>
            {item.currency}{" "}
            {item.vat_amount !== null
              ? money(item.vat_amount)
              : only && item.tarms_vat !== null
                ? money(Number(item.tarms_vat))
                : "—"}
          </>
        )}
        {only && !reconcile && <small>TaRMS only</small>}
      </td>
      {reconcile && (
        <td className="mono amount">
          {item.tarms_vat === null ? (
            "—"
          ) : (
            <>
              {item.tarms_currency || item.currency}{" "}
              {money(Number(item.tarms_vat))}
            </>
          )}
        </td>
      )}
      <td>
        {reconcile ? (
          <span
            className={
              "badge " +
              (discrepancy
                ? "risk"
                : item.category === "Ready to claim"
                  ? "ready"
                  : "review")
            }
          >
            {only
              ? "Schedule only"
              : discrepancy
                ? "Discrepancy"
                : item.category}
          </span>
        ) : (
          <span
            className={
              "badge " + (only ? "review" : flagged ? "risk" : "ready")
            }
          >
            {only ? "Schedule only" : flagged ? "Flagged" : "Passed checks"}
          </span>
        )}
      </td>
      <td
        className={
          discrepancy ? "risk" : item.problem === "None" ? "muted" : "review"
        }
      >
        {item.problem}
      </td>
      <td>
        <button
          className="action"
          onClick={() =>
            open(item.next_action === "Upload receipt" ? "Add Receipts" : item)
          }
        >
          {item.next_action}
        </button>
      </td>
    </tr>
  );
}

export function Queue({
  data,
  open,
  page,
}: {
  data: Dashboard;
  open: (panel: Panel) => void;
  page: Page;
}) {
  const [group, setGroup] = useState(
    page === "exceptions" ? "Needs review" : groups[0],
  );
  const [search, setSearch] = useState("");
  const [current, setCurrent] = useState(0);
  const [currency, setCurrency] = useState("");
  const [supplier, setSupplier] = useState("");
  const reconcile = page === "tarms";
  const query = search.trim().toLowerCase();
  const rows = data.items.filter(
    (item) =>
      (!currency || item.currency === currency) &&
      (!supplier || (item.supplier_tin || item.supplier_name) === supplier) &&
      (group === groups[0] ||
        group ===
          (item.invoice_id === null ? "Schedule only" : item.category)) &&
      [
        item.supplier_name,
        item.supplier_tin,
        item.invoice_number,
        item.receipt_counter,
        item.problem,
      ].some((field) =>
        String(field ?? "")
          .toLowerCase()
          .includes(query),
      ),
  );
  const risks = exposure(rows);
  const titles = [
    "Supplier",
    "Invoice / Receipt",
    ...(reconcile ? ["Receipt VAT", "TaRMS VAT"] : ["VAT (USD / ZiG)"]),
    "Status",
    "Problem",
    "Next action",
  ];
  return (
    <>
      <Summary data={data} />
      <p className="note">
        <FileSpreadsheet />
        {data.schedule_imported
          ? data.schedule_count +
            " TaRMS schedule " +
            (data.schedule_count === 1 ? "row" : "rows") +
            " imported. Schedule-only rows are excluded from totals."
          : "No TaRMS schedule imported for this period. Receipts that pass checks stay at risk until matched."}
      </p>
      <section
        className="panel queue"
        aria-label={reconcile ? "Reconciliation" : "Work queue"}
      >
        <div className="tools">
          <label>
            Supplier{" "}
            <select
              value={supplier}
              onChange={(e) => {
                setSupplier(e.target.value);
                setCurrent(0);
              }}
            >
              <option value="">All suppliers</option>
              {[
                ...new Map(
                  data.items.map((i) => [
                    i.supplier_tin || i.supplier_name,
                    i.supplier_name || i.supplier_tin,
                  ]),
                ).entries(),
              ]
                .filter(([k]) => k)
                .map(([k, n]) => (
                  <option key={k} value={k}>
                    {n} · {k}
                  </option>
                ))}
            </select>
          </label>
          <label>
            Currency{" "}
            <select
              value={currency}
              onChange={(e) => {
                setCurrency(e.target.value);
                setCurrent(0);
              }}
            >
              <option value="">All currencies</option>
              <option>USD</option>
              <option>ZiG</option>
            </select>
          </label>
          <details>
            <summary>VAT at risk by supplier ({risks.length})</summary>
            {risks.map(([k, v]) => (
              <p key={k}>
                {k} · {money(v.amount / 100)}{" "}
                {v.unknown > 0 && " + " + v.unknown + " unknown"}
              </p>
            ))}
            {!risks.length && <p>No risk in this selection.</p>}
          </details>
        </div>
        <div className="toolbar">
          <div className="filters" role="group" aria-label="Filter by status">
            {groups.map((label) => (
              <button
                key={label}
                aria-pressed={group === label}
                onClick={() => {
                  setGroup(label);
                  setCurrent(0);
                }}
              >
                {label}
                {label === groups[0] && <span>{data.items.length}</span>}
              </button>
            ))}
          </div>
          <SearchBox
            label="Search supplier or invoice"
            value={search}
            change={(v) => {
              setSearch(v);
              setCurrent(0);
            }}
          />
        </div>
        <div className="table-wrap">
          <table className={reconcile ? "matching" : ""}>
            <thead>
              <tr>
                {titles.map((title) => (
                  <th key={title}>{title}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows
                .slice(current * pageSize, (current + 1) * pageSize)
                .map((item, i) => (
                  <ReceiptRow
                    key={item.invoice_id ?? "schedule-" + i}
                    item={item}
                    open={open}
                    reconcile={reconcile}
                  />
                ))}
            </tbody>
          </table>
        </div>
        {!rows.length && (
          <div className="empty">
            <Inbox />
            {data.items.length ? (
              <>
                <h2>No matching items</h2>
                <button
                  onClick={() => {
                    setSearch("");
                    setCurrency("");
                    setSupplier("");
                    setGroup(groups[0]);
                    setCurrent(0);
                  }}
                >
                  Clear filters
                </button>
              </>
            ) : (
              <>
                <h2>
                  No receipts for <span className="mono">{data.period}</span>
                </h2>
                <p>
                  Import a TaRMS schedule or add receipts to start reconciling
                  VAT.
                </p>
                <button
                  onClick={() =>
                    open(reconcile ? "Import TaRMS" : "Add Receipts")
                  }
                >
                  {reconcile ? "Import TaRMS" : "Add Receipts"}
                </button>
              </>
            )}
          </div>
        )}
        <Pagination total={rows.length} page={current} change={setCurrent} />
      </section>
    </>
  );
}

export function AuditLog({
  entries,
  period,
}: {
  entries: AuditEntry[];
  period: string;
}) {
  const [search, setSearch] = useState("");
  const [current, setCurrent] = useState(0);
  const query = search.trim().toLowerCase();
  const rows = entries.filter((e) =>
    [e.edited_by, e.reason, e.invoice_number, e.field_name, e.filename].some(
      (v) => v.toLowerCase().includes(query),
    ),
  );
  return (
    <>
      <p className="note">
        Field changes and rejections for receipts in this VAT period, including
        receipts removed from the queue.
      </p>
      <section className="panel audit">
        <div className="toolbar">
          <h2>
            <History />
            {rows.length} {rows.length === 1 ? "change" : "changes"}
          </h2>
          <SearchBox
            label="Search reviewer, invoice or field"
            value={search}
            change={(v) => {
              setSearch(v);
              setCurrent(0);
            }}
          />
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {[
                  "Date & time (UTC)",
                  "Invoice / Receipt",
                  "Field",
                  "Previous value",
                  "New value",
                  "Edited by",
                  "Reason",
                ].map((title) => (
                  <th key={title}>{title}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows
                .slice(current * pageSize, (current + 1) * pageSize)
                .map((e) => (
                  <tr key={e.id}>
                    <td className="mono">
                      {e.timestamp.split(" ")[0]}
                      <small>{e.timestamp.split(" ")[1]}</small>
                    </td>
                    <td className="mono">
                      {e.invoice_number || e.filename}
                      <small>#{e.invoice_id}</small>
                    </td>
                    <td className="mono">{e.field_name}</td>
                    <td className="mono">{e.old_value || "—"}</td>
                    <td className="mono">{e.new_value || "—"}</td>
                    <td>{e.edited_by}</td>
                    <td>{e.reason}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
        {!rows.length && (
          <div className="empty">
            <History />
            <h2>
              {query ? "No matching changes" : "No changes for " + period}
            </h2>
            <p>
              {query
                ? "Try another name or invoice number."
                : "Edits and rejections will appear here after a review."}
            </p>
          </div>
        )}
        <Pagination total={rows.length} page={current} change={setCurrent} />
      </section>
    </>
  );
}
