import { enqueue } from "./outbox";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { inspectPhoto } from "./capture";
import { Camera, Download, X } from "lucide-react";
import { json, request, upload, type QueueItem, type SavedRun } from "./api";
import { Receipt, Preview } from "./Receipt";

function Samples() {
  const [names, setNames] = useState<string[]>([]);
  const [name, select] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    json<string[]>("samples")
      .then((list) => {
        setNames(list);
        select(list[0] || "");
      })
      .catch((e) => setError(e.message));
  }, []);
  if (error) return <p role="alert">{error}</p>;
  return (
    <>
      <label>
        Sample invoice
        <select value={name} onChange={(e) => select(e.target.value)}>
          {names.map((n) => (
            <option key={n}>{n}</option>
          ))}
        </select>
      </label>
      {name && <Preview key={name} id={"sample/" + encodeURIComponent(name)} />}
    </>
  );
}

export type Panel =
  | "Sample invoices"
  | "Compare records"
  | "Import TaRMS"
  | "Export schedule"
  | "Add Receipts"
  | "Queue guide"
  | QueueItem;
type Props = {
  panel: Panel;
  nextItem?: QueueItem;
  period: string;
  open: (panel: Panel) => void;
  close: () => void;
  refresh: (month: string, message: string, next?: Panel) => void;
};
export type Task = (work: () => Promise<void>) => void;

export function Dialog({
  panel,
  nextItem,
  period,
  close,
  refresh,
  open,
}: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  async function run(work: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  function schedule(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const body = new FormData(e.currentTarget);
    run(async () => {
      await json("tarms/import?period=" + period, body);
      refresh(period, "TaRMS schedule imported for " + period + ".");
    });
  }
  function compare(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const body = new FormData(e.currentTarget);
    const source = body.get("source");
    run(async () =>
      save(
        await request("records/" + source + "?period=" + period, body),
        source + "-" + period + ".csv",
      ),
    );
  }
  async function save(res: Response, filename: string) {
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    close();
  }
  function download(format: string) {
    run(async () => {
      if (format === "claims")
        return save(
          await request("tarms/claims?period=" + period),
          "claims-draft-" + period + ".xlsx",
        );
      return save(
        await request("tarms/export?period=" + period + "&format=" + format),
        "tarms-" + period + "." + format,
      );
    });
  }
  const detail = typeof panel !== "string";
  return (
    <dialog
      className={detail ? "wide" : ""}
      ref={ref}
      aria-labelledby="title"
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) close();
      }}
    >
      <div className="modal-title">
        <h2 id="title">
          {detail ? panel.invoice_number || "Receipt details" : panel}
        </h2>
        <button aria-label="Close" disabled={busy} onClick={close}>
          <X />
        </button>
      </div>
      <fieldset disabled={busy}>
        {panel === "Sample invoices" && <Samples />}
        {panel === "Queue guide" && (
          <>
            <p>
              Choose a VAT period and import the input tax schedule for that
              month. Add receipts from a PDF or photo. Each goes to its invoice
              month, or its intake month if undated.
            </p>
            <p>
              Select a supplier to inspect the original. Correct transcription
              errors only. Request a replacement if the invoice itself is
              incomplete.
            </p>
            <p>
              Ready to claim means the receipt passed local checks and matched
              the imported schedule. At Risk includes VAT awaiting review.
              Confirm eligibility before filing. FiscalGuard does not file
              claims or contact suppliers.
            </p>
            <p>
              This browser stores your workspace key. Use a separate browser
              profile for sample receipts, which count toward period totals.
            </p>
          </>
        )}
        {panel === "Compare records" && (
          <form onSubmit={compare}>
            <p>
              Compare {period} records to receipt totals. This downloads a CSV
              report without changing approvals or storing your file.
            </p>
            <label>
              Record type
              <select name="source">
                <option value="bank">Bank statement</option>
                <option value="purchases">Purchase records</option>
              </select>
            </label>
            <p>
              Include Date (YYYY-MM-DD), Invoice Number, Currency and Amount.
              Use negative bank payments and positive purchase totals. Reverse
              signs for credits.
            </p>
            <label>
              Single-sheet Excel workbook or CSV
              <input type="file" name="file" accept=".xlsx,.csv" required />
            </label>
            <button className="primary">Compare and download</button>
          </form>
        )}
        {panel === "Import TaRMS" && (
          <form onSubmit={schedule}>
            <p>
              This replaces the schedule for <b className="mono">{period}</b>.
              Include supplier TIN, VAT and either invoice number or receipt
              counter.
            </p>
            <label>
              Single-sheet Excel workbook or CSV
              <input type="file" name="file" accept=".xlsx,.csv" required />
            </label>
            <button className="primary">Import schedule</button>
            <button type="button" onClick={() => open("Compare records")}>
              Compare bank or purchase records
            </button>
          </form>
        )}
        {panel === "Add Receipts" && (
          <Upload run={run} refresh={refresh} period={period} />
        )}
        {panel === "Export schedule" && (
          <>
            <p>
              Download a reconciliation report with all rows for{" "}
              <b className="mono">{period}</b>, including unresolved items and
              their next actions. Table filters do not affect the download.
            </p>
            <div className="actions">
              <button onClick={() => download("xlsx")}>
                <Download />
                Excel (.xlsx)
              </button>
              <button onClick={() => download("csv")}>
                <Download />
                CSV
              </button>
            </div>
            <h3>TaRMS claim draft</h3>
            <p>
              Requires the original Excel download with Input Tax Claimed and
              Claimable columns. Only ready rows are included. Check amounts,
              credits and deferred rows before filing.
            </p>
            <button className="primary" onClick={() => download("claims")}>
              <Download />
              Download claim draft
            </button>
          </>
        )}
        {detail && (
          <Receipt
            nextItem={nextItem}
            item={panel}
            run={run}
            refresh={refresh}
            open={open}
          />
        )}
      </fieldset>
      {busy && <p role="status">Processing…</p>}
      {error && <p role="alert">{error}</p>}
    </dialog>
  );
}

function Upload({
  run,
  refresh,
  period,
}: {
  run: Task;
  refresh: Props["refresh"];
  period: string;
}) {
  const camera = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [provider, setProvider] = useState("Offline");
  const [consent, setConsent] = useState(false);
  const [rescan, setRescan] = useState(false);
  const [states, setStates] = useState<Record<number, string>>({});
  const [finished, setFinished] = useState("");
  function mark(i: number, state: string) {
    setStates((old) => ({ ...old, [i]: state }));
  }
  const [combine, setCombine] = useState(false);
  const [checking, setChecking] = useState(false);
  const [warnings, setWarnings] = useState<string[][]>([]);
  const replacing = useRef<number | null>(null);
  useEffect(() => {
    let cancelled = false;
    setWarnings([]);
    setChecking(!!files.length);
    async function check() {
      const results: string[][] = [];
      for (const file of files) {
        if (cancelled) return;
        results.push(await inspectPhoto(file));
      }
      if (!cancelled) {
        setWarnings(results);
        setChecking(false);
      }
    }
    void check();
    return () => {
      cancelled = true;
    };
  }, [files]);
  const external = provider !== "Offline";
  const allowed =
    files.length > 0 && !finished && !checking && (!external || consent);
  function select(list: FileList | null) {
    if (!list?.length) return;
    setStates({});
    setFinished("");
    setFiles(Array.from(list));
    setCombine(false);
    setRescan(false);
    setConsent(false);
  }
  function submit(e: FormEvent) {
    e.preventDefault();
    if (!allowed) return;
    processFiles();
  }
  function processFiles(retry?: number) {
    run(async () => {
      const results: SavedRun[] = [];
      const failed: string[] = [];
      const jobs = combine ? files.slice(0, 1) : files;
      for (const [i, file] of jobs.entries()) {
        if (retry !== undefined && retry !== i) continue;
        if (states[i] === "Saved" || states[i] === "Queued") continue;
        mark(i, "Processing…");
        try {
          if (!navigator.onLine) {
            if (external || rescan)
              throw Error("Reconnect to send to AI or reprocess.");
            await enqueue(combine ? files : [file]);
            mark(i, "Queued");
            continue;
          }
          const body = upload(file);
          if (combine)
            for (const part of files.slice(1)) body.append("parts", part);
          results.push(
            await json<SavedRun>(
              "audit/upload?provider=" +
                provider +
                (rescan ? "&force=true" : ""),
              body,
            ),
          );
          mark(i, "Saved");
        } catch (e) {
          mark(i, "Retry · " + String(e));
          failed.push(file.name);
        }
      }
      const month = results[0]?.period ?? period;
      setFinished(month);
      if (results.length) window.dispatchEvent(new Event("queue-changed"));
      if (failed.length)
        throw Error(
          "Some uploads need attention. Retry the affected files below.",
        );
    });
  }
  return (
    <form onSubmit={submit}>
      <label>
        PDF, JPEG, HEIC or PNG · Up to 12 MiB per file
        <input
          type="file"
          accept="application/pdf,image/jpeg,image/png,image/heic,image/heif,.heic,.heif"
          multiple
          onChange={(e) => select(e.target.files)}
        />
      </label>
      <input
        hidden
        type="file"
        ref={camera}
        accept="image/*"
        capture="environment"
        onChange={(e) => {
          const photo = e.target.files?.[0];
          if (!photo) return;
          const index = replacing.current;
          if (index === null) select(e.target.files);
          else {
            const next = [...files];
            next[index] = photo;
            setStates({});
            setFinished("");
            setFiles(next);
            setConsent(false);
          }
          e.target.value = "";
        }}
      />
      <button
        type="button"
        className="camera"
        onClick={() => {
          replacing.current = null;
          camera.current?.click();
        }}
      >
        <Camera />
        Take photo
      </button>
      {checking && <p role="status">Checking focus, light and edges…</p>}
      {files.map((f, i) => (
        <div key={i}>
          <small>
            {i + 1}. {f.name}
          </small>
          <div className="upload-state" role="status">
            {states[combine ? 0 : i] ?? "Waiting"}
            {states[i]?.startsWith("Retry") && (
              <button
                type="button"
                disabled={external && !consent}
                onClick={() => processFiles(i)}
              >
                Retry {i + 1}
              </button>
            )}
          </div>
          {warnings[i]?.map((message) => (
            <p role="alert" key={message}>
              {message}
            </p>
          ))}
          {!/\.pdf$/i.test(f.name) && (
            <button
              type="button"
              onClick={() => {
                replacing.current = i;
                camera.current?.click();
              }}
            >
              Retake photo {i + 1}
            </button>
          )}
        </div>
      ))}
      {files.length > 0 && files.every((f) => !/\.pdf$/i.test(f.name)) && (
        <>
          {files.length < 6 && (
            <button
              type="button"
              onClick={() => {
                replacing.current = files.length;
                camera.current?.click();
              }}
            >
              Photograph next part
            </button>
          )}
          {files.length > 1 && (
            <label className="consent">
              <input
                type="checkbox"
                checked={combine}
                onChange={(e) => {
                  setCombine(e.target.checked);
                  setConsent(false);
                }}
              />
              Combine these photos as one receipt in the order shown (up to six,
              12 MiB total). Include two overlapping lines and check joins in
              review.
            </label>
          )}
        </>
      )}
      <label>
        Extraction method
        <select
          value={provider}
          onChange={(e) => {
            setProvider(e.target.value);
            setConsent(false);
          }}
        >
          <option value="Offline">Offline OCR</option>
          <option value="Gemini">Gemini</option>
          <option value="OpenAI">OpenAI-compatible provider</option>
        </select>
      </label>
      <p>
        FiscalGuard stores uploads and review history on the server. Offline OCR
        uses no external AI. Check low-confidence scans against the original
        before confirming them.
      </p>
      {files.length === 1 && (
        <label className="consent">
          <input
            type="checkbox"
            checked={rescan}
            onChange={(e) => setRescan(e.target.checked)}
          />
          Reprocess this file if already saved. This replaces the current
          extraction and edits, keeping the audit history.
        </label>
      )}
      {external && (
        <label className="consent external">
          <input
            type="checkbox"
            required
            checked={consent}
            onChange={(e) => setConsent(e.target.checked)}
          />
          I am authorised and consent to sending these receipt images, including
          names, TINs and amounts, to{" "}
          {provider === "Gemini"
            ? "Google Gemini"
            : "the configured OpenAI-compatible provider and, if Groq fails, Google Gemini when enabled"}{" "}
          for external AI extraction.
        </label>
      )}
      {finished && (
        <>
          <p role="status">
            Saved receipts are in the queue. Offline uploads resume when signed
            in and connected.
          </p>
          <button
            className="primary"
            type="button"
            onClick={() => refresh(finished, "Upload list updated.")}
          >
            Done
          </button>
        </>
      )}
      <button className="primary" hidden={!!finished} disabled={!allowed}>
        {external ? "Send to external AI" : "Process receipts"}
      </button>
    </form>
  );
}
