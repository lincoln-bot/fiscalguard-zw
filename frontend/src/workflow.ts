import type { QueueItem } from "./api";

export function exposure(rows: QueueItem[]) {
  const groups = new Map<string, { amount: number; unknown: number }>();
  for (const r of rows) {
    if (
      !["At risk", "Needs review"].includes(r.category) ||
      r.invoice_id === null
    )
      continue;
    const key = [
      r.supplier_name || "Unknown supplier",
      r.supplier_tin,
      r.currency || "Unknown currency",
    ]
      .filter(Boolean)
      .join(" · ");
    const v = groups.get(key) ?? { amount: 0, unknown: 0 };
    if (r.vat_amount == null) v.unknown++;
    else v.amount += Math.round(r.vat_amount * 100);
    groups.set(key, v);
  }
  return Array.from(groups).sort((a, b) => b[1].amount - a[1].amount);
}

export function trace(raw: string, key: string, value: unknown) {
  const labels: Record<string, RegExp> = {
    invoice_date: /\bdate\b/i,
    invoice_number: /\b(inv|invoice|bill)\b/i,
    total_amount: /^(grand )?total\b|amount due/i,
    vat_amount: /^(vat|tax amount|total vat)\b/i,
    subtotal: /^sub.?total|^net/i,
  };
  const lines = raw.split(/\r?\n/);
  const target = String(value ?? "")
    .trim()
    .toLowerCase();
  const label =
    labels[key] ?? new RegExp("^" + key.replaceAll("_", "[ -]?"), "i");
  const match = lines.findIndex((l) => label.test(l.trim()));
  const i =
    match >= 0
      ? match
      : lines.findIndex(
          (l) => target.length >= 3 && l.toLowerCase().includes(target),
        );
  return i < 0
    ? "No matching text. Check the image."
    : "Line " + (i + 1) + " · " + lines.slice(i, i + 2).join(" / ");
}
