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
  extracted: Invoice;
  validation: { failure_reasons: string[]; math_discrepancy: number };
};
export type Money = { USD: number; ZiG: number };
export type Dashboard = {
  total: number;
  counts: Record<string, number>;
  percentages: Record<string, number>;
  protected: Money;
  risk: Money;
  trend: (Money & { date: string })[];
  recent: Run[];
  samples: string[];
  rate: number;
};
const workspace = (localStorage.fiscalWorkspace ||= crypto.randomUUID());
export async function request(path: string, body?: FormData | string) {
  const res = await fetch(
    (import.meta.env.VITE_API_URL || "") + "/api/" + path,
    {
      method: body === undefined ? "GET" : "POST",
      headers: {
        "X-Workspace": workspace,
        ...(typeof body === "string"
          ? { "Content-Type": "application/json" }
          : {}),
      },
      body,
    },
  );
  if (!res.ok) {
    const detail = (await res.json().catch(() => ({}))).detail;
    throw Error(
      typeof detail === "string"
        ? detail
        : detail?.[0]?.loc?.slice(2).join(" ") +
            " " +
            (detail?.[0]?.msg || "Request failed"),
    );
  }
  return res;
}
export const json = async (path: string, body?: FormData | string) =>
  (await request(path, body)).json();
export const money = (n: number) =>
  n.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
export const label = (r: Run) =>
  r.state === "MANUALLY_APPROVED"
    ? "Approved"
    : r.state[0] + r.state.slice(1).toLowerCase();
export const supplier = (r: Run) => r.extracted.supplier_name || r.filename;

// A read-only illustration, kept entirely outside the ledger.
export function illustration(d: Dashboard): Dashboard {
  const values = [
    400, 560, 490, 660, 900, 850, 720, 600, 690, 890, 820, 1140, 1280, 1040,
    930, 1080, 980, 810, 910, 1200, 1490, 1380, 1160, 1060, 1170, 1290, 1200,
    1450, 1660, 1590,
  ];
  const recent = [
    "Harare Hardware",
    "Bulawayo Pharmacy",
    "Mutare Telecom",
    "Gweru Fuels",
    "Masvingo Foods",
  ].map((supplier_name, i) => ({
    id: -i - 1,
    filename: d.samples[i],
    revision: 0,
    provider: "Demo",
    state: i === 1 ? "FLAGGED" : i === 3 ? "PENDING" : "APPROVED",
    created_at: new Date(Date.now() - [4, 18, 42, 76, 120][i] * 60000)
      .toISOString()
      .slice(0, 19),
    extracted: {
      supplier_name,
      invoice_number: "ZW-210" + (i + 1),
      currency: i % 2 ? "ZiG" : "USD",
      total_amount: [1248, 3860, 540, 2710, 920][i],
      vat_amount: [162.78, 530, 70.43, 353.48, 120][i],
      line_items: [],
      qr_payload_raw: null,
      confidence_score: 0.98,
      invoice_date: "",
      subtotal: 0,
    },
    validation: {
      failure_reasons:
        i === 1 ? ["VAT mismatch. Expected 503.48, found 530.00."] : [],
      math_discrepancy: i === 1 ? 26.52 : 0,
    },
  }));
  return {
    ...d,
    recent,
    total: 1248,
    counts: { Approved: 936, Flagged: 187, Pending: 125 },
    percentages: { Approved: 75, Flagged: 15, Pending: 10 },
    protected: { USD: 28450.75, ZiG: 14820.5 },
    risk: { USD: 240, ZiG: 530 },
    trend: d.trend.map((p, i) => ({
      ...p,
      USD: values[i % 30],
      ZiG: Math.round(values[(i + 4) % 30] * 0.48 + 70 * Math.sin(i)),
    })),
  };
}
