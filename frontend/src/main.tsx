import { Component, type ReactNode, useState, useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import { motion } from "framer-motion";
import {
  LayoutGrid,
  Camera,
  ScanLine,
  Files,
  ListChecks,
  BookOpen,
  Bell,
  CircleHelp,
  ShieldCheck,
  Plus,
  UploadCloud,
  FileText,
  X,
  Download,
  Check,
  LoaderCircle,
} from "lucide-react";
import "@fontsource-variable/dm-sans";
import "./style.css";
import {
  compressPhoto,
  json,
  request,
  illustration,
  supplier,
  label,
  type Run,
  type Dashboard,
  type Invoice,
} from "./api";
import { Card, Overview, Table, Copilot } from "./Overview";
import { InstallApp } from "./InstallApp";

const pages = [
  "Overview",
  "Live Scanner",
  "Sample Invoices",
  "Exception Triage",
  "Ledger",
];
const descriptions = [
  "Monitor invoice compliance and track protected VAT.",
  "Audit one invoice at a time.",
  "Run a Zimbabwean sample through the local audit pipeline.",
  "Compare flagged fields with the original before signing off.",
  "Export approved invoices. Sample records download separately.",
];
function EngineWait() {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), 3000);
    return () => clearTimeout(timer);
  }, []);
  return slow ? <strong role="status">Waking up audit engine...</strong> : null;
}
function Preview({ path, body }: { path: string; body?: FormData }) {
  const [src, set] = useState("");
  useEffect(() => {
    let url = "",
      active = true;
    const file = body?.get("file");
    if (file instanceof File && file.type.startsWith("image/")) {
      url = URL.createObjectURL(file);
      set(url);
      return () => URL.revokeObjectURL(url);
    }
    request(path ? "preview/" + path : "preview", body)
      .then((res) => res.blob())
      .then((blob) => {
        if (active) {
          url = URL.createObjectURL(blob);
          set(url);
        }
      })
      .catch(() => set("error"));
    return () => {
      active = false;
      URL.revokeObjectURL(url);
    };
  }, [path, body]);
  return src === "error" ? (
    <p>Preview unavailable</p>
  ) : src ? (
    <a target="_blank" rel="noreferrer" href={src}>
      <img alt="Invoice preview" src={src} />
    </a>
  ) : (
    <LoaderCircle className="animate-spin" />
  );
}
function Scanner({
  scan,
}: {
  scan: (s: File | string, provider?: string) => void;
}) {
  const [provider, set] = useState("Offline");
  const camera = useRef<HTMLInputElement>(null);
  function onFile(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (file) scan(file, provider);
  }
  return (
    <Card className="scanner">
      <input
        hidden
        ref={camera}
        type="file"
        accept="image/*"
        capture="environment"
        onChange={onFile}
      />
      <button
        className="primary camera"
        onClick={() => camera.current?.click()}
      >
        <Camera /> Snap Receipt Photo
      </button>
      <label
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          if (e.dataTransfer.files[0]) scan(e.dataTransfer.files[0], provider);
        }}
      >
        <UploadCloud size={38} />
        <h2>Drop your invoice or click to upload</h2>
        <p>PDF, PNG or JPG · Up to 12 MiB</p>
        <input type="file" accept="image/*,application/pdf" onChange={onFile} />
      </label>
      <div className="flex gap-4 items-center flex-wrap">
        Extraction method
        <select value={provider} onChange={(e) => set(e.target.value)}>
          <option value="Offline">Offline OCR</option>
          <option>Gemini</option>
          <option>OpenAI</option>
        </select>
        <p>
          {provider === "Offline"
            ? "Documents stay on this server."
            : provider === "OpenAI"
              ? "The configured OpenAI or OpenRouter service may send the image to fallback vision models."
              : "The invoice image will be sent to Gemini."}
        </p>
      </div>
    </Card>
  );
}
function Detail({
  row,
  rescan,
  d,
  resolve,
}: {
  row: Run;
  rescan: () => void;
  d: Dashboard;
  resolve: (edited: Invoice | null) => void;
}) {
  const [inv, set] = useState(row.extracted);
  const edit = row.state === "FLAGGED" && row.id > 0;
  const fields = Object.keys(inv).filter(
    (k) => !["line_items", "qr_payload_raw"].includes(k),
  );
  return (
    <div className="detail">
      {row.audit_summary && (
        <section
          className="dossier"
          data-approved={row.state.includes("APPROVED")}
          aria-label="Audit Dossier"
        >
          <strong>Audit Dossier</strong>
          <h2>{row.audit_summary.verdict_title}</h2>
          {row.status_note && <p>{row.status_note}</p>}
          <p>{row.audit_summary.plain_english_explanation}</p>
          <b>Recommended action</b>
          <p>{row.audit_summary.recommended_action}</p>
        </section>
      )}
      <div>
        {row.id > 0 ? (
          <Preview path={String(row.id)} />
        ) : (
          <p>Illustrative demo record</p>
        )}
        <Copilot run={row} d={d} />
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          resolve(inv);
        }}
      >
        <h2>
          {supplier(row)}{" "}
          <span className={label(row) + " badge"}>{label(row)}</span>
        </h2>
        <div className="flex flex-wrap items-center gap-2 my-2">
          <p>
            {row.provider} · {row.filename}
          </p>
          {row.duplicate && (
            <>
              <span>Already audited</span>
              <button type="button" className="primary" onClick={rescan}>
                Re-Scan Fresh
              </button>
            </>
          )}
        </div>
        {row.validation.failure_reasons.map((s) => (
          <p className="text-red-700 my-2" key={s}>
            {s}
          </p>
        ))}
        {edit && (
          <p className="my-3">
            Verify every field against the source. Set confidence to 1 only
            after full verification.
          </p>
        )}
        <div className="fields">
          {fields.map((k) => {
            const numeric =
              typeof row.extracted[k] === "number" ||
              ["fiscal_day", "receipt_counter"].includes(k);
            return (
              <label key={k}>
                {k.replaceAll("_", " ")}
                <input
                  disabled={!edit}
                  type={numeric ? "number" : "text"}
                  step="any"
                  value={String(inv[k] ?? "")}
                  onChange={(e) =>
                    set({
                      ...inv,
                      [k]: numeric
                        ? e.target.value === ""
                          ? null
                          : +e.target.value
                        : e.target.value,
                    })
                  }
                />
              </label>
            );
          })}
        </div>
        <h3>Line items</h3>
        {inv.line_items.map((item, i) => (
          <div className="fields mb-3" key={i}>
            {Object.entries(item).map(([key, v]) => {
              function update(value: string) {
                set({
                  ...inv,
                  line_items: inv.line_items.map((it, j) =>
                    i === j
                      ? { ...it, [key]: typeof v === "number" ? +value : value }
                      : it,
                  ),
                });
              }
              return (
                <label key={key}>
                  {key.replace("_", " ")}
                  {key === "tax" ? (
                    <select
                      disabled={!edit}
                      value={v}
                      onChange={(e) => update(e.target.value)}
                    >
                      {["standard", "zero", "exempt"].map((t) => (
                        <option key={t}>{t}</option>
                      ))}
                    </select>
                  ) : (
                    <input
                      disabled={!edit}
                      value={v}
                      type={typeof v === "number" ? "number" : "text"}
                      step="any"
                      onChange={(e) => update(e.target.value)}
                    />
                  )}
                </label>
              );
            })}
            {edit && (
              <button
                type="button"
                onClick={() =>
                  set({
                    ...inv,
                    line_items: inv.line_items.filter((_, j) => j !== i),
                  })
                }
              >
                Remove item
              </button>
            )}
          </div>
        ))}
        {edit && (
          <button
            type="button"
            onClick={() =>
              set({
                ...inv,
                line_items: [
                  ...inv.line_items,
                  {
                    description: "",
                    quantity: 1,
                    total: 0,
                    unit_price: 0,
                    tax: "standard",
                  },
                ],
              })
            }
          >
            + Add item
          </button>
        )}
        <details>
          <summary>QR payload</summary>
          {inv.qr_payload_raw || "No QR decoded"}
        </details>
        {edit && (
          <div className="flex justify-between mt-5">
            <button
              type="button"
              onClick={() => {
                if (confirm("Reject this invoice?")) resolve(null);
              }}
            >
              Reject invoice
            </button>
            <button className="primary">Save & revalidate</button>
          </div>
        )}
      </form>
    </div>
  );
}
function App() {
  const [page, go] = useState(0),
    [days, period] = useState(30),
    [data, set] = useState<Dashboard>(),
    [rows, list] = useState<Run[]>([]),
    [error, fail] = useState(""),
    [active, open] = useState<Run>(),
    [help, show] = useState(false),
    [scan, setScan] = useState<{ path: string; body?: FormData }>(),
    [step, progress] = useState(0),
    [version, bump] = useState(0);
  const lastUpload = useRef<{ path: string; body?: FormData } | null>(null);
  const modal = useRef<HTMLDialogElement>(null);
  const demo = data?.total === 0 && !data.recent.length;
  const d = data && demo && page === 0 ? illustration(data) : data;
  const visible = !!(active || help || scan);
  useEffect(() => {
    if (visible) modal.current?.showModal();
    else modal.current?.close();
  }, [visible]);
  useEffect(() => {
    let valid = true;
    fail("");
    list([]);
    Promise.all([
      json("dashboard?days=" + days),
      page >= 3 ? json(page === 3 ? "exceptions" : "ledger") : [],
    ])
      .then(([a, b]) => {
        if (valid) {
          set(a);
          list(b);
        }
      })
      .catch((e) => {
        if (valid) fail(e.message);
      });
    return () => {
      valid = false;
    };
  }, [days, page, version]);
  function refresh() {
    bump((v) => v + 1);
  }
  async function audit(input: string | File, provider = "Offline") {
    fail("");
    setScan({ path: "" });
    try {
      if (typeof input === "string") {
        await runAudit({ path: "sample/" + input });
      } else {
        const body = new FormData();
        body.append("file", await compressPhoto(input));
        await runAudit({ path: "upload?provider=" + provider, body });
      }
    } catch (e) {
      fail(String(e));
      setScan(undefined);
    }
  }
  async function runAudit(
    upload: { path: string; body?: FormData },
    force = false,
  ) {
    const { path, body } = upload;
    fail("");
    progress(0);
    setScan({ path: body ? "" : path, body });
    const timer = setInterval(() => progress((s) => Math.min(s + 1, 2)), 850);
    try {
      const query = force ? (body ? "&force=true" : "?force=true") : "";
      const r = await json("audit/" + path + query, body ?? new FormData());
      lastUpload.current = r.duplicate ? upload : null;
      open(r);
      refresh();
    } catch (e) {
      fail(String(e));
    } finally {
      clearInterval(timer);
      setScan(undefined);
    }
  }
  async function resolve(edited: Invoice | null) {
    try {
      const r = await json(
        "exceptions/" + active!.id + "/resolve",
        JSON.stringify({ revision: active!.revision, edited }),
      );
      open(r);
      refresh();
    } catch (e) {
      fail(String(e));
    }
  }
  async function download(samples = false) {
    try {
      const url = URL.createObjectURL(
          await (await request("ledger/export?samples=" + samples)).blob(),
        ),
        a = document.createElement("a");
      a.href = url;
      a.download = samples ? "samples.csv" : "fiscalguard.csv";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      fail(String(e));
    }
  }
  function close() {
    if (!scan) {
      lastUpload.current = null;
      show(false);
      open(undefined);
      fail("");
    }
  }
  const alert = error && (
    <div role="alert">
      {error} <button onClick={refresh}>Refresh</button>
    </div>
  );
  return (
    <>
      <header>
        <div className="shell">
          <div className="brand">
            <ShieldCheck size={32} strokeWidth={2.5} />
            FiscalGuard <span>ZW</span>
          </div>
          <nav>
            {[LayoutGrid, ScanLine, Files, ListChecks, BookOpen].map(
              (Icon, i) => (
                <button
                  key={i}
                  className={page === i ? "selected" : ""}
                  onClick={() => go(i)}
                >
                  <Icon size={17} />
                  {pages[i]}
                </button>
              ),
            )}
          </nav>
          <InstallApp />
          <div className="tools">
            <button aria-label="Review notifications" onClick={() => go(3)}>
              <Bell size={19} />
              {!!data?.counts.Flagged && <i />}
            </button>
            <button aria-label="Help" onClick={() => show(true)}>
              <CircleHelp size={19} />
            </button>
            <span>FG</span>
          </div>
        </div>
      </header>
      <main className="shell">
        <div className="heading">
          <div>
            <div className="flex items-center gap-3">
              <h1>{page ? pages[page] : "Audit overview"}</h1>
              {demo && !page && (
                <small title="Illustration until your first audit">
                  Demo data
                </small>
              )}
            </div>
            <p>{descriptions[page]}</p>
          </div>
          {page === 4 ? (
            <div className="flex gap-4 items-center flex-wrap">
              {rows.some(
                (r) => r.provider === "Demo" && r.state.includes("APPROVED"),
              ) && (
                <button onClick={() => download(true)}>
                  <Download size={16} />
                  Sample CSV
                </button>
              )}
              <button className="primary" onClick={() => download()}>
                <Download />
                Export CSV
              </button>
            </div>
          ) : (
            page !== 1 && (
              <button className="primary" onClick={() => go(1)}>
                <Plus />
                Scan invoice
              </button>
            )
          )}
        </div>
        {!visible && alert}
        {d ? (
          <>
            {page === 0 && (
              <Overview
                d={d}
                days={days}
                change={period}
                open={open}
                all={() => go(4)}
              />
            )}
            {page === 1 && <Scanner scan={audit} />}
            {page === 2 && (
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {d.samples.map((name, i) => (
                  <Card key={name} i={i}>
                    <button className="sample" onClick={() => audit(name)}>
                      <FileText />
                      {name}
                      <ScanLine className="ml-auto" />
                    </button>
                  </Card>
                ))}
              </div>
            )}
            {page >= 3 && (
              <Table
                title={page === 3 ? "Awaiting review" : "All invoices"}
                rows={rows}
                open={open}
              />
            )}
          </>
        ) : (
          !error && (
            <>
              <LoaderCircle className="animate-spin" />
              <EngineWait />
            </>
          )
        )}
      </main>
      <dialog
        ref={modal}
        onCancel={(e) => {
          e.preventDefault();
          close();
        }}
      >
        {!scan && (
          <button className="close" aria-label="Close" onClick={close}>
            <X />
          </button>
        )}
        {visible && alert}
        {help && (
          <div className="p-6 max-w-lg">
            <h2>Using FiscalGuard ZW</h2>
            <p className="my-4">
              Start with Sample Invoices or upload one receipt in Live Scanner.
              The demo overview clears after your first audit. Select a row to
              inspect it and ask Tax Copilot about the result.
            </p>
            <p>
              Review flagged invoices in Exception Triage. Only approved records
              enter the CSV. Checks are local and do not confirm registration
              with ZIMRA. This browser holds your workspace key.
            </p>
          </div>
        )}
        {scan && (
          <div className="scanning">
            <div>
              {(scan.path || scan.body) && <Preview {...scan} />}
              <motion.hr
                initial={{ top: "0%" }}
                animate={{ top: "98%" }}
                transition={{
                  repeat: Infinity,
                  repeatType: "reverse",
                  duration: 1.4,
                }}
              />
            </div>
            <h2>Scanning invoice</h2>
            {(scan.path || scan.body) && <EngineWait />}
            {[
              "Decoding QR",
              "Extracting Line Items",
              "Auditing " + data!.rate * 100 + "% ZIMRA VAT",
            ].map((s, i) => (
              <p key={s} style={{ opacity: i > step ? 0.4 : 1 }}>
                {i < step ? (
                  <Check />
                ) : (
                  <LoaderCircle className={i === step ? "animate-spin" : ""} />
                )}
                {s}
              </p>
            ))}
          </div>
        )}
        {active && !scan && d && (
          <Detail
            key={active.id + "-" + active.revision}
            row={active}
            rescan={() =>
              lastUpload.current && runAudit(lastUpload.current, true)
            }
            d={active.id > 0 ? data! : d}
            resolve={resolve}
          />
        )}
      </dialog>
    </>
  );
}
class WorkspaceBoundary extends Component<{ children: ReactNode }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <section className="recovery" role="alert">
        <ShieldCheck size={40} />
        <h1>Something hiccuped</h1>
        <p>Reload the workspace and check the ledger before scanning again.</p>
        <button className="primary" onClick={() => window.location.reload()}>
          Reload Workspace
        </button>
      </section>
    );
  }
}
createRoot(document.getElementById("root")!).render(
  <WorkspaceBoundary>
    <App />
  </WorkspaceBoundary>,
);
