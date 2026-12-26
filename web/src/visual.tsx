import { useEffect, useId, useRef, useState } from "react";
import type { ReactNode } from "react";
import { ChevronLeft, ChevronRight, Crosshair } from "lucide-react";
import type { View, Row } from "./types";
import { compact } from "./types";
import { product as p } from "./product";

export function Legend({ items }: { items: [string, string][] }) {
  return (
    <div className="legend">
      {items.map(([s, c]) => (
        <span key={s}>
          <i style={{ background: c }} />
          {s}
        </span>
      ))}
    </div>
  );
}
export function Stepper({ v }: { v: View }) {
  const rows = v.data.rows,
    i = rows.indexOf(v.row);
  return (
    <div className="step">
      <button
        aria-label="Previous observation"
        disabled={!i}
        onClick={() => v.select(rows[i - 1])}
      >
        <ChevronLeft />
      </button>
      <select
        aria-label="Selected observation"
        value={v.row.date}
        onChange={(e) => v.select(rows.find((r) => r.date === e.target.value)!)}
      >
        {rows.map((r) => (
          <option value={r.date} key={r.date}>
            {p.dateText(r.date)}
          </option>
        ))}
      </select>
      <button
        disabled={i === rows.length - 1}
        aria-label="Next observation"
        onClick={() => v.select(rows[i + 1])}
      >
        <ChevronRight />
      </button>
    </div>
  );
}
export function PaneHead({
  v,
  heading,
  desc,
}: {
  v: View;
  heading: string;
  desc: string;
}) {
  return (
    <div className="paneHead">
      <div>
        <h2>{heading}</h2>
        <p>{desc}</p>
      </div>
      <Stepper v={v} />
    </div>
  );
}
export function Marks({ items }: { items: [string, string, string?][] }) {
  return (
    <div className="marks">
      {items.map(([k, v, c]) => (
        <div key={k}>
          <span>{k}</span>
          <strong style={{ color: c }}>{v}</strong>
        </div>
      ))}
    </div>
  );
}
export function Meter({
  value,
  label,
  max,
  accent = false,
  text,
}: {
  value: number;
  label: string;
  max: number;
  accent?: boolean;
  text?: string;
}) {
  return (
    <div className="meter">
      <div>
        <span>{label}</span>
        <strong>{text || p.value(value)}</strong>
      </div>
      <span>
        <i
          className={accent ? "accent" : ""}
          style={{
            width: Math.min(100, Math.max(0, (100 * value) / (max || 1))) + "%",
          }}
        />
      </span>
    </div>
  );
}

type Line = {
  label: string;
  color: string;
  values: (number | null)[];
  dotted?: boolean;
  fill?: boolean;
  weight?: number;
};
type PlotProps = {
  labels: string[];
  series: Line[];
  value: (x: number) => string;
  tick?: (x: number) => string;
  focus?: number;
  onPick?: (i: number) => void;
  shade?: [number, number];
  band?: [number[], number[]];
  threshold?: number;
  height?: number;
  axisLabels?: string[];
  aria: string;
  zero?: boolean;
  bars?: boolean;
};
export function Plot({
  labels,
  series,
  value,
  tick = compact,
  focus,
  onPick,
  shade,
  band,
  threshold,
  height = 238,
  axisLabels,
  aria,
  zero,
  bars,
}: PlotProps) {
  const id = "g" + useId().replace(/[^a-z0-9]/gi, "");
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState(680);
  const [over, hover] = useState<number | null>(null);
  useEffect(() => {
    const el = box.current!;
    const ob = new ResizeObserver(([e]) =>
      setSize(Math.max(200, Math.round(e.contentRect.width))),
    );
    ob.observe(el);
    return () => ob.disconnect();
  }, []);
  const width = size,
    h = height,
    ys = [
      ...series.flatMap((s) => s.values).filter((n): n is number => n != null),
      ...(band?.flat() || []),
      ...(threshold === undefined ? [] : [threshold]),
      ...(zero ? [0] : []),
    ];
  if (ys.length === 0) return <p>No measurements in this selection.</p>;
  const lo = Math.min(...ys),
    hi = Math.max(...ys),
    span = hi - lo || Math.abs(hi) * 0.05 || 1;
  const power = 10 ** Math.floor(Math.log10(span / 4)),
    by =
      ([1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find((n) => n * power >= span / 4) ||
        10) * power;
  const floor = Math.floor(lo / by) * by,
    top = Math.ceil(hi / by) * by + (hi === lo ? by : 0);
  const ticks = Array.from(
    { length: Math.round((top - floor) / by) + 1 },
    (_, i) => floor + by * i,
  );
  const left = Math.min(
      85,
      Math.max(35, Math.max(...ticks.map((t) => tick(t).length)) * 7 + 12),
    ),
    right = 18,
    bt = h - 28,
    w = width - left - right,
    n = labels.length;
  const x = (i: number) =>
    left +
    (n === 1 ? w / 2 : ((i + (bars ? 0.5 : 0)) * w) / (n - (bars ? 0 : 1)));
  const y = (a: number) => bt - ((a - floor) / (top - floor)) * (bt - 16);
  const path = (vs: (number | null)[]) =>
    vs
      .map((a, i) =>
        a == null
          ? ""
          : (i && vs[i - 1] != null ? "L" : "M") + x(i) + "," + y(a),
      )
      .join(" ");
  const area = (vs: number[]) =>
    path(vs) + " L" + x(n - 1) + "," + bt + " L" + x(0) + "," + bt + " Z";
  const count = Math.min(
    n,
    Math.max(2, Math.floor(w / (axisLabels ? 106 : 108))),
  );
  const marks = Array.from({ length: count }, (_, i) =>
    Math.round((i * (n - 1)) / Math.max(1, count - 1)),
  );
  const cursor = over !== null && over < n ? over : focus;
  const index = (px: number) =>
    Math.max(
      0,
      Math.min(
        n - 1,
        Math.round(
          ((px - box.current!.getBoundingClientRect().left - left) / w) *
            (n - (bars ? 0 : 1)) -
            (bars ? 0.5 : 0),
        ),
      ),
    );
  const active = over !== null && over < n ? over : null;
  return (
    <div
      ref={box}
      className={"plot " + (onPick ? "pick" : "")}
      tabIndex={0}
      role="group"
      aria-label={aria + ". Use arrow keys to inspect points."}
      onMouseMove={(e) => hover(index(e.clientX))}
      onMouseLeave={() => hover(null)}
      onBlur={() => hover(null)}
      onClick={(e) => {
        const k = index(e.clientX);
        hover(k);
        onPick?.(k);
      }}
      onKeyDown={(e) => {
        if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
          e.preventDefault();
          hover(
            Math.min(
              n - 1,
              Math.max(0, (cursor ?? 0) + (e.key === "ArrowLeft" ? -1 : 1)),
            ),
          );
        } else if (e.key === "Enter" && cursor !== undefined) onPick?.(cursor);
        else if (e.key === "Escape") hover(null);
      }}
    >
      <svg
        width="100%"
        height={h}
        viewBox={"0 0 " + width + " " + h}
        aria-hidden
      >
        <defs>
          {series.map((s, i) => (
            <linearGradient key={i} id={id + i} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={s.color} stopOpacity=".29" />
              <stop offset="100%" stopColor={s.color} stopOpacity=".015" />
            </linearGradient>
          ))}
        </defs>
        {ticks.map((t, i) => (
          <g key={i}>
            <line
              x1={left}
              x2={width - right}
              y1={y(t)}
              y2={y(t)}
              stroke={t === 0 ? "var(--faint)" : "var(--grid)"}
              strokeDasharray={t === 0 ? "" : "3 4"}
            />
            <text x={left - 10} y={y(t) + 3.5} textAnchor="end">
              {tick(t)}
            </text>
          </g>
        ))}
        {marks.map((i, k) => (
          <text
            key={i}
            x={x(i)}
            y={h - 5}
            textAnchor={
              n === 1
                ? "middle"
                : k === 0
                  ? "start"
                  : k === count - 1
                    ? "end"
                    : "middle"
            }
          >
            {(axisLabels || labels)[i]}
          </text>
        ))}
        {band && (
          <path
            d={
              path(band[1]) +
              band[0]
                .map((a, i) => "L" + x(i) + "," + y(a))
                .reverse()
                .join(" ") +
              "Z"
            }
            fill="var(--second)"
            opacity=".15"
          />
        )}
        {shade && (
          <g>
            <rect
              x={x(shade[0])}
              width={x(shade[1]) - x(shade[0])}
              y={10}
              height={bt - 10}
              fill="var(--accent)"
              opacity=".09"
            />
            {shade.map((i) => (
              <line
                key={i}
                x1={x(i)}
                x2={x(i)}
                y1="10"
                y2={bt}
                stroke="var(--accent)"
                opacity=".7"
                strokeDasharray="4 4"
              />
            ))}
          </g>
        )}
        {series.map((s, i) => (
          <g key={s.label}>
            {s.fill && s.values.every((v) => v !== null) && (
              <path
                d={area(s.values as number[])}
                fill={"url(#" + id + i + ")"}
              />
            )}
            {bars && i === 0 ? (
              s.values.map((v, k) =>
                v == null ? null : (
                  <rect
                    key={k}
                    fill={v < 0 ? "var(--bad)" : s.color}
                    x={x(k) - (w / n) * 0.32}
                    width={Math.max(1, (w / n) * 0.64)}
                    y={Math.min(y(v), y(0))}
                    height={Math.abs(y(v) - y(0))}
                    rx="1.5"
                  />
                ),
              )
            ) : (
              <path
                d={path(s.values)}
                stroke={s.color}
                strokeWidth={s.weight || 2.2}
                strokeDasharray={s.dotted ? "5 4" : ""}
                fill="none"
                strokeLinejoin="round"
                strokeLinecap="round"
              />
            )}
            {(n < 16 || shade) &&
              s.values.map((a, k) =>
                a == null || (n >= 16 && !shade?.includes(k)) ? null : (
                  <circle
                    key={k}
                    cx={x(k)}
                    cy={y(a)}
                    r={shade?.includes(k) ? 4 : 2.6}
                    fill={s.color}
                    stroke="var(--card)"
                    strokeWidth="1.4"
                  />
                ),
              )}
          </g>
        ))}
        {threshold !== undefined && (
          <line
            x1={left}
            x2={width - right}
            y1={y(threshold)}
            y2={y(threshold)}
            stroke="var(--bad)"
            strokeDasharray="6 4"
            strokeWidth="1.5"
          />
        )}
        {cursor !== undefined && cursor < n && (
          <g>
            <line
              x1={x(cursor)}
              x2={x(cursor)}
              y1="10"
              y2={bt}
              stroke="var(--muted)"
              strokeDasharray="3 4"
            />
            {series.map((s) =>
              s.values[cursor] != null ? (
                <circle
                  key={s.label}
                  cx={x(cursor)}
                  cy={y(s.values[cursor]!)}
                  r="4.5"
                  fill={s.color}
                  stroke="var(--card)"
                  strokeWidth="2"
                />
              ) : null,
            )}
          </g>
        )}
      </svg>
      {active !== null && (
        <div
          className="tooltip"
          role="status"
          style={{
            left: Math.max(
              0,
              Math.min(
                width - 206,
                x(active) + (x(active) > width * 0.54 ? -217 : 14),
              ),
            ),
          }}
        >
          <strong>{labels[active]}</strong>
          {series.map((s) => (
            <span key={s.label}>
              <i style={{ background: s.color }} />
              {s.label}
              <b>
                {s.values[active] == null
                  ? "Missing"
                  : value(s.values[active]!)}
              </b>
            </span>
          ))}
          {band && (
            <span>
              Interval
              <b>
                {value(band[0][active])} – {value(band[1][active])}
              </b>
            </span>
          )}
        </div>
      )}
    </div>
  );
}
export function TimeSeries({ v, children }: { v: View; children?: ReactNode }) {
  const { data: d, row } = v,
    rows = d.rows;
  const [base, toggle] = useState(false);
  const threshold = p.threshold?.(d);
  return (
    <section className="card full history">
      <div className="paneHead">
        <div>
          <h2>{p.seriesName}</h2>
          <p>
            Choose a point to inspect it above. Each point is a scored{" "}
            {p.rowName}.
          </p>
        </div>
        <div className="seriesTools">
          <button
            aria-pressed={base}
            onClick={() => toggle(!base)}
            className="smallButton"
          >
            {base ? "Hide" : "Show"} baseline
          </button>
          <button
            className="smallButton"
            onClick={() => {
              v.select(p.focus(d));
              window.scrollTo({ top: 0 });
            }}
          >
            <Crosshair />
            Focus case
          </button>
        </div>
      </div>
      <Legend
        items={[
          [p.unit, "var(--accent)"],
          ["Forecast", "var(--second)"],
          ["80% band", "var(--band)"],
          ...(base ? [[p.baseName, "var(--muted)"] as [string, string]] : []),
          ...(threshold === undefined
            ? []
            : [[p.levelName, "var(--bad)"] as [string, string]]),
        ]}
      />
      <Plot
        labels={rows.map((r) => p.dateText(r.date))}
        axisLabels={rows.map((r) => p.dateText(r.date).replace(/, 20/g, ", ’"))}
        aria={p.seriesName}
        series={[
          ...(base
            ? [
                {
                  label: "Baseline",
                  color: "var(--muted)",
                  values: rows.map((r) => r.baseline),
                  dotted: true,
                  weight: 1.3,
                },
              ]
            : []),
          {
            label: "Observed",
            color: "var(--accent)",
            values: rows.map((r) => r.actual),
            weight: rows.length > 120 ? 1.4 : 2.2,
          },
          {
            label: "Forecast",
            color: "var(--second)",
            values: rows.map((r) => r.forecast),
            weight: 1.8,
          },
        ]}
        value={p.value}
        tick={p.axis}
        band={[rows.map((r) => r.lower), rows.map((r) => r.upper)]}
        threshold={threshold}
        height={214}
        focus={rows.indexOf(row)}
        onPick={(i) => {
          v.select(rows[i]);
          window.scrollTo({ top: 0 });
        }}
      />
      {children}
    </section>
  );
}
export function largest<T extends Row>(rows: T[], fn: (r: T) => number) {
  return rows.reduce((a, b) => (fn(a) >= fn(b) ? a : b));
}
