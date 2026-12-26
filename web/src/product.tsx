import type { Profile, View, Row, Meta } from "./types";
import { delta, get, human, num, pct, params } from "./types";
import { largest, Marks, PaneHead, Legend, Plot } from "./visual";
import "./product.css";
const state = (r: Row, t: number) =>
  r.actual >= t
    ? r.forecast >= t
      ? "Hit"
      : "Miss"
    : r.forecast >= t
      ? "False alarm"
      : "Below";
const admitted = (x: number) => num(x);
const covered = (r: Row) =>
  r.reporting_coverage == null
    ? "Unavailable"
    : num(+String(r.reporting_coverage), 1) + "%";
export const product: Profile = {
  name: "Wardwatch",
  logo: (
    <svg viewBox="0 0 40 40" xmlns="http://www.w3.org/2000/svg" fill="none">
      <rect x="1" y="1" width="38" height="38" rx="12" fill="#00776e" />
      <path
        d="M6 21h6l4-10 7 19 4-12 2 3h5"
        stroke="white"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="3"
      />
    </svg>
  ),
  eyebrow: "Hospital operations   /   United States",
  title: "Flu admissions monitor",
  page: "Surveillance",
  subtitle:
    "Review state reporting weeks and test when a staffing alert would have fired.",
  light: true,
  palette: ["#58dfc4", "#95b9ff", "#00756b", "#4457ba"],
  color: [0, 0.46, 0.42],
  unit: "Admissions",
  levelName: "Weekly alert threshold",
  groupName: "State",
  stepName: "week",
  baseName: "Last observation",
  seriesName: "Reported and forecast admissions",
  rowName: "week",
  value: admitted,
  levelText: admitted,
  dateText: human,
  threshold: (d) => d.level,
  meta: async () => {
    const m = await get<Meta>("meta");
    return {
      ...m,
      source: "CDC NHSN · Hospital respiratory data",
      methodology:
        "This historical comparison follows 12 states through the resumption of mandatory hospital reporting. The selected horizon counts reporting weeks from the last available observation to the target week. It does not measure notice from the public release date.",
      limitations:
        "These are revised weekly reports. Coverage can change, and the last provisional week is excluded. The primary model was chosen after comparing this period, so its advantage may be optimistic. This is an operations study for aggregate data only.",
    };
  },
  replay: (q, s) => get("replay?" + params(q), s),
  focus: (d) => largest(d.rows, (r) => r.actual),
  kpis: ({ data: { summary: s, rows } }) => {
    const peak = largest(rows, (r) => r.actual);
    return [
      {
        label: "Peak admissions",
        value: num(peak.actual),
        note: "Week ending " + human(peak.date),
      },
      {
        label: "High weeks flagged",
        value: s.hits + " / " + (s.hits + s.misses),
        note: s.misses + " missed · " + s.false_alarms + " false alerts",
      },
      {
        label: "Mean absolute error",
        value: num(s.mae, 1),
        note: delta(s.mae, s.baseline_mae),
        good: s.mae === s.baseline_mae ? undefined : s.mae < s.baseline_mae,
      },
      {
        label: "Interval coverage",
        value: pct(s.coverage),
        note: "80% target · " + s.n + " weeks",
      },
    ];
  },
  extra: ({ row: r, data: d }) => [
    ["Last observed week", human(String(r.issue_date))],
    ["Reporting coverage", covered(r)],
    ["Alert outcome", state(r, d.level)],
    ["Missed weeks", num(d.summary.misses)],
  ],
  methods: [
    [
      "Count weekly admissions",
      "A pooled Poisson regression combines earlier hospital reports from 12 states. Persistence repeats the last observed count. Neither model uses future admissions.",
    ],
    [
      "Account for reporting",
      "Training excludes the voluntary transition and early periods with low coverage. Forecast intervals use earlier log-scale errors with state estimates stabilized using pooled observations.",
    ],
    [
      "Set an alert policy",
      "A forecast at or above the threshold flags a week. A hit requires the observed total to reach it too. A miss is a high week below the forecast trigger.",
    ],
  ],
  sideNote:
    "Reporting weeks can be revised. Alerts describe regional demand and do not guide individual care.",
  columns: [
    { label: "Last observed", render: (r) => human(String(r.issue_date)) },
    { label: "Coverage", render: covered },
  ],
};
export function Inputs(_props: { v: View }) {
  return null;
}
export function Detail({ v }: { v: View }) {
  const { rows, level } = v.data,
    at = rows.indexOf(v.row);
  const group = v.meta.groups.find((g) => g.id === v.data.group)!;
  const start = Math.max(0, Math.min(rows.length - 21, at - 10)),
    section = rows.slice(start, start + 21);
  return (
    <>
      <PaneHead
        v={v}
        heading={group.label + " · Weekly admissions"}
        desc={"Week ending Saturday · " + v.data.horizon + "-week horizon"}
      />
      <Legend
        items={[
          ["Reported", "var(--accent)"],
          ["Forecast", "var(--second)"],
          ["Alert level", "var(--bad)"],
        ]}
      />
      <div className="chartArea">
        <Plot
          aria="Weekly reported cases and model"
          labels={section.map((r) => human(r.date))}
          axisLabels={section.map((r) => human(r.date, true))}
          series={[
            {
              label: "Reported",
              color: "var(--accent)",
              values: section.map((r) => r.actual),
            },
            {
              label: "Forecast",
              color: "var(--second)",
              values: section.map((r) => r.forecast),
            },
          ]}
          threshold={level}
          focus={at - start}
          onPick={(i) => v.select(section[i])}
          bars
          zero
          value={admitted}
          height={212}
        />
      </div>
      <div className="weekstrip">
        <div className="line">
          <b>Alert history</b>
          <span>{rows.length} weeks</span>
        </div>
        <div className="tiles">
          {rows.map((r) => (
            <button
              key={r.date}
              aria-label={human(r.date) + " " + state(r, level)}
              title={human(r.date) + " · " + state(r, level)}
              onClick={() => v.select(r)}
              className={
                "tile " +
                state(r, level).split(" ")[0] +
                (r === v.row ? " selected" : "")
              }
            />
          ))}
        </div>
      </div>
      <Marks
        items={[
          ["Reported", num(v.row.actual)],
          ["Forecast", num(v.row.forecast)],
          ["Reporting", covered(v.row)],
          ["Outcome", state(v.row, level)],
        ]}
      />
    </>
  );
}
export function Scenario({ v }: { v: View }) {
  const s = v.data.summary;
  return (
    <div className="summary">
      <h3>Alert outcomes</h3>
      <div className="confusion">
        {[
          ["Hits", s.hits, "Hit"],
          ["Misses", s.misses, "Miss"],
          ["False alarms", s.false_alarms, "False"],
          ["Below threshold", s.correct_negatives, "Below"],
        ].map(([text, n, c]) => (
          <div key={text}>
            <small>
              <i className={String(c)} />
              {text}
            </small>
            <b>{n}</b>
          </div>
        ))}
      </div>
      <div className="values">
        <small>Misses using last count</small>
        <b>{s.baseline_misses}</b>
        <small>Last observed week</small>
        <b>{human(String(v.row.issue_date))}</b>
      </div>
    </div>
  );
}
