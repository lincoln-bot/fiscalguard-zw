export type Item = {
  description: string;
  quantity: number;
  unit_price: number;
  total: number;
  tax: string;
};
export type Invoice = {
  supplier_name: string;
  invoice_number: string;
  invoice_date: string;
  currency: string;
  total_amount: number;
  vat_amount: number;
  subtotal: number;
  line_items: Item[];
  confidence_score: number;
  qr_payload_raw: string | null;
  [key: string]: unknown;
};
export type Run = {
  id: number;
  state: string;
  filename: string;
  created_at: string;
  revision: number;
  provider: string;
  duplicate?: boolean;
  audit_summary?: {
    verdict_title: string;
    plain_english_explanation: string;
    recommended_action: string;
  };
  status_note?: string | null;
  extracted: Invoice;
  validation: { failure_reasons: string[]; math_discrepancy: number };
};
export type Money = { USD: number; ZiG: number };
export type Dashboard = {
  total: number;
  counts: Record<string, number>;
  percentages: Record<string, number>;
  ready_to_claim: Money;
  needs_review: Money;
  period: string;
  items: {
    invoice_id: number | null;
    invoice_number: string;
    supplier_tin: string;
    receipt_counter: string;
    category: string;
    problem: string;
    next_action: string;
    vat_amount: string;
    tarms_vat: string;
    currency: string;
  }[];
  risk: Money;
  trend: (Money & { date: string })[];
  recent: Run[];
  samples: string[];
};
let token = "";
export function setToken(value: string) {
  token = value;
}
async function send<T>(
  path: string,
  body: FormData | string | undefined,
  read: (response: Response) => Promise<T>,
): Promise<T> {
  const workspace = (localStorage.fiscalWorkspace ||= crypto.randomUUID());
  // Receipt uploads are deduplicated by digest. Never replay a review decision or a forced overwrite.
  const attempts =
    path.includes("tarms/import") ||
    path.includes("/resolve") ||
    path.includes("force=true")
      ? 1
      : 2;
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
          method: body === undefined ? "GET" : "POST",
          headers: {
            "X-Workspace": workspace,
            Authorization: "Bearer " + token,
            ...(typeof body === "string"
              ? { "Content-Type": "application/json" }
              : {}),
          },
          body,
          signal: controller.signal,
        },
      );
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
export const json = (path: string, body?: FormData | string) =>
  send(path, body, (response) => response.json());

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
export const label = (r: Run) =>
  r.state.includes("APPROVED")
    ? "Local pass"
    : r.state[0] + r.state.slice(1).toLowerCase();
export const supplier = (r: Run) => r.extracted.supplier_name || r.filename;
