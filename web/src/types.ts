import type { ReactNode } from "react";
export interface Row {
  date: string;
  actual: number;
  forecast: number;
  lower: number;
  upper: number;
  baseline: number;
  [key: string]: unknown;
}
export type Settings = {
  group: string;
  horizon: number;
  level?: number;
  start?: string;
  end?: string;
  amount?: number;
  carry?: number;
};
export type Control = {
  min: number;
  max: number;
  step: number;
  default: number;
};
export type Meta = {
  groups: { id: string; label: string }[];
  horizons: number[];
  default_group: string;
  default_horizon: number;
  source: string;
  source_url: string;
  methodology: string;
  limitations: string;
};
export interface Replay {
  group: string;
  horizon: number;
  level: number;
  control: Control;
  bounds: { start: string; end: string };
  rows: Row[];
  summary: Record<string, number>;
  [key: string]: unknown;
}
export type Kpi = {
  label: string;
  value: string;
  note: string;
  good?: boolean;
};
export type View = {
  data: Replay;
  meta: Meta;
  row: Row;
  query: Settings;
  update: (v: Partial<Settings>) => void;
  select: (r: Row) => void;
};
export type Profile = {
  name: string;
  title: string;
  eyebrow: string;
  subtitle: string;
  page: string;
  logo: ReactNode;
  palette: [string, string, string, string];
  light?: boolean;
  color: [number, number, number];
  axis?: (v: number) => string;
  unit: string;
  levelName: string;
  groupName: string;
  stepName: string;
  baseName: string;
  seriesName: string;
  rowName: string;
  value: (v: number) => string;
  levelText: (v: number) => string;
  dateText: (date: string) => string;
  defaultSettings?: Partial<Settings>;
  meta: () => Promise<Meta>;
  replay: (q: Settings, s: AbortSignal) => Promise<Replay>;
  focus: (d: Replay) => Row;
  kpis: (v: View) => Kpi[];
  extra: (v: View) => [string, string][];
  methods: [string, string][];
  sideNote: string;
  threshold?: (d: Replay) => number | undefined;
  columns: { label: string; render: (r: Row) => string }[];
};
export const num = (v: number, n = 0) =>
  v.toLocaleString("en-US", {
    maximumFractionDigits: n,
    minimumFractionDigits: n,
  });
export const compact = (v: number) =>
  Intl.NumberFormat("en-US", {
    notation: "compact",
    maximumFractionDigits: 1,
  }).format(v);
export const pct = (v: number) => num(v * 100, 1) + "%";
export const human = (d: string, short = false) =>
  new Date(d + "T12:00:00Z").toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: short ? undefined : "numeric",
    timeZone: "UTC",
  });
export const month = (d: string) =>
  new Date(d + "T12:00:00Z").toLocaleDateString("en-US", {
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
export const delta = (a: number, b: number) =>
  a === b
    ? "Matches baseline error"
    : b === 0
      ? "Baseline error was zero"
      : (Math.abs(a - b) / b < 0.0005 ? "<0.1%" : pct(Math.abs(a - b) / b)) +
        (a < b ? " lower" : " higher") +
        " than baseline";
export function params(v: object) {
  const u = new URLSearchParams();
  for (const [k, val] of Object.entries(v))
    if (val != null && val !== "") u.set(k, String(val));
  return u.toString();
}
export async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  const r = await fetch("/api/v1/" + path, {
    signal,
    headers: { Accept: "application/json" },
  });
  if (!r.ok)
    throw new Error(
      r.status === 400 || r.status === 404
        ? "No scored observations here. Change the date range."
        : r.status === 422
          ? "Check the date range and scenario values."
          : "The data service is unavailable. Check the server and try again.",
    );
  return r.json();
}
