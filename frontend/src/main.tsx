import { drain } from "./outbox";
import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { AnimatePresence, MotionConfig, motion } from "framer-motion";
import {
  ArrowRight,
  CalendarDays,
  ChevronDown,
  CircleHelp,
  Download,
  FileSpreadsheet,
  Plus,
  RefreshCw,
  Search,
  X,
} from "lucide-react";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "./style.css";
import { Access, Admin, type Person } from "./Access";
import mark from "./icon.svg";
import { json, setKey, type AuditEntry, type Dashboard } from "./api";
import { InstallApp } from "./InstallApp";
import { Dialog, type Panel } from "./Dialog";
import { Overview } from "./Overview";
import { AuditLog, Queue } from "./Workspace";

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

const pages = {
  overview: "Overview",
  queue: "Work Queue",
  tarms: "TaRMS Reconcile",
  audit: "Audit Log",
  exceptions: "Exception Triage",
};
export type Page = keyof typeof pages;
const tabs = ["overview", "queue", "tarms", "audit"] as const;
const commands = [
  ...Object.values(pages),
  "Add Receipts",
  "Import TaRMS",
  "Export schedule",
  "Queue guide",
  "Compare records",
] as const;
type Command = (typeof commands)[number];

function currentPage(): Page {
  const hash = location.hash.slice(1);
  return Object.hasOwn(pages, hash) ? (hash as Page) : "overview";
}

function Jump({
  close,
  choose,
}: {
  close: () => void;
  choose: (target: Command) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const results = commands.filter((name) =>
    name.toLowerCase().includes(query.trim().toLowerCase()),
  );
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  return (
    <dialog
      className="jump"
      ref={dialog}
      onCancel={close}
      aria-label="Quick jump"
      onKeyDown={(e) => {
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          const next =
            (index + (e.key === "ArrowUp" ? -1 : 1) + results.length) %
            (results.length || 1);
          setIndex(next);
          dialog.current
            ?.querySelectorAll(".result")
            [next]?.scrollIntoView({ block: "nearest" });
        }
      }}
    >
      <div className="modal-title">
        <Search />
        <input
          autoFocus
          type="search"
          aria-label="Find a screen or action"
          placeholder="Find a screen or action…"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setIndex(0);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && results[index]) choose(results[index]);
          }}
        />
        <button aria-label="Close" onClick={close}>
          <X />
        </button>
      </div>
      {results.map((name, i) => (
        <button
          key={name}
          className={"result " + (i === index ? "selected" : "")}
          onClick={() => choose(name)}
          onPointerMove={() => setIndex(i)}
        >
          {name}
          <ArrowRight />
        </button>
      ))}
      {!results.length && <p>No matching actions</p>}
    </dialog>
  );
}

function useReport<T>(
  path: string | null,
  version: number,
): { data?: T; error?: string } {
  const [result, setResult] = useState<{
    path: string;
    version: number;
    data?: T;
    error?: string;
  }>();
  useEffect(() => {
    if (!path) return;
    let active = true;
    json<T>(path)
      .then((data) => {
        if (active) setResult({ path, version, data });
      })
      .catch((e) => {
        if (active) setResult({ path, version, error: e.message });
      });
    return () => {
      active = false;
    };
  }, [path, version]);
  return result?.path === path && result.version === version ? result : {};
}

function App() {
  const [period, setPeriod] = useState(harareMonth);
  const [page, setPage] = useState(currentPage);
  const [jump, setJump] = useState(false);
  const [notice, setNotice] = useState("");
  const [panel, showPanel] = useState<Panel>();
  const [unlocked, setUnlocked] = useState(false);
  const [login, setLogin] = useState(false);
  const [person, setPerson] = useState<Person>();
  const pending = useRef<Panel | undefined>(undefined);
  function prompt() {
    setLogin(true);
  }
  function setPanel(target: Panel) {
    if (
      person?.role === "viewer" &&
      typeof target === "string" &&
      !["Queue guide", "Sample invoices"].includes(target)
    ) {
      setNotice("Read-only account. Ask a reviewer to perform this action.");
      return;
    }
    if (
      !unlocked &&
      typeof target === "string" &&
      target !== "Queue guide" &&
      target !== "Sample invoices"
    ) {
      pending.current = target;
      prompt();
    } else showPanel(target);
  }
  function lock() {
    window.dispatchEvent(new Event("clear-drafts"));
    setKey("");
    setUnlocked(false);
    setPerson(undefined);
    pending.current = undefined;
    setLogin(false);
    setNotice("");
    setOutbox("");
    setJump(false);
    reload((v) => v + 1);
    showPanel(undefined);
  }
  useEffect(() => {
    function expired() {
      lock();
      setLogin(true);
    }
    window.addEventListener("lock", expired);
    return () => window.removeEventListener("lock", expired);
  }, []);
  const [outbox, setOutbox] = useState("");
  useEffect(() => {
    if (!unlocked) return;
    let active = true;
    async function sync() {
      if (!navigator.onLine) return;
      try {
        const result = await drain();
        if (!active || !result) return;
        if (result.sent) reload((v) => v + 1);
        setOutbox(
          result.failed
            ? result.failed + " offline uploads need retry."
            : result.sent
              ? result.sent + " queued uploads saved."
              : "",
        );
      } catch {
        if (active)
          setOutbox("Cannot open the offline queue. Check device storage.");
      }
    }
    void sync();
    window.addEventListener("online", sync);
    window.addEventListener("retry-queue", sync);
    return () => {
      active = false;
      window.removeEventListener("online", sync);
      window.removeEventListener("retry-queue", sync);
    };
  }, [unlocked]);
  const [version, reload] = useState(0);
  useEffect(() => {
    const update = () => reload((v) => v + 1);
    window.addEventListener("queue-changed", update);
    return () => window.removeEventListener("queue-changed", update);
  }, []);
  const { data, error } = useReport<Dashboard>(
    unlocked ? "work-queue?period=" + period : null,
    version,
  );
  const audit = useReport<AuditEntry[]>(
    unlocked && page === "audit" ? "audit-log?period=" + period : null,
    version,
  );
  const close = () => showPanel(undefined);
  useEffect(() => {
    function navigate() {
      setNotice("");
      setPage(currentPage());
      window.scrollTo(0, 0);
    }
    function key(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (!panel && !login) setJump((v) => !v);
      }
    }
    window.addEventListener("hashchange", navigate);
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("hashchange", navigate);
      window.removeEventListener("keydown", key);
    };
  }, [panel, login]);
  function refresh(month = period, message = "", next?: Panel) {
    close();
    if (next) showPanel(next);
    setNotice(message);
    setPeriod(month);
    reload((v) => v + 1);
  }
  function choose(target: Command) {
    setJump(false);
    const dest = (Object.keys(pages) as Page[]).find(
      (key) => pages[key] === target,
    );
    if (dest) location.hash = dest;
    else if (
      target === "Add Receipts" ||
      target === "Import TaRMS" ||
      target === "Export schedule" ||
      target === "Compare records" ||
      target === "Queue guide"
    )
      setPanel(target);
  }
  const active = page === "exceptions" ? "queue" : page;
  const problem = page === "audit" ? audit.error : error;
  return (
    <Admin.Provider value={{ unlocked, prompt, person }}>
      <MotionConfig reducedMotion="user">
        <header>
          <div className="shell bar">
            <a href="#overview" className="brand">
              <img src={mark} alt="" />
              FiscalGuard <span>ZW</span>
            </a>
            <div className="utilities">
              <button
                className="trigger"
                aria-label="Quick jump"
                onClick={() => setJump(true)}
              >
                <Search />
                <span>Search</span>
                <kbd>⌘ K</kbd>
              </button>
              <Period value={period} change={refresh} />
            </div>
            <nav aria-label="Workspace">
              {tabs.map((key) => (
                <a
                  key={key}
                  aria-current={active === key ? "page" : undefined}
                  href={"#" + key}
                >
                  {pages[key]}
                </a>
              ))}
            </nav>
            <button
              className="primary"
              onClick={() => setPanel("Add Receipts")}
            >
              <Plus />
              Add Receipts
            </button>
          </div>
          <div className="shell visitor">
            <button onClick={() => setPanel("Sample invoices")}>
              Sample invoices
            </button>
            {person ? (
              <>
                <span>
                  {person.name} · {person.role}
                </span>
                <button onClick={lock}>Sign out</button>
              </>
            ) : (
              <button onClick={prompt}>Sign in</button>
            )}
          </div>
        </header>
        <main className="shell">
          {unlocked && outbox && (
            <div role="status" className="notice">
              {outbox}
              <button
                onClick={() => window.dispatchEvent(new Event("retry-queue"))}
              >
                Retry queue
              </button>
            </div>
          )}
          {notice && (
            <div className="notice" role="status">
              {notice}
              <button aria-label="Dismiss" onClick={() => setNotice("")}>
                <X />
              </button>
            </div>
          )}
          {!data && !problem && unlocked && (
            <p role="status">Loading workspace…</p>
          )}
          {problem && (
            <div role="alert">
              {problem}
              <button onClick={() => refresh()}>Retry</button>
            </div>
          )}
          <AnimatePresence
            key={person?.workspace ?? "guest"}
            mode="wait"
            initial={false}
          >
            <motion.div
              key={page}
              className="screen"
              initial={{ opacity: 0, y: 7 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -5 }}
              transition={{ duration: 0.17 }}
            >
              {page === "overview" ? (
                <Overview data={data} open={setPanel} />
              ) : (
                <section className="workspace">
                  <div className="heading">
                    <h1>{pages[page]}</h1>
                    {page !== "audit" && (
                      <div className="actions">
                        <button
                          className={page === "tarms" ? "primary" : ""}
                          onClick={() => setPanel("Import TaRMS")}
                        >
                          <FileSpreadsheet />
                          Import TaRMS
                        </button>
                        <button
                          disabled={!data?.items.length}
                          onClick={() => setPanel("Export schedule")}
                        >
                          <Download />
                          Export schedule
                        </button>
                      </div>
                    )}
                  </div>
                  {page === "audit"
                    ? audit.data && (
                        <AuditLog entries={audit.data} period={period} />
                      )
                    : data && <Queue data={data} open={setPanel} page={page} />}
                  {!unlocked && (
                    <p>
                      <button onClick={prompt}>Sign in</button> to view your
                      workspace records.
                    </p>
                  )}
                  {unlocked &&
                    !problem &&
                    !(page === "audit" ? audit.data : data) && (
                      <p role="status">Loading {pages[page]}…</p>
                    )}
                </section>
              )}
            </motion.div>
          </AnimatePresence>
        </main>
        <footer>
          <div className="shell">
            <div className="connection">
              <i className={error ? "offline" : data ? "online" : ""} />
              {!unlocked
                ? "Signed out"
                : error
                  ? "Connection failed"
                  : data
                    ? "Workspace connected"
                    : "Connecting…"}
              <button
                disabled={!unlocked}
                aria-label="Refresh workspace"
                title="Refresh workspace"
                onClick={() => refresh()}
              >
                <RefreshCw />
              </button>
            </div>
            <InstallApp />
            <button onClick={() => setPanel("Queue guide")}>
              <CircleHelp />
              Queue guide
            </button>
          </div>
        </footer>
        {login && (
          <Access
            close={() => {
              pending.current = undefined;
              setLogin(false);
            }}
            unlock={(user) => {
              setPerson(user);
              setUnlocked(true);
              setLogin(false);
              reload((v) => v + 1);
              if (pending.current) {
                if (user.role === "viewer")
                  setNotice(
                    "Read-only account. Ask a reviewer to perform this action.",
                  );
                else showPanel(pending.current);
              }
              pending.current = undefined;
            }}
          />
        )}
        {jump && <Jump close={() => setJump(false)} choose={choose} />}
        {panel && (
          <Dialog
            key={
              typeof panel === "string" ? panel : "detail" + panel.invoice_id
            }
            nextItem={
              typeof panel === "string"
                ? undefined
                : (data?.items
                    .filter(
                      (r) =>
                        r.category === "Needs review" &&
                        r.invoice_id !== panel.invoice_id,
                    )
                    .find(
                      (r) => (r.invoice_id ?? 0) < (panel.invoice_id ?? 0),
                    ) ??
                  data?.items.find(
                    (r) =>
                      r.category === "Needs review" &&
                      r.invoice_id !== panel.invoice_id,
                  ))
            }
            panel={panel}
            period={period}
            open={setPanel}
            close={close}
            refresh={refresh}
          />
        )}
      </MotionConfig>
    </Admin.Provider>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
