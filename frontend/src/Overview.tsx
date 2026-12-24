import { useState } from "react";
import {
  AreaChart,
  Area,
  ResponsiveContainer,
  CartesianGrid,
  XAxis,
  YAxis,
  Tooltip,
} from "recharts";
import {
  ArrowUpRight,
  ArrowUp,
  ChevronDown,
  FileCheck2,
  ShieldCheck,
  TriangleAlert,
  Sparkles,
  ArrowRight,
  ReceiptText,
  Building2,
  Pill,
  Radio,
  Fuel,
  ShoppingBasket,
  Ellipsis,
} from "lucide-react";
import { motion } from "framer-motion";
import { type Dashboard, type Run, money, supplier, label } from "./api";

export function Card({
  children,
  className = "",
  i = 0,
}: React.PropsWithChildren<{ className?: string; i?: number }>) {
  return (
    <motion.section
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0, transition: { delay: i * 0.055 } }}
      whileHover={{ y: -2 }}
      transition={{ type: "spring", stiffness: 300, damping: 24 }}
      className={
        "rounded-2xl border border-slate-200/80 bg-white min-w-0 " + className
      }
    >
      {children}
    </motion.section>
  );
}
const colors = ["#6bd6a6", "#ff9891", "#91b9ff"];
function Gauge({ d }: { d: Dashboard }) {
  const [focus, set] = useState("");
  let offset = 0;
  const parts = ["Approved", "Flagged", "Pending"].map((key, i) => {
    const n = d.counts[key],
      length = (n / (d.total || 1)) * 100,
      start = offset;
    offset += length;
    return { key, n, length, start, color: colors[i] };
  });
  return (
    <Card className="gauge">
      <h2>Compliance overview</h2>
      <div className="arc">
        <svg viewBox="0 -6 320 175">
          <path
            d="M 14 155 A 146 146 0 0 1 306 155"
            stroke="#f2f4f6"
            strokeWidth="23"
            fill="none"
          />
          {parts.map(
            ({ key, length, start, color }) =>
              length > 0 && (
                <path
                  key={key}
                  d="M 14 155 A 146 146 0 0 1 306 155"
                  pathLength="100"
                  stroke={color}
                  strokeWidth={focus === key ? 27 : 23}
                  opacity={focus && focus !== key ? 0.35 : 1}
                  fill="none"
                  strokeDasharray={
                    Math.max(0.1, length - (length === 100 ? 0 : 0.7)) + " 100"
                  }
                  strokeDashoffset={-start}
                  onMouseEnter={() => set(key)}
                  onMouseLeave={() => set("")}
                />
              ),
          )}
        </svg>
        <div>
          <b>{(focus ? d.counts[focus] : d.total).toLocaleString()}</b>
          {focus || "Total invoices"}
        </div>
      </div>
      <div className="flex justify-between">
        {parts.map(({ key, color, n }) => (
          <button
            key={key}
            onClick={() => set(focus === key ? "" : key)}
            onMouseEnter={() => set(key)}
            onMouseLeave={() => set("")}
            onBlur={() => set("")}
          >
            <span>
              <i style={{ background: color }} />
              {key}
            </span>
            <small>
              {n} ({d.percentages[key]}%)
            </small>
          </button>
        ))}
      </div>
    </Card>
  );
}
const dateTick = (s: string) =>
  new Date(s + "T12:00:00").toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
  });
function Trend({
  d,
  days,
  change,
}: {
  d: Dashboard;
  days: number;
  change: (n: number) => void;
}) {
  const [hide, set] = useState("");
  return (
    <Card className="trend" i={1}>
      <div className="flex justify-between items-center">
        <h2>VAT protected</h2>
        <label className="select">
          <select
            aria-label="Trend period"
            value={days}
            onChange={(e) => change(+e.target.value)}
          >
            {[7, 30, 90].map((n) => (
              <option key={n} value={n}>
                Last {n} days
              </option>
            ))}
          </select>
          <ChevronDown size={14} />
        </label>
      </div>
      <div className="flex gap-5 my-4">
        {["USD", "ZiG"].map((k, i) => (
          <button
            key={k}
            style={{ opacity: hide === k ? 0.4 : 1 }}
            onClick={() => set(hide === k ? "" : k)}
          >
            <i style={{ background: i ? "#9983f7" : "#23b780" }} />
            {k}
          </button>
        ))}
      </div>
      <div className="chart">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart
            data={d.trend}
            margin={{ left: 0, right: 12, top: 7, bottom: 0 }}
          >
            <defs>
              {["#38d598", "#a18af8"].map((c, i) => (
                <linearGradient
                  key={c}
                  id={"fill" + i}
                  x1="0"
                  x2="0"
                  y1="0"
                  y2="1"
                >
                  <stop offset="0%" stopColor={c} stopOpacity=".28" />
                  <stop offset="100%" stopColor={c} stopOpacity=".01" />
                </linearGradient>
              ))}
            </defs>
            <CartesianGrid
              vertical={false}
              strokeDasharray="4 4"
              stroke="#e6e9ed"
            />
            <XAxis
              axisLine={false}
              tickLine={false}
              tickMargin={10}
              dataKey="date"
              minTickGap={23}
              tickFormatter={dateTick}
            />
            <YAxis
              width={44}
              axisLine={false}
              tickLine={false}
              tickFormatter={(v) => (v >= 1000 ? v / 1000 + "k" : v)}
            />
            <Tooltip
              labelFormatter={(s) => dateTick(String(s))}
              formatter={(v) => money(Number(v))}
              contentStyle={{ borderRadius: 12 }}
            />
            {["USD", "ZiG"].map((k, i) => (
              <Area
                key={k}
                type="monotone"
                hide={hide === k}
                dataKey={k}
                stroke={i ? "#9983f7" : "#20b780"}
                strokeWidth={2.5}
                fill={"url(#fill" + i + ")"}
                dot={d.total <= 1}
              />
            ))}
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </Card>
  );
}
function Stats({ d }: { d: Dashboard }) {
  return (
    <div className="stats">
      {[ShieldCheck, FileCheck2, TriangleAlert].map((Icon, i) => (
        <Card key={i} i={i + 2}>
          <div className={"symbol s" + i}>
            <Icon size={20} />
          </div>
          <div>
            <p>
              {["Approval rate", "VAT protected · USD", "Flagged invoices"][i]}
            </p>
            <strong>
              {
                [
                  d.percentages.Approved + "%",
                  "$" + money(d.protected.USD),
                  d.counts.Flagged,
                ][i]
              }
            </strong>
          </div>
        </Card>
      ))}
    </div>
  );
}
export function Copilot({ d, run }: { d: Dashboard; run?: Run }) {
  const [input, set] = useState(""),
    [answer, reply] = useState("");
  function ask(q: string) {
    if (!q.trim()) return;
    const inv = run?.extracted;
    reply(
      /risk|today|summary|summar/i.test(q)
        ? "Today’s flagged VAT in Harare is USD " +
            money(d.risk.USD) +
            " and ZiG " +
            money(d.risk.ZiG) +
            ". Unsupported currencies are excluded."
        : /rules|fdms|zimra/i.test(q)
          ? "FiscalGuard checks the supplier TIN, device ID, fiscal day, receipt counter and verification code. It checks " +
            d.rate * 100 +
            "% VAT on standard items and excludes zero-rated and exempt items. This is local screening only."
          : !run || !inv
            ? "Scan or select an invoice first."
            : supplier(run) +
              " · " +
              label(run) +
              ". " +
              (run.validation.failure_reasons.join(" ") ||
                "No recorded failures.") +
              " VAT is " +
              inv.currency +
              " " +
              money(inv.vat_amount) +
              " on a total of " +
              money(inv.total_amount) +
              ".",
    );
    set("");
  }
  return (
    <Card className="copilot" i={4}>
      <h2>
        <Sparkles size={21} />
        Tax Copilot
      </h2>
      <p>
        {run
          ? "Ask about " + supplier(run) + " or your VAT."
          : "Ask about your invoices or VAT."}
      </p>
      <div className="prompt">
        {answer ? (
          <div role="status">
            {answer}
            <button onClick={() => reply("")}>Back to prompts</button>
          </div>
        ) : (
          [
            "Why was this receipt flagged?",
            "Explain ZIMRA FDMS rules",
            "Summarize today's VAT at risk",
          ].map((q) => (
            <button key={q} onClick={() => ask(q)}>
              {q}
              <ArrowUpRight size={15} />
            </button>
          ))
        )}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            ask(input);
          }}
        >
          <input
            placeholder="Ask Tax Copilot…"
            value={input}
            onChange={(e) => set(e.target.value)}
          />
          <button aria-label="Send question">
            <ArrowUp size={19} />
          </button>
        </form>
      </div>
    </Card>
  );
}
export function Table({
  rows,
  open,
  title,
  action,
}: {
  rows: Run[];
  open: (r: Run) => void;
  title: string;
  action?: React.ReactNode;
}) {
  return (
    <Card i={3} className="runs">
      <div className="flex justify-between items-center mb-3">
        <h2>{title}</h2>
        {action}
      </div>
      <div className="overflow-auto">
        <table>
          <thead>
            <tr>
              {["Supplier", "Status", "Audit date", "Amount", "VAT", ""].map(
                (k) => (
                  <th key={k}>{k}</th>
                ),
              )}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const a = r.extracted,
                Icon =
                  [Building2, Pill, Radio, Fuel, ShoppingBasket][
                    Math.abs(r.id) - 1
                  ] || ReceiptText;
              return (
                <tr key={r.id} onClick={() => open(r)}>
                  <td>
                    <div className="flex items-center gap-3">
                      <div className={"symbol s" + ((Math.abs(r.id) - 1) % 5)}>
                        <Icon size={18} />
                      </div>
                      <div>
                        {supplier(r)}
                        <small>
                          {(a.invoice_number || "Unnumbered") +
                            (r.provider === "Demo" && r.id > 0
                              ? " · Sample"
                              : "")}
                        </small>
                      </div>
                    </div>
                  </td>
                  <td>
                    <span className={label(r) + " badge"}>{label(r)}</span>
                  </td>
                  <td>
                    {new Date(r.created_at + "Z").toLocaleDateString("en-GB", {
                      day: "numeric",
                      month: "short",
                      year: "numeric",
                      timeZone: "Africa/Harare",
                    })}
                  </td>
                  <td>
                    {a.currency} {money(a.total_amount)}
                  </td>
                  <td>{money(a.vat_amount)}</td>
                  <td>
                    <button aria-label={"Inspect " + supplier(r)}>
                      <Ellipsis size={17} />
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {!rows.length && (
        <p className="py-12 text-center">No invoices here yet.</p>
      )}
    </Card>
  );
}
export function Overview({
  d,
  days,
  change,
  open,
  all,
}: {
  d: Dashboard;
  days: number;
  change: (n: number) => void;
  open: (r: Run) => void;
  all: () => void;
}) {
  return (
    <div className="overview">
      <Gauge d={d} />
      <Trend d={d} days={days} change={change} />
      <Stats d={d} />
      <Copilot key={d.recent[0]?.id} d={d} run={d.recent[0]} />
      <Table
        title="Recent audits"
        rows={d.recent}
        open={open}
        action={
          d.recent[0]?.id < 0 ? (
            <small>Demo data</small>
          ) : (
            <button onClick={all}>
              View all <ArrowRight size={15} />
            </button>
          )
        }
      />
    </div>
  );
}
