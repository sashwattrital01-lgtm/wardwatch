import { Component, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import {
  ArrowDownWideNarrow,
  ArrowUpWideNarrow,
  ArrowUpRight,
  CalendarDays,
  ChartNoAxesCombined,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  CircleHelp,
  Download,
  FileSpreadsheet,
  FileText,
  Moon,
  RotateCcw,
  SlidersHorizontal,
  Sun,
  Table2,
  X,
} from "lucide-react";
import { product as p, Detail, Scenario, Inputs } from "./product";
import { Meter, TimeSeries } from "./visual";
import { human, num, pct } from "./types";
import type { Meta, Replay, Settings, View } from "./types";
import { downloadCsv } from "./exports";
import "@fontsource-variable/dm-sans/wght.css";
import "./style.css";

export class Boundary extends Component<
  { children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? (
      <section role="alert" className="error">
        <CircleAlert />
        <h2>The view could not be drawn</h2>
        <p>Reload to restore the saved data and default settings.</p>
        <button onClick={() => location.reload()}>Reload</button>
      </section>
    ) : (
      this.props.children
    );
  }
}
const views = [
  { icon: ChartNoAxesCombined, name: p.page },
  { icon: Table2, name: "Records" },
  { icon: CircleHelp, name: "Method" },
];
function Pending() {
  return (
    <div role="status" aria-label="Loading observations" className="skeleton">
      <i />
      <i />
      <i />
      <i />
      <b />
      <b />
    </div>
  );
}
function Range({ v, reset }: { v: View; reset: () => void }) {
  const { bounds } = v.data;
  const [open, show] = useState(false);
  const [a, setA] = useState(v.query.start || bounds.start),
    [b, setB] = useState(v.query.end || bounds.end);
  const begin = Date.parse(bounds.start),
    max = (Date.parse(bounds.end) - begin) / 86400000;
  const fv = (date: string) =>
    Math.round((Date.parse(date) - begin) / 86400000);
  const iso = (i: number) =>
    new Date(begin + i * 86400000).toISOString().slice(0, 10);
  const error = !a || !b || a > b || a < bounds.start || b > bounds.end;
  const holder = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const click = (e: PointerEvent) => {
      if (!holder.current?.contains(e.target as Node)) show(false);
    };
    document.addEventListener("pointerdown", click);
    return () => document.removeEventListener("pointerdown", click);
  }, []);
  const start = v.query.start || bounds.start,
    end = v.query.end || bounds.end;
  return (
    <div
      ref={holder}
      className="range"
      onKeyDown={(e) => {
        if (e.key === "Escape") show(false);
      }}
    >
      <button
        className="dateButton"
        aria-label="Date range"
        aria-expanded={open}
        onClick={() => {
          setA(start);
          setB(end);
          show(!open);
        }}
      >
        <CalendarDays />
        {human(start)} – {human(end)}
        <ChevronDown />
      </button>
      {open && (
        <form
          className="popover"
          onSubmit={(e) => {
            e.preventDefault();
            if (!error) {
              v.update({ start: a, end: b });
              show(false);
            }
          }}
        >
          <div className="line">
            <b>Analysis period</b>
            <button
              type="button"
              className="icon"
              aria-label="Close"
              onClick={() => show(false)}
            >
              <X />
            </button>
          </div>
          <div className="dates">
            <label>
              From
              <input
                aria-label="From"
                required
                type="date"
                min={bounds.start}
                max={bounds.end}
                value={a}
                onChange={(e) => setA(e.target.value)}
              />
            </label>
            <label>
              Through
              <input
                aria-label="Through"
                type="date"
                required
                min={bounds.start}
                max={bounds.end}
                value={b}
                onChange={(e) => setB(e.target.value)}
              />
            </label>
          </div>
          <div
            className="dual"
            style={
              {
                "--lo": ((fv(a) || 0) / Math.max(1, max)) * 100 + "%",
                "--hi": ((fv(b) || 0) / Math.max(1, max)) * 100 + "%",
              } as React.CSSProperties
            }
          >
            <input
              aria-label="Range start"
              type="range"
              min={0}
              max={max}
              value={fv(a) || 0}
              onChange={(e) =>
                setA(
                  iso(
                    Math.min(
                      Number.isFinite(fv(b)) ? fv(b) : max,
                      +e.target.value,
                    ),
                  ),
                )
              }
            />
            <input
              aria-label="Range end"
              type="range"
              min={0}
              max={max}
              value={fv(b) || 0}
              onChange={(e) => setB(iso(Math.max(fv(a) || 0, +e.target.value)))}
            />
          </div>
          {error && (
            <p role="alert">Use dates in order within the available period.</p>
          )}
          <div className="line">
            <button
              type="button"
              onClick={() => {
                reset();
                show(false);
              }}
            >
              All dates
            </button>
            <button type="submit" disabled={error} className="primary">
              Apply dates
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
function Rows({ v, go }: { v: View; go: () => void }) {
  const [page, change] = useState(0),
    [sort, setSort] = useState("date"),
    [desc, direction] = useState(true);
  const list = [...v.data.rows].sort(
    (a, b) =>
      (desc ? -1 : 1) *
      (sort === "date"
        ? a.date.localeCompare(b.date)
        : Number(a[sort]) - Number(b[sort])),
  );
  const cols = [
    ["date", "Date"],
    ["actual", "Observed"],
    ["forecast", "Forecast"],
    ["lower", "Lower"],
    ["upper", "Upper"],
    ["baseline", "Baseline"],
  ];
  const pages = Math.ceil(list.length / 12),
    k = Math.min(page, pages - 1);
  return (
    <div className="card">
      <div className="paneHead">
        <div>
          <h2>Scored observations</h2>
          <p>
            {num(list.length)} records · Select a date to inspect its inputs.
          </p>
        </div>
      </div>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              {cols.map(([field, label]) => (
                <th
                  key={field}
                  aria-sort={
                    field === sort
                      ? desc
                        ? "descending"
                        : "ascending"
                      : "none"
                  }
                >
                  <button
                    onClick={() => {
                      setSort(field);
                      direction(sort !== field || !desc);
                      change(0);
                    }}
                  >
                    {label}
                    {sort === field &&
                      (desc ? <ArrowDownWideNarrow /> : <ArrowUpWideNarrow />)}
                  </button>
                </th>
              ))}
              {p.columns.map((c) => (
                <th key={c.label}>{c.label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {list.slice(k * 12, k * 12 + 12).map((r) => (
              <tr key={r.date} className={r === v.row ? "chosen" : ""}>
                <td>
                  <button
                    onClick={() => {
                      v.select(r);
                      go();
                    }}
                  >
                    {p.dateText(r.date)}
                    <ArrowUpRight />
                  </button>
                </td>
                {cols.slice(1).map(([key]) => (
                  <td key={key}>{p.value(Number(r[key]))}</td>
                ))}
                {p.columns.map((c) => (
                  <td key={c.label}>{c.render(r)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="pager">
        <button
          className="icon"
          aria-label="Previous page"
          disabled={!k}
          onClick={() => change(k - 1)}
        >
          <ChevronLeft />
        </button>
        {k + 1} / {pages}
        <button
          className="icon"
          aria-label="Next page"
          disabled={k === pages - 1}
          onClick={() => change(k + 1)}
        >
          <ChevronRight />
        </button>
      </div>
    </div>
  );
}
function Method({ v }: { v: View }) {
  const {
    meta: m,
    data: { summary: s },
  } = v;
  return (
    <div className="grid">
      <article className="card article">
        <h2>How this model works</h2>
        <p>{m.methodology}</p>
        {p.methods.map(([key, t], i) => (
          <div className="method" key={key}>
            <b>{i + 1}</b>
            <div>
              <h3>{key}</h3>
              <p>{t}</p>
            </div>
          </div>
        ))}
        <h3>Limits of the evidence</h3>
        <p>{m.limitations}</p>
        <a href={m.source_url} target="_blank" rel="noreferrer">
          {m.source} <ArrowUpRight />
        </a>
      </article>
      <section className="card article">
        <h2>Forecast check</h2>
        <p>
          Mean absolute error over {s.n} scored observations. Smaller values are
          better.
        </p>
        <Meter
          value={s.mae}
          max={Math.max(s.mae, s.baseline_mae)}
          label="Model"
          accent
        />
        <Meter
          value={s.baseline_mae}
          max={Math.max(s.mae, s.baseline_mae)}
          label={p.baseName}
        />
        <h3>Interval coverage</h3>
        <p>
          The central 80% band contained {pct(s.coverage)} of observations in
          the selected period. The band describes past forecast uncertainty and
          can miss large moves.
        </p>
        <a href="/api/v1/evidence" target="_blank" rel="noreferrer">
          Source and model metadata <ArrowUpRight />
        </a>
      </section>
    </div>
  );
}

export function App() {
  const [dark, theme] = useState(() =>
    localStorage.getItem(p.name + "-theme")
      ? localStorage.getItem(p.name + "-theme") === "dark"
      : !p.light,
  );
  const [tab, to] = useState(0),
    [menu, expand] = useState(false),
    [busy, working] = useState(false);
  const [meta, setMeta] = useState<Meta>(),
    [q, settings] = useState<Settings>(),
    [data, setData] = useState<Replay>();
  const [error, fail] = useState(""),
    [pending, loading] = useState(true),
    [tries, retry] = useState(0),
    [chosen, choose] = useState("");
  const [notice, notify] = useState(""),
    [printError, setPrintError] = useState("");
  const download = useRef<HTMLDivElement>(null);
  const palette = dark ? p.palette.slice(0, 2) : p.palette.slice(2);
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    localStorage.setItem(p.name + "-theme", dark ? "dark" : "light");
  }, [dark]);
  useEffect(() => {
    let live = true;
    if (!meta) {
      fail("");
      p.meta()
        .then((m) => {
          if (!live) return;
          setMeta(m);
          settings({
            group: m.default_group,
            horizon: m.default_horizon,
            ...p.defaultSettings,
          });
        })
        .catch((e) => live && fail(e.message));
    }
    return () => {
      live = false;
    };
  }, [tries, meta]);
  useEffect(() => {
    if (!q) return;
    const ctl = new AbortController();
    loading(true);
    fail("");
    const id = setTimeout(() => {
      p.replay(q, ctl.signal)
        .then((d) => {
          if (ctl.signal.aborted) return;
          if (!d.rows.length)
            throw new Error("No scored observations for this selection.");
          setData(d);
          loading(false);
        })
        .catch((e) => {
          if (!ctl.signal.aborted) {
            fail(e.message || "Could not read the snapshot.");
            loading(false);
          }
        });
    }, 140);
    return () => {
      clearTimeout(id);
      ctl.abort();
    };
  }, [q, tries]);
  useEffect(() => {
    const click = (e: PointerEvent) => {
      if (!download.current?.contains(e.target as Node)) expand(false);
    };
    document.addEventListener("pointerdown", click);
    return () => document.removeEventListener("pointerdown", click);
  }, []);
  useEffect(() => {
    if (!notice) return;
    const t = setTimeout(() => notify(""), 3000);
    return () => clearTimeout(t);
  }, [notice]);
  const update = (change: Partial<Settings>) => {
    fail("");
    loading(true);
    settings((prev) => ({ ...prev!, ...change }));
    if ("group" in change || "horizon" in change || "start" in change)
      choose("");
  };
  const reset = () => {
    if (meta)
      update({
        group: meta.default_group,
        horizon: meta.default_horizon,
        level: undefined,
        start: undefined,
        end: undefined,
        ...p.defaultSettings,
      });
    else retry((t) => t + 1);
  };
  const select = (r: { date: string }) => choose(r.date);
  const v: View | undefined =
    meta && q && data
      ? {
          meta,
          query: q,
          data,
          row: data.rows.find((r) => r.date === chosen) || p.focus(data),
          update,
          select,
        }
      : undefined;
  const go = (i: number) => {
    to(i);
    window.scrollTo({ top: 0 });
  };
  async function save(pdf: boolean) {
    if (!v || pending || error) return;
    expand(false);
    working(true);
    setPrintError("");
    try {
      if (pdf) await (await import("./report")).downloadReport(v);
      else downloadCsv(v);
      notify(pdf ? "PDF brief downloaded" : "CSV data downloaded");
    } catch {
      setPrintError("The download failed. Please try again.");
    } finally {
      working(false);
    }
  }
  return (
    <div
      className="app"
      style={
        {
          "--accent": palette[0],
          "--second": palette[1],
        } as React.CSSProperties
      }
    >
      <header>
        <div className="wrap nav">
          <div className="brand">
            {p.logo}
            {p.name}
          </div>
          <nav aria-label="Main">
            {views.map(({ name, icon: Icon }, i) => (
              <button
                key={name}
                aria-current={tab === i ? "page" : undefined}
                onClick={() => go(i)}
              >
                <Icon />
                {name}
              </button>
            ))}
          </nav>
          <div className="tools">
            <button
              className="icon"
              aria-label={dark ? "Use light theme" : "Use dark theme"}
              onClick={() => theme(!dark)}
            >
              {dark ? <Sun /> : <Moon />}
            </button>
            <div
              className="export"
              ref={download}
              onKeyDown={(e) => {
                if (e.key === "Escape") expand(false);
              }}
            >
              <button
                className="primary"
                aria-expanded={menu}
                disabled={!v || busy || pending || !!error}
                onClick={() => expand(!menu)}
              >
                <Download />
                {busy ? "Saving…" : "Export"}
                <ChevronDown />
              </button>
              {menu && (
                <div className="popover">
                  <button onClick={() => save(false)}>
                    <FileSpreadsheet />
                    Filtered CSV
                  </button>
                  <button onClick={() => save(true)}>
                    <FileText />
                    PDF brief
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      </header>
      <main className="wrap">
        <div className="intro">
          <div>
            <span className="eyebrow">{p.eyebrow}</span>
            <h1>
              {tab === 0
                ? p.title
                : tab === 1
                  ? "Observation records"
                  : "Model & evidence"}
            </h1>
            <p>{p.subtitle}</p>
          </div>
          {v && (
            <div className="filters">
              {v.meta.groups.length > 1 && (
                <label>
                  <select
                    aria-label={p.groupName}
                    value={v.query.group}
                    onChange={(e) =>
                      update({
                        group: e.target.value,
                        level: undefined,
                        start: undefined,
                        end: undefined,
                      })
                    }
                  >
                    {v.meta.groups.map((g) => (
                      <option key={g.id} value={g.id}>
                        {g.label}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {v.meta.horizons.length > 1 && (
                <select
                  aria-label="Horizon"
                  value={v.query.horizon}
                  onChange={(e) =>
                    update({
                      horizon: +e.target.value,
                      start: undefined,
                      end: undefined,
                    })
                  }
                >
                  {v.meta.horizons.map((h) => (
                    <option value={h} key={h}>
                      {h} {p.stepName}
                      {h > 1 ? "s" : ""}
                    </option>
                  ))}
                </select>
              )}
              <Range
                v={v}
                reset={() =>
                  update({ start: v.data.bounds.start, end: v.data.bounds.end })
                }
              />
            </div>
          )}
        </div>
        {printError && <p role="alert">{printError}</p>}
        {error ? (
          <section className="card error" role="alert">
            <CircleAlert />
            <h2>Unable to load this view</h2>
            <p>{error}</p>
            <div>
              <button className="primary" onClick={() => retry((t) => t + 1)}>
                Retry
              </button>
              <button onClick={reset}>Reset filters</button>
            </div>
          </section>
        ) : !v ? (
          <Pending />
        ) : (
          <div aria-busy={pending}>
            {pending && (
              <div
                className="progress"
                role="status"
                aria-label="Updating results"
              />
            )}
            {tab === 1 ? (
              <Rows v={v} go={() => go(0)} />
            ) : tab === 2 ? (
              <Method v={v} />
            ) : (
              <>
                <div className="kpis">
                  {p.kpis(v).map((k) => (
                    <div className="stat" key={k.label}>
                      <span>{k.label}</span>
                      <strong>{k.value}</strong>
                      <small
                        className={
                          k.good === undefined
                            ? ""
                            : k.good
                              ? "good"
                              : "caution"
                        }
                      >
                        {k.note}
                      </small>
                    </div>
                  ))}
                </div>
                <div className="grid">
                  <section className="card detail">
                    <Detail v={v} />
                  </section>
                  <aside className="card scenario">
                    <div className="line">
                      <h2>
                        <SlidersHorizontal />
                        Scenario
                      </h2>
                      <button className="quiet" onClick={reset}>
                        <RotateCcw />
                        Reset
                      </button>
                    </div>
                    <Inputs v={v} />
                    <div className="control">
                      <label htmlFor="level">{p.levelName}</label>
                      <strong>
                        {p.levelText(v.query.level ?? v.data.level)}
                      </strong>
                      <input
                        type="range"
                        id="level"
                        min={v.data.control.min}
                        max={v.data.control.max}
                        step={v.data.control.step}
                        value={v.query.level ?? v.data.level}
                        aria-valuetext={p.levelText(
                          v.query.level ?? v.data.level,
                        )}
                        onChange={(e) => update({ level: +e.target.value })}
                        style={
                          {
                            "--fill":
                              (100 *
                                ((v.query.level ?? v.data.level) -
                                  v.data.control.min)) /
                                (v.data.control.max - v.data.control.min) +
                              "%",
                          } as React.CSSProperties
                        }
                      />
                      <div className="line">
                        <span>{p.levelText(v.data.control.min)}</span>
                        <span>{p.levelText(v.data.control.max)}</span>
                      </div>
                    </div>
                    <Scenario v={v} />
                    <p className="hint">{p.sideNote}</p>
                  </aside>
                  <TimeSeries v={v} />
                </div>
              </>
            )}
            <footer>
              <a href={v.meta.source_url} target="_blank" rel="noreferrer">
                {v.meta.source}
                <ArrowUpRight />
              </a>
              <span>
                Historical analysis · {v.data.rows.length} scored {p.rowName}
                {v.data.rows.length === 1 ? "" : "s"}
              </span>
              <button onClick={() => go(2)}>
                How this model works
                <ChevronRight />
              </button>
            </footer>
          </div>
        )}
      </main>
      {notice && (
        <div className="toast" role="status">
          <Check />
          {notice}
        </div>
      )}
    </div>
  );
}
