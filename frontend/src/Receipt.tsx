import { Admin } from "./Access";
import { useContext, useEffect, useState, type FormEvent } from "react";
import {
  json,
  money,
  request,
  type Invoice,
  type QueueItem,
  type Run,
  type SavedRun,
} from "./api";
import type { Panel, Task } from "./Dialog";

type Props = {
  item: QueueItem;
  run: Task;
  refresh: (period: string, message: string) => void;
  open: (panel: Panel) => void;
};

export function Preview({ id }: { id: number | string }) {
  const [src, setSrc] = useState("");
  useEffect(() => {
    let active = true,
      url = "";
    request("preview/" + id)
      .then((r) => r.blob())
      .then((blob) => {
        if (active) {
          url = URL.createObjectURL(blob);
          setSrc(url);
        }
      })
      .catch(() => {
        if (active) setSrc("error");
      });
    return () => {
      active = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [id]);
  if (!src) return <p>Loading receipt…</p>;
  return src === "error" ? (
    <p role="alert">Preview unavailable</p>
  ) : (
    <a href={src} target="_blank" rel="noreferrer">
      <img src={src} alt="Original receipt" />
      Open full size
    </a>
  );
}

function Draft({ item }: { item: QueueItem }) {
  const [copied, setCopied] = useState(false);
  const request =
    item.next_action === "Message supplier"
      ? "We could not match this receipt to our TaRMS schedule. Please confirm the fiscal submission and buyer details."
      : "Please send a corrected fiscal invoice. Our checks found the following issue — " +
        item.problem +
        ".";
  const text =
    "Hello " +
    item.supplier_name +
    ",\n\nRegarding " +
    (item.invoice_number || "our receipt") +
    " dated " +
    item.invoice_date +
    ". " +
    request +
    "\n\nThank you.";
  return (
    <div className="draft">
      <label>
        Supplier message
        <textarea readOnly rows={5} value={text} />
      </label>
      <button
        type="button"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(text);
            setCopied(true);
          } catch {
            window.alert("Select and copy the message manually.");
          }
        }}
      >
        {copied ? "Copied" : "Copy message"}
      </button>
    </div>
  );
}

export function Receipt({ item, open, run, refresh }: Props) {
  const [record, setRecord] = useState<Run>();
  const [error, setError] = useState("");
  const id = item.invoice_id;
  useEffect(() => {
    if (id === null || item.category !== "Needs review") return;
    json<Run>("ledger/" + id)
      .then(setRecord)
      .catch((e) => setError(e.message));
  }, [id, item.category]);
  return (
    <div className="receipt">
      <div>
        <h3>{item.supplier_name || item.supplier_tin || "Unknown supplier"}</h3>
        <p>
          <span className="mono">{item.invoice_date}</span> · {item.category}
        </p>
        {item.supplier_vat_number && (
          <p>
            Supplier VAT number{" "}
            <b className="mono">{item.supplier_vat_number}</b>
          </p>
        )}
        {item.claim_amount && (
          <p>
            Draft claim{" "}
            <b className="mono">
              {item.currency} {money(Number(item.claim_amount))}
            </b>
          </p>
        )}
        {item.vat_amount !== null && (
          <p>
            Receipt VAT{" "}
            <b className="mono">
              {item.currency} {money(item.vat_amount)}
            </b>
          </p>
        )}
        {item.tarms_vat !== null && (
          <p>
            TaRMS VAT{" "}
            <b className="mono">
              {item.tarms_currency || item.currency}{" "}
              {money(Number(item.tarms_vat))}
            </b>
          </p>
        )}
        {item.problem !== "None" && (
          <p>
            <b>{item.problem}</b>
          </p>
        )}
        {item.next_action === "Claim" && (
          <>
            <p>
              Passed checks and matched TaRMS. This row is included in the
              schedule. Verify eligibility before claiming in TaRMS.
            </p>
            <button className="primary" onClick={() => open("Export schedule")}>
              Export schedule
            </button>
          </>
        )}
        {["Message supplier", "Request new invoice"].includes(
          item.next_action,
        ) && <Draft item={item} />}
        {item.category !== "Needs review" && item.next_action === "Review" && (
          <p>
            Check the invoice number, supplier TIN, currency and VAT against the
            original schedule. Import the corrected schedule if needed.
          </p>
        )}
        {id === null && (
          <button onClick={() => open("Import TaRMS")}>Import TaRMS</button>
        )}
        {error && <p role="alert">{error}</p>}
        {record &&
          (record.state === "FLAGGED" ? (
            <Review record={record} run={run} refresh={refresh} />
          ) : (
            <p>This receipt has changed. Reload the queue.</p>
          ))}
      </div>
      {id !== null && (
        <aside>
          <Preview id={id} />
        </aside>
      )}
    </div>
  );
}

const fields: [string, string, ("date" | "number")?][] = [
  ["supplier_name", "Supplier"],
  ["supplier_vat_number", "Supplier VAT number"],
  ["supplier_tin", "Supplier TIN"],
  ["buyer_name", "Buyer"],
  ["buyer_address", "Buyer address"],
  ["buyer_vat_number", "Buyer VAT number"],
  ["buyer_tin", "Buyer TIN"],
  ["invoice_number", "Invoice number"],
  ["invoice_date", "Invoice date", "date"],
  ["device_id", "Device ID"],
  ["verification_code", "Verification code"],
  ["fiscal_day", "Fiscal day", "number"],
  ["receipt_counter", "Daily receipt counter", "number"],
  ["receipt_global_no", "Global receipt number", "number"],
  ["currency", "Currency"],
  ["subtotal", "Subtotal", "number"],
  ["vat_amount", "VAT", "number"],
  ["total_amount", "Total", "number"],
];

function Review({
  record,
  run,
  refresh,
}: {
  record: Run;
  run: Task;
  refresh: Props["refresh"];
}) {
  const inv = record.extracted;
  const [lines, setLines] = useState(
    inv.line_items.map((line, key) => ({ ...line, key })),
  );
  const [reject, setReject] = useState(false);
  const [reviewer, setReviewer] = useState("");
  const [reason, setReason] = useState("");
  const { unlocked, prompt } = useContext(Admin);
  function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!unlocked) return prompt();
    if (!reviewer.trim() || !reason.trim()) return;
    const form = new FormData(e.currentTarget);
    const edited: Invoice = { ...inv };
    if (!reject) {
      for (const [key, , type] of fields) {
        const value = String(form.get(key)).trim();
        if (value === String(inv[key] ?? "")) continue;
        edited[key] =
          type === "number" ? (value ? Number(value) : null) : value;
      }
      for (const key of ["full_tax_invoice", "buyer_registered"]) {
        const value = form.get(key);
        edited[key] = value ? value === "yes" : null;
      }
      const numeric = (name: string) =>
        form.get(name) ? Number(form.get(name)) : null;
      if (inv.tax_table) {
        edited.tax_table = inv.tax_table.map((row, i) => ({
          ...row,
          rate: numeric("rate" + i),
          net: numeric("net" + i),
          vat: numeric("vat" + i),
          gross: numeric("gross" + i),
          tax: String(form.get("classification" + i) || "") || null,
        }));
      }
      edited.document_type = form.get("document_type");
      edited.line_items = lines.map(({ key }) => ({
        description: String(form.get("description" + key)),
        quantity: numeric("quantity" + key),
        unit_price: numeric("price" + key),
        total: numeric("total" + key),
        tax: String(form.get("tax" + key)),
      }));
    }
    run(async () => {
      const result = await json<SavedRun>(
        "exceptions/" + record.id + "/resolve",
        JSON.stringify({
          revision: record.revision,
          edited: reject ? null : edited,
          confirmed: !reject && form.has("confirmed"),
          edited_by: reviewer.trim(),
          reason: reason.trim(),
        }),
      );
      refresh(
        result.period,
        reject
          ? "Receipt rejected."
          : result.state === "FLAGGED"
            ? "Changes saved. Receipt still needs review."
            : "Passed checks. TaRMS match recalculated.",
      );
    });
  }
  return (
    <form className="review-form" onSubmit={save}>
      <h3>Review flagged fields</h3>
      <ul>
        {record.validation.failure_reasons.map((r) => (
          <li key={r}>{r}</li>
        ))}
      </ul>
      {inv.raw_text && (
        <details>
          <summary>Original transcription</summary>
          <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
            {inv.raw_text}
          </pre>
        </details>
      )}
      {inv.field_confidence && (
        <details>
          <summary>Scan confidence by field</summary>
          <p>
            Estimates from the original scan. Check low scores against the
            image.
          </p>
          {Object.entries(inv.field_confidence).map(([key, score]) => (
            <div key={key}>
              {key.replaceAll("_", " ")} · {Math.round(score * 100)}%
            </div>
          ))}
        </details>
      )}
      <fieldset disabled={reject} hidden={reject}>
        <label>
          Document type
          <select
            name="document_type"
            defaultValue={String(inv.document_type ?? "TAX_INVOICE")}
          >
            <option value="TAX_INVOICE">Tax invoice</option>
            <option value="RECEIPT">Receipt</option>
            <option value="CREDIT_NOTE">Credit note</option>
          </select>
        </label>
        <div className="fields">
          {[
            ["full_tax_invoice", "Full tax invoice requirements apply"],
            ["buyer_registered", "Buyer registered for VAT"],
          ].map(([key, label]) => (
            <label key={key}>
              {label}
              <select
                name={key}
                defaultValue={inv[key] == null ? "" : inv[key] ? "yes" : "no"}
              >
                <option value="">Unknown</option>
                <option value="yes">Yes</option>
                <option value="no">No</option>
              </select>
            </label>
          ))}
          {fields.map(([key, title, type]) => (
            <label key={key}>
              {title}
              {inv.field_confidence?.[key] != null &&
                inv[key] != null &&
                inv[key] !== "" && (
                  <small>
                    Scan {Math.round(inv.field_confidence[key] * 100)}%
                  </small>
                )}
              <input
                name={key}
                type={type || "text"}
                step="any"
                defaultValue={String(inv[key] ?? "")}
                required={["subtotal", "vat_amount", "total_amount"].includes(
                  key,
                )}
              />
            </label>
          ))}
        </div>
        {inv.tax_table?.length ? (
          <section>
            <h3>Printed tax table</h3>
            {inv.tax_table.map((row, i) => (
              <div key={i} className="fields">
                <label>
                  Classification
                  <select
                    name={"classification" + i}
                    defaultValue={row.tax ?? ""}
                  >
                    <option value="">Use printed rate</option>
                    <option value="standard">Standard</option>
                    <option value="zero_rated">Zero-rated</option>
                    <option value="exempt">Exempt</option>
                  </select>
                </label>
                {(["rate", "net", "vat", "gross"] as const).map((key) => (
                  <label key={key}>
                    {
                      {
                        rate: "Rate (%)",
                        net: "Net",
                        vat: "VAT",
                        gross: "Gross",
                      }[key]
                    }
                    <input
                      name={key + i}
                      type="number"
                      step="any"
                      defaultValue={row[key] ?? ""}
                    />
                  </label>
                ))}
              </div>
            ))}
          </section>
        ) : null}
        {inv.payments?.map((p, i) => (
          <p key={i}>
            {p.description} {p.currency} {p.amount ?? "—"}
          </p>
        ))}
        <h3>Line items and adjustments</h3>
        {lines.map((line) => (
          <div key={line.key} className="line">
            <label>
              Description
              <input
                name={"description" + line.key}
                defaultValue={line.description}
                required
              />
            </label>
            <div className="fields">
              <label>
                Quantity
                <input
                  name={"quantity" + line.key}
                  type="number"
                  step="any"
                  defaultValue={line.quantity ?? ""}
                  required={line.quantity != null || line.unit_price != null}
                />
              </label>
              <label>
                Unit price
                <input
                  name={"price" + line.key}
                  type="number"
                  step="any"
                  defaultValue={line.unit_price ?? ""}
                  required={line.quantity != null || line.unit_price != null}
                />
              </label>
              <label>
                Line total
                <input
                  name={"total" + line.key}
                  type="number"
                  step="any"
                  defaultValue={line.total ?? ""}
                  required
                />
              </label>
              <label>
                Tax
                <select
                  name={"tax" + line.key}
                  defaultValue={
                    ["zero", "unknown"].includes(line.tax) ? "" : line.tax
                  }
                  required
                >
                  <option value="">Select tax</option>
                  <option value="standard">Standard</option>
                  <option value="zero_rated">Zero-rated</option>
                  <option value="exempt">Exempt</option>
                  <option value="rounding">Rounding adjustment</option>
                  <option value="outside_vat">Outside VAT subtotal</option>
                </select>
              </label>
            </div>
            <button
              type="button"
              onClick={() => setLines(lines.filter((l) => l.key !== line.key))}
            >
              Remove line
            </button>
          </div>
        ))}
        <button
          type="button"
          onClick={() =>
            setLines([
              ...lines,
              {
                key: (lines.at(-1)?.key ?? -1) + 1,
                description: "",
                quantity: 1,
                unit_price: null,
                total: null,
                tax: "standard",
              },
            ])
          }
        >
          Add line
        </button>
      </fieldset>
      <label className="consent">
        <input
          type="checkbox"
          checked={reject}
          onChange={(e) => setReject(e.target.checked)}
        />
        Reject this receipt and remove it from the queue
      </label>
      {!reject &&
        (inv.confidence_score < 0.85 || !!inv.scan_warnings?.length) && (
          <label className="consent">
            <input type="checkbox" name="confirmed" />I checked every field and
            line item against the original. Clear the confidence warning if all
            other checks pass.
          </label>
        )}
      <label>
        Reviewer name
        <input
          required
          name="edited_by"
          value={reviewer}
          onChange={(e) => setReviewer(e.target.value)}
        />
      </label>
      <label>
        Reason
        <textarea
          required
          name="reason"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </label>
      <button
        type={unlocked ? "submit" : "button"}
        onClick={unlocked ? undefined : prompt}
        disabled={unlocked && (!reviewer.trim() || !reason.trim())}
        className={reject ? "danger" : "primary"}
      >
        {reject ? "Reject receipt" : "Save & revalidate"}
      </button>
    </form>
  );
}
