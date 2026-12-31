import { identify } from "./outbox";
export type Item = {
  description: string;
  quantity: number | null;
  unit_price: number | null;
  total: number | null;
  tax: string;
};
export type Invoice = {
  supplier_name: string;
  invoice_number: string;
  invoice_date: string;
  currency: string;
  total_amount: number | null;
  vat_amount: number | null;
  subtotal: number | null;
  line_items: Item[];
  tax_table?:
    | {
        rate: number | null;
        tax: string | null;
        net: number | null;
        vat: number | null;
        gross: number | null;
      }[]
    | null;
  payments?:
    | { description: string; amount: number | null; currency: string | null }[]
    | null;
  confidence_score: number;
  raw_text?: string | null;
  field_confidence?: Record<string, number> | null;
  scan_warnings?: string[] | null;
  qr_payload_raw: string | null;
  [key: string]: unknown;
};
export type Run = {
  suggestions?: Record<string, string>;
  supplier_status?: string;
  id: number;
  state: string;
  filename: string;
  revision: number;
  duplicate?: boolean;
  extracted: Invoice;
  validation: { failure_reasons: string[] };
};
export type SavedRun = Run & { period: string };
export type Money = { USD: number; ZiG: number };
export type QueueItem = {
  invoice_id: number | null;
  supplier_name: string;
  supplier_tin: string | null;
  supplier_vat_number?: string | null;
  claim_amount?: string | null;
  invoice_number: string;
  invoice_date: string;
  receipt_counter: string | number | null;
  currency: string;
  vat_amount: number | null;
  tarms_vat: string | null;
  tarms_currency?: string | null;
  category:
    "Ready to claim" | "At risk" | "Needs review" | "Unrecognised in TaRMS";
  problem: string;
  next_action: string;
};
export type Dashboard = {
  rate: number;
  total: number;
  schedule_count: number;
  audit_count: number;
  period: string;
  schedule_imported: boolean;
  counts: Record<string, number>;
  ready_to_claim: Money;
  at_risk: Money;
  items: QueueItem[];
};
let personalKey = "";
export function setKey(value: string) {
  personalKey = value;
  identify(value, (localStorage.fiscalWorkspace ||= crypto.randomUUID()));
}
async function send<T>(
  path: string,
  body: FormData | string | undefined,
  read: (response: Response) => Promise<T>,
  method?: "DELETE",
): Promise<T> {
  const key = personalKey;
  const workspace = (localStorage.fiscalWorkspace ||= crypto.randomUUID());
  // Never replay a review, schedule replacement or AI upload automatically.
  const attempts = !method && body === undefined ? 2 : 1;
  for (let attempt = 1; ; attempt++) {
    const controller = new AbortController();
    const timer = setTimeout(
      () => controller.abort(),
      path.startsWith("audit/") ? 90000 : 30000,
    );
    try {
      const response = await fetch(
        (import.meta.env.VITE_API_URL || "") + "/api/" + path,
        {
          method: method ?? (body === undefined ? "GET" : "POST"),
          headers: {
            "X-Workspace": workspace,
            ...(key ? { Authorization: "Bearer " + key } : {}),
            ...(typeof body === "string"
              ? { "Content-Type": "application/json" }
              : {}),
          },
          body,
          signal: controller.signal,
        },
      );
      if (
        path !== "auth/login" &&
        response.status === 401 &&
        response.headers.has("WWW-Authenticate") &&
        key === personalKey
      )
        window.dispatchEvent(new Event("lock"));
      if (!response.ok) {
        const detail = (await response.json().catch(() => null))?.detail;
        throw Error(
          typeof detail === "string"
            ? detail
            : "The audit service is unavailable. Please try again.",
        );
      }
      return await read(response);
    } catch (error) {
      if (
        !controller.signal.aborted &&
        !(error instanceof TypeError) &&
        !(error instanceof Error && error.name === "TimeoutError")
      )
        throw error;
      if (attempt >= attempts)
        throw Error(
          "Connection interrupted. Check your network and refresh the workspace.",
        );
    } finally {
      clearTimeout(timer);
    }
  }
}
export const request = (path: string, body?: FormData | string) =>
  send(path, body, async (response) => response);
export const json = <T>(path: string, body?: FormData | string) =>
  send<T>(path, body, (response) => response.json());

export function upload(file: File) {
  const body = new FormData();
  body.set("file", file);
  return body;
}

export async function compressPhoto(file: File): Promise<File> {
  if (file.size <= 1.5 * 1024 ** 2 || !file.type.startsWith("image/"))
    return file;
  const url = URL.createObjectURL(file);
  try {
    const photo = new Image();
    photo.src = url;
    await photo.decode();
    const ratio = Math.min(
      1,
      1600 / Math.max(photo.naturalWidth, photo.naturalHeight),
    );
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(photo.naturalWidth * ratio));
    canvas.height = Math.max(1, Math.round(photo.naturalHeight * ratio));
    const ctx = canvas.getContext("2d");
    if (!ctx) return file;
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(photo, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise<Blob | null>((resolve) =>
      canvas.toBlob(resolve, "image/jpeg", 0.85),
    );
    return blob && blob.size < file.size
      ? new File([blob], file.name.replace(/(\.[^.]+)?$/, ".jpg"), {
          type: blob.type,
        })
      : file;
  } catch {
    return file;
  } finally {
    URL.revokeObjectURL(url);
  }
}
export const money = (n: number) =>
  n.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });

export type AuditEntry = {
  id: number;
  invoice_id: number;
  invoice_number: string;
  filename: string;
  timestamp: string;
  edited_by: string;
  reason: string;
  field_name: string;
  old_value: string | null;
  new_value: string | null;
};

export const deleteReceipt = (id: number, revision: number) =>
  send(
    "ledger/" + id + "?confirm=delete&revision=" + revision,
    undefined,
    (response) => response.json(),
    "DELETE",
  );
