import { memo, useState } from "react";
import { motion, useReducedMotion } from "framer-motion";
import {
  ClipboardList,
  FileSpreadsheet,
  History,
  ScanLine,
  ShieldAlert,
} from "lucide-react";
import type { OverviewProps } from "./Overview";
import core from "./core.svg";

const nodes = [
  {
    name: "Upload & Scan",
    icon: ScanLine,
    x: 176,
    y: 100,
    path: "Q265 152 176 100",
  },
  {
    name: "TaRMS Sync",
    icon: FileSpreadsheet,
    x: 514,
    y: 132,
    path: "Q409 155 514 132",
    href: "#tarms",
  },
  {
    name: "Work Queue",
    icon: ClipboardList,
    x: 562,
    y: 384,
    path: "Q453 296 562 384",
    href: "#queue",
  },
  {
    name: "Exception Triage",
    icon: ShieldAlert,
    x: 314,
    y: 522,
    path: "Q368 428 314 522",
    href: "#exceptions",
  },
  {
    name: "Audit Trail",
    icon: History,
    x: 93,
    y: 351,
    path: "Q219 280 93 351",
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
  const stars = Array.from({ length: 420 }, (_, i) => {
    const x = random() * 990 - 135,
      y = random() * 880 - 140;
    return (
      <circle
        key={i}
        cx={x}
        cy={y}
        r={0.45 + random() * 1.15}
        opacity={random() * 0.5 + 0.08}
        fill={i % 7 ? "#fff" : "#d4f34a"}
      />
    );
  });
  const clusters = [
    [73, 211],
    [395, 52],
    [599, 242],
    [506, 516],
    [143, 482],
    [760, 337],
    [237, 224],
    [462, 397],
    [-15, 540],
    [638, 39],
  ];
  return (
    <>
      {stars}
      {clusters.map(([x, y], i) => (
        <g
          key={i}
          transform={`translate(${x},${y}) rotate(${i * 53})`}
          opacity={i > 4 ? 0.52 : 0.9}
        >
          {Array.from({ length: 24 }, (_, j) => {
            const angle = random() * Math.PI * 2;
            const dx = Math.cos(angle) * (16 + random() * 60),
              dy = Math.sin(angle) * (9 + random() * 34);
            return (
              <g key={j} opacity={random() * 0.68 + 0.15}>
                <path
                  d={`M0 0L${dx} ${dy}`}
                  stroke="#cbd2b9"
                  strokeOpacity=".38"
                  strokeWidth=".7"
                />
                <circle
                  cx={dx}
                  cy={dy}
                  r={random() * 2.5 + 0.9}
                  fill={j % 11 ? "#d3d8cb" : "#d4f34a"}
                />
              </g>
            );
          })}
          <circle r="6" stroke="#d4f34a" strokeOpacity=".5" fill="#131510" />
          <circle r="2" fill="#d4f34a" />
        </g>
      ))}
    </>
  );
}
const sky = particles();
const Orbit = memo(function Orbit() {
  return (
    <svg className="sky" viewBox="-200 -200 1080 1000" aria-hidden="true">
      <defs>
        <radialGradient id="star">
          <stop stopColor="#f6ffc4" />
          <stop offset=".2" stopColor="#ddff4c" />
          <stop offset=".32" stopColor="#c2ef2c" stopOpacity=".42" />
          <stop offset="1" stopColor="#c2ef2c" stopOpacity="0" />
        </radialGradient>
      </defs>
      <g transform="translate(340 300)" fill="none" stroke="#dfeac8">
        {[
          [118, 118, 0],
          [155, 155, 0],
          [240, 208, -21],
          [317, 264, -21],
          [408, 316, -21],
          [535, 387, -21],
          [650, 467, -21],
          [747, 540, -21],
          [396, 120, -22],
          [372, 143, 26],
        ].map(([rx, ry, angle], i) => (
          <g key={i} transform={`rotate(${angle})`}>
            <ellipse
              rx={rx}
              ry={ry}
              strokeWidth={i === 1 ? 1.7 : 1}
              strokeDasharray={i === 1 ? "1 6" : i === 4 ? "4 7" : undefined}
              opacity={i < 4 ? 0.23 : i < 8 ? 0.1 : 0.14}
            />
            {Array.from({ length: 12 }, (_, n) => {
              const a = n * 2.4 + i * 1.37;
              return (
                <circle
                  key={n}
                  cx={Math.sin(a) * rx}
                  cy={Math.cos(a) * ry}
                  fill={n === 2 || n === 7 ? "url(#star)" : "#f2f5ea"}
                  stroke="none"
                  r={n === 2 || n === 7 ? 11 : ((n + i) % 3) + 1.3}
                  opacity={n === 2 || n === 7 ? 0.96 : 0.3 + ((i * n) % 6) / 10}
                />
              );
            })}
          </g>
        ))}
        <g className="orbit">
          <circle
            r="120"
            strokeDasharray="68 219 8 61 12 150"
            stroke="#d4f34a"
            opacity=".76"
          />
          <circle cx="120" r="16" stroke="none" fill="url(#star)" />
          <circle cx="-155" r="3" stroke="none" fill="#cfd6c0" />
        </g>
      </g>
      {sky}
    </svg>
  );
});

function count(value: number | undefined, noun: string) {
  return value === undefined
    ? "Count unavailable"
    : value + " " + noun + (value === 1 ? "" : "s");
}

export function Network({ data, open }: OverviewProps) {
  const [hover, setHover] = useState<number>();
  const [focus, setFocus] = useState<number>();
  const reduce = useReducedMotion();
  const labels = [
    count(data?.total, "receipt"),
    count(data?.schedule_count, "schedule row"),
    count(data?.items.length, "queue item"),
    count(data?.counts["Needs review"], "flagged receipt"),
    count(data?.audit_count, "field change"),
  ];
  return (
    <section className="network" aria-label="Workspace shortcuts">
      <Orbit />
      <svg
        className="links"
        viewBox="0 0 680 600"
        fill="none"
        aria-hidden="true"
      >
        {nodes.map(({ path, name }, i) => {
          const active = hover === i || focus === i;
          const d = "M340 300" + path;
          return (
            <g key={name}>
              <motion.path
                d={d}
                stroke="#d4f34a"
                animate={{
                  opacity: active ? 1 : 0.48,
                  strokeWidth: active ? 2 : 1.1,
                }}
              />
              {!reduce && (
                <circle r="2.6" fill="#ecff9e" className="pulse">
                  <animateMotion
                    dur={4 + i * 0.45 + "s"}
                    begin={-i * 1.68 + "s"}
                    repeatCount="indefinite"
                    path={d}
                  />
                </circle>
              )}
            </g>
          );
        })}
      </svg>
      <img className="core" src={core} alt="FG" />
      {nodes.map(({ name, icon: Icon, x, y, href }, i) => {
        const active = hover === i || focus === i;
        // Keep a stationary hit area as the visual label floats.
        const content = (
          <span
            className="drift"
            style={{
              animationDelay: -i * 1.8 + "s",
              animationDuration: 8 + i * 0.65 + "s",
              animationPlayState: active ? "paused" : "running",
            }}
          >
            <Icon />
            {name}
            <span className="tooltip" role="tooltip">
              {labels[i]}
            </span>
          </span>
        );
        const props = {
          className: "node",
          "aria-label": name,
          "aria-description": labels[i],
          onMouseEnter: () => setHover(i),
          onMouseLeave: () => setHover(undefined),
          onFocus: () => setFocus(i),
          onBlur: () => setFocus(undefined),
        };
        return (
          <div
            key={name}
            className="anchor"
            style={{
              left: x / 6.8 + "%",
              top: y / 6 + "%",
              zIndex: active ? 3 : 1,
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
