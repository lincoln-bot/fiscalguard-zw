import { Component, type ReactNode, useState, useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import { motion } from "framer-motion";
import {
  LayoutGrid,
  LogOut,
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
  setToken,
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
  "Match receipts to your TaRMS input tax schedule.",
  "Audit one invoice at a time.",
  "Run a Zimbabwean sample through the local audit pipeline.",
  "Compare flagged fields with the original before signing off.",
  "View local checks for all dates. Export matched claims for the selected VAT period.",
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
          <option value="OpenAIThenGemini">OpenAI with Gemini fallback</option>
        </select>
        <p>
          {provider === "Offline"
            ? "Documents stay on this server."
            : provider === "OpenAIThenGemini"
              ? "If the configured OpenAI-compatible service fails, the receipt will also be sent to Gemini."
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
  resolve: (edited: Invoice | null, edited_by: string, reason: string) => void;
}) {
  const [inv, set] = useState(row.extracted);
  const [reviewer, setReviewer] = useState(""),
    [reason, setReason] = useState("");
  const edit = row.state === "FLAGGED" && row.id > 0;
  const fields = Object.keys(inv).filter(
    (k) => !["line_items", "qr_payload_raw", "confidence_score"].includes(k),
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
        <Preview path={String(row.id)} />
        <Copilot run={row} d={d} />
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          resolve(inv, reviewer, reason);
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
            Verify each field against the original. Confidence (
            {(inv.confidence_score * 100).toFixed(1)}%) and QR evidence are
            read-only.
          </p>
        )}
        <div className="fields">
          {fields.map((k) => {
            const numeric =
              typeof row.extracted[k] === "number" ||
              [
                "fiscal_day",
                "receipt_counter",
                "receipt_global_no",
                "original_rate",
              ].includes(k);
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
                      {["standard", "zero_rated", "exempt"].map((t) => (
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
          <div className="fields">
            <label>
              Reviewed by
              <input
                required
                value={reviewer}
                onChange={(e) => setReviewer(e.target.value)}
              />
            </label>
            <label>
              Reason
              <input
                required
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </label>
          </div>
        )}
        {edit && (
          <div className="flex justify-between mt-5">
            <button
              type="button"
              onClick={() => {
                if (confirm("Reject this invoice?"))
                  resolve(null, reviewer, reason);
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
function Login() {
  const [signedIn, enter] = useState(false),
    [error, fail] = useState("");
  if (signedIn) return <App />;
  return (
    <main className="shell login">
      <Card className="p-8">
        <ShieldCheck size={36} />
        <h1>FiscalGuard ZW</h1>
        <form
          className="grid gap-4 mt-6"
          onSubmit={async (e) => {
            e.preventDefault();
            setToken(String(new FormData(e.currentTarget).get("secret")));
            try {
              await request("dashboard");
              enter(true);
            } catch (e) {
              setToken("");
              fail(String(e));
            }
          }}
        >
          <label className="grid gap-2">
            Administrator token
            <input
              className="border rounded-lg p-3"
              type="password"
              name="secret"
              required
              autoComplete="current-password"
            />
          </label>
          {error && <p role="alert">{error}</p>}
          <button className="primary">Sign in</button>
        </form>
      </Card>
    </main>
  );
}
function App() {
  const [page, go] = useState(0),
    [month, period] = useState(""),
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
  const d = data;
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
      json("dashboard" + (month ? "?period=" + month : "")),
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
  }, [month, page, version]);
  function refresh() {
    bump((v) => v + 1);
  }
  async function audit(input: string | File, provider = "Offline") {
    fail("");
    if (
      provider !== "Offline" &&
      !confirm(
        "I consent to sending this receipt to the configured " +
          (provider === "OpenAIThenGemini"
            ? "OpenAI-compatible and Gemini"
            : provider) +
          " service and its fallback models for extraction.",
      )
    )
      return;
    setScan({ path: "" });
    try {
      if (typeof input === "string") {
        await runAudit({ path: "sample/" + input });
      } else {
        const body = new FormData();
        body.append("file", await compressPhoto(input));
        await runAudit({
          path:
            "upload?provider=" +
            encodeURIComponent(provider) +
            (provider === "Offline" ? "" : "&consent=true"),
          body,
        });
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
  async function resolve(
    edited: Invoice | null,
    edited_by: string,
    reason: string,
  ) {
    const fields =
      edited &&
      Object.fromEntries(
        Object.entries(edited).filter(
          ([key]) => !["confidence_score", "qr_payload_raw"].includes(key),
        ),
      );
    try {
      const r = await json(
        "exceptions/" + active!.id + "/resolve",
        JSON.stringify({
          revision: active!.revision,
          edited: fields,
          edited_by,
          reason,
        }),
      );
      open(r);
      refresh();
    } catch (e) {
      fail(String(e));
    }
  }
  async function importSchedule(file: File) {
    if (!confirm("Replace the schedule for " + d!.period + " with this file?"))
      return;
    const body = new FormData();
    body.append("file", file);
    try {
      await json("tarms/import?period=" + d!.period, body);
      refresh();
    } catch (e) {
      fail(String(e));
    }
  }
  async function download(samples = false, tarms = false) {
    try {
      const url = URL.createObjectURL(
          await (
            await request(
              (tarms
                ? "tarms/export?"
                : "ledger/export?samples=" + samples + "&") +
                "period=" +
                d!.period,
            )
          ).blob(),
        ),
        a = document.createElement("a");
      a.href = url;
      a.download = samples
        ? "samples.csv"
        : (tarms ? "tarms-" : "claims-") + d!.period + ".csv";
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
              {!!data?.counts["Needs review"] && <i />}
            </button>
            <button aria-label="Help" onClick={() => show(true)}>
              <CircleHelp size={19} />
            </button>
            <button aria-label="Sign out" onClick={() => location.reload()}>
              <LogOut size={18} />
            </button>
          </div>
        </div>
      </header>
      <main className="shell">
        <div className="heading">
          <div>
            <div className="flex items-center gap-3">
              <h1>{page ? pages[page] : "Audit overview"}</h1>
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
            {(page === 0 || page === 4) && (
              <div className="flex gap-4 items-center flex-wrap mb-6">
                <label>
                  VAT period{" "}
                  <input
                    className="border rounded-lg p-2 bg-white"
                    type="month"
                    value={d.period}
                    onChange={(e) => {
                      if (e.target.value && e.target.value !== d.period) {
                        set(undefined);
                        period(e.target.value);
                      }
                    }}
                  />
                </label>
                <label className="cursor-pointer font-semibold border rounded-full bg-white px-5 py-3 focus-within:ring">
                  Import TaRMS schedule
                  <input
                    className="sr-only"
                    type="file"
                    accept=".xlsx,.csv"
                    onChange={(e) => {
                      const file = e.target.files?.[0];
                      e.target.value = "";
                      if (file) importSchedule(file);
                    }}
                  />
                </label>
                <button
                  className="primary"
                  onClick={() => download(false, true)}
                >
                  Export TaRMS CSV
                </button>
              </div>
            )}
            {page === 0 && <Overview d={d} open={open} all={() => go(4)} />}
            {page === 0 && (
              <Card className="runs schedule mt-6">
                <h2>TaRMS reconciliation · {d.period}</h2>
                <div className="overflow-auto">
                  <table>
                    <thead>
                      <tr>
                        {[
                          "Supplier TIN",
                          "Invoice / counter",
                          "Receipt VAT",
                          "TaRMS VAT",
                          "Status",
                          "Problem",
                          "Next action",
                        ].map((s) => (
                          <th key={s}>{s}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {d.items.map((r, i) => (
                        <tr key={i}>
                          {[
                            r.supplier_tin,
                            r.invoice_number || r.receipt_counter,
                            r.vat_amount && r.currency + " " + r.vat_amount,
                            r.tarms_vat,
                            r.category,
                            r.problem,
                            r.next_action,
                          ].map((v, j) => (
                            <td key={j}>{v || "—"}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {!d.items.length && (
                  <p className="py-6">
                    No receipts or schedule entries for this period.
                  </p>
                )}
              </Card>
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
              Select a row to inspect it and ask Tax Copilot about the result.
            </p>
            <p>
              Review flagged invoices in Exception Triage. Only matched, locally
              valid receipts enter the claims CSV. Checks are local and do not
              confirm registration with ZIMRA. This browser holds your workspace
              key.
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
              "Checking VAT for the invoice date",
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
    <Login />
  </WorkspaceBoundary>,
);
