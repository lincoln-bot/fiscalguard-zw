import {
  CircleCheck,
  CircleDashed,
  FileSpreadsheet,
  Plus,
  TriangleAlert,
} from "lucide-react";
import { money, type Dashboard } from "./api";
import type { Panel } from "./Dialog";
import { Network } from "./Network";

export type OverviewProps = {
  data?: Dashboard;

  open: (panel: Panel) => void;
};

export function Summary({ data }: { data?: Dashboard }) {
  const count = data?.counts["Needs review"];
  return (
    <section className="summary" aria-label="VAT summary">
      {(
        [
          ["Ready to Claim", data?.ready_to_claim, CircleCheck, "ready"],
          ["At Risk", data?.at_risk, TriangleAlert, "risk"],
        ] as const
      ).map(([title, amounts, Icon, tone]) => (
        <div key={title}>
          <h2>
            <Icon className={tone} />
            {title}
          </h2>
          {(["USD", "ZiG"] as const).map((c) => (
            <strong key={c}>
              <span>{c}</span> {amounts ? money(amounts[c]) : "—"}
            </strong>
          ))}
        </div>
      ))}
      <div>
        <h2>
          <CircleDashed className="review" />
          Needs Review
        </h2>
        <strong>{count ?? "—"}</strong>
        <small>{count === 1 ? "Receipt" : "Receipts"}</small>
      </div>
    </section>
  );
}

export function Overview(props: OverviewProps) {
  const { data, open } = props;
  return (
    <div className="overview">
      <div className="intro">
        <div className="rate">
          <i />
          ZIMRA FDMS <span />
          {data
            ? (Number(data.rate) * 100).toFixed(1).replace(/\.0$/, "") + "%"
            : "—"}{" "}
          VAT
        </div>
        <h1>
          Fiscal compliance,
          <br />
          verified to the cent<span>.</span>
        </h1>
        <p>
          Automate ZIMRA FDMS receipt checks and reconcile VAT against your
          TaRMS schedule.
        </p>
        <div className="actions">
          <button className="primary" onClick={() => open("Add Receipts")}>
            <Plus />
            Add Receipts
          </button>
          <button onClick={() => open("Import TaRMS")}>
            <FileSpreadsheet />
            Import TaRMS
          </button>
        </div>
        <section className="hero-metrics" aria-label="VAT summary">
          {(
            [
              ["Ready to claim", data?.ready_to_claim],
              ["At risk", data?.at_risk],
            ] as const
          ).map(([label, amounts]) => (
            <div key={label}>
              <strong>USD {amounts ? money(amounts.USD) : "—"}</strong>
              <span>
                {label} · ZiG {amounts ? money(amounts.ZiG) : "—"}
              </span>
            </div>
          ))}
          <div>
            <strong>{data?.counts["Needs review"] ?? "—"}</strong>
            <span>Needs review</span>
          </div>
        </section>
      </div>
      <Network {...props} />
    </div>
  );
}
