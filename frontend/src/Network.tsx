import {
  ClipboardList,
  FileSpreadsheet,
  History,
  ScanLine,
  ShieldAlert,
} from "lucide-react";
import type { OverviewProps } from "./Overview";
import { starburst } from "./starburst";
import core from "./core.svg";

const nodes = [
  {
    name: "Upload & Scan",
    icon: ScanLine,
    x: 176,
    y: 100,
  },
  {
    name: "TaRMS Sync",
    icon: FileSpreadsheet,
    x: 514,
    y: 132,
    href: "#tarms",
  },
  {
    name: "Work Queue",
    icon: ClipboardList,
    x: 562,
    y: 384,
    href: "#queue",
  },
  {
    name: "Exception Triage",
    icon: ShieldAlert,
    x: 314,
    y: 522,
    href: "#exceptions",
  },
  {
    name: "Audit Trail",
    icon: History,
    x: 93,
    y: 351,
    href: "#audit",
  },
];

// Keep the star field stable across data refreshes, animation frames and hover.
function particles() {
  let seed = 31;
  const random = () => {
    seed = (seed * 16807) % 2147483647;
    return seed / 2147483647;
  };
  return Array.from({ length: 220 }, (_, i) => (
    <i
      key={i}
      style={{
        left: random() * 100 + "%",
        top: random() * 100 + "%",
        width: 2 + random() * 2,
        opacity: random() * 0.5 + 0.08,
        background: i % 7 ? "#fff" : "var(--lime)",
      }}
    />
  ));
}
const sky = particles();
// Percentage positions keep the radii in CSS pixels as the cluster resizes.
const coordinate = (offset: number) => 50 + (offset / 96) * 50 + "%";
const bursts = nodes.map(({ x, y }) => (
  <svg className="burst" aria-hidden="true">
    {starburst(x + y).map(({ x, y, radius, opacity, delay }, i) => (
      <g key={i}>
        <line
          x1="50%"
          y1="50%"
          x2={coordinate(x)}
          y2={coordinate(y)}
          vectorEffect="non-scaling-stroke"
        />
        <circle
          cx={coordinate(x)}
          cy={coordinate(y)}
          r={radius}
          fillOpacity={opacity}
          style={{ animationDelay: delay + "s" }}
        />
      </g>
    ))}
  </svg>
));

function count(value: number | undefined, noun: string) {
  return value === undefined
    ? "Count unavailable"
    : value + " " + noun + (value === 1 ? "" : "s");
}

export function Network({ data, open }: OverviewProps) {
  const labels = [
    count(data?.total, "receipt"),
    count(data?.schedule_count, "schedule row"),
    count(data?.items.length, "queue item"),
    count(data?.counts["Needs review"], "flagged receipt"),
    count(data?.audit_count, "field change"),
  ];
  return (
    <section className="network" aria-label="Workspace shortcuts">
      <div className="sky" aria-hidden="true">
        {sky}
      </div>
      <img className="core" src={core} alt="FG" />
      {nodes.map(({ name, icon: Icon, x, y, href }, i) => {
        const content = (
          <span
            className="drift"
            style={{
              animationDelay: -i * 1.8 + "s",
              animationDuration: 4 + i * 0.5 + "s",
            }}
          >
            {bursts[i]}
            <span className="tile">
              <Icon />
            </span>
            <span className="tooltip" aria-hidden="true">
              {name}
            </span>
          </span>
        );
        const props = {
          className: "node",
          "aria-label": name,
          "aria-description": labels[i],
        };
        return (
          <div
            key={name}
            className="anchor"
            style={{
              left: x / 6.8 + "%",
              top: y / 6 + "%",
            }}
          >
            {href ? (
              <a {...props} href={href}>
                {content}
              </a>
            ) : (
              <button {...props} onClick={() => open("Add Receipts")}>
                {content}
              </button>
            )}
          </div>
        );
      })}
    </section>
  );
}
