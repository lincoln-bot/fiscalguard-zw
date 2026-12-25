import { useEffect, useRef, useState, type FormEvent } from "react";
import { Camera, Download, X } from "lucide-react";
import {
  compressPhoto,
  json,
  request,
  upload,
  type QueueItem,
  type SavedRun,
} from "./api";
import { Receipt } from "./Receipt";

export type Panel =
  | "Import TaRMS"
  | "Export schedule"
  | "Add Receipts"
  | "Queue guide"
  | QueueItem;
type Props = {
  panel: Panel;
  period: string;
  open: (panel: Panel) => void;
  close: () => void;
  refresh: (month: string, message: string) => void;
};
export type Task = (work: () => Promise<void>) => void;

export function Dialog({ panel, period, close, refresh, open }: Props) {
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
  function download(format: string) {
    run(async () => {
      const res = await request(
        "tarms/export?period=" + period + "&format=" + format,
      );
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = "tarms-" + period + "." + format;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      close();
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
              the imported schedule. Confirm eligibility before filing.
              FiscalGuard does not file claims or contact suppliers.
            </p>
            <p>
              This browser stores your workspace key. Use a separate browser
              profile for sample receipts, which count toward period totals.
            </p>
          </>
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
          </form>
        )}
        {panel === "Add Receipts" && (
          <Upload run={run} refresh={refresh} period={period} />
        )}
        {panel === "Export schedule" && (
          <>
            <p>
              Download all rows for <b className="mono">{period}</b>, including
              unresolved items and their next actions. Table filters do not
              affect the download.
            </p>
            <div className="actions">
              <button className="primary" onClick={() => download("xlsx")}>
                <Download />
                Excel (.xlsx)
              </button>
              <button onClick={() => download("csv")}>
                <Download />
                CSV
              </button>
            </div>
          </>
        )}
        {detail && (
          <Receipt item={panel} run={run} refresh={refresh} open={open} />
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
  const external = provider !== "Offline";
  const allowed = files.length > 0 && (!external || consent);
  function select(list: FileList | null) {
    setFiles(Array.from(list ?? []));
    setRescan(false);
    setConsent(false);
  }
  function submit(e: FormEvent) {
    e.preventDefault();
    if (!allowed) return;
    run(async () => {
      const results: SavedRun[] = [];
      const failed: string[] = [];
      for (const file of files) {
        try {
          results.push(
            await json<SavedRun>(
              "audit/upload?provider=" +
                provider +
                (rescan ? "&force=true" : ""),
              upload(await compressPhoto(file)),
            ),
          );
        } catch (e) {
          failed.push(file.name + " — " + String(e));
        }
      }
      if (!results.length) throw Error(failed.join(" "));
      const months = [...new Set(results.map((r) => r.period))];
      const duplicates = results.filter((r) => r.duplicate).length;
      const message = [
        results.length -
          duplicates +
          (rescan ? " processed for " : " added for ") +
          months.join(", ") +
          ".",
        duplicates ? duplicates + " already in the ledger." : "",
        ...failed,
      ].join(" ");
      refresh(months.includes(period) ? period : months[0], message);
    });
  }
  return (
    <form onSubmit={submit}>
      <label>
        PDF, JPEG or PNG · Up to 12 MiB per file
        <input
          type="file"
          accept="application/pdf,image/jpeg,image/png"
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
        onChange={(e) => select(e.target.files)}
      />
      <button
        type="button"
        className="camera"
        onClick={() => camera.current?.click()}
      >
        <Camera />
        Take photo
      </button>
      {!!files.length && <small>{files.map((f) => f.name).join(", ")}</small>}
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
        uses no external AI. New non-sample receipts processed offline stay
        flagged for low confidence.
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
      <button className="primary" disabled={!allowed}>
        {external ? "Send to external AI" : "Process receipts"}
      </button>
    </form>
  );
}
