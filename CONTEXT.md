# Wardwatch · shared contract

Read this and ARCHITECTURE.md first, check Git status. Stay inside this independent project. The backend specialist owns `feat/foundation` and all Python files, dependencies, normalized datasets and analysis. Record completed modules, schema, results, commands and limitations below. The lead alone implements the UI and owns final QA and publication. No PRs or pushes by contributors.

## Question and model

Estimate one- and two-week-ahead aggregate confirmed influenza admissions for a regional hospital operations analyst. Data from CDC NHSN https://data.cdc.gov/resource/ua7e-t2fy.json (CSV https://data.cdc.gov/api/views/ua7e-t2fy/rows.csv?accessType=DOWNLOAD). Use weekly jurisdiction counts, e.g. CA, NY, TX, FL, IL and others where reported. Distinguish facility coverage/regime shifts and blanks. Historical operations study only. Never patient advice. Compare a count regression or similarly well-motivated lagged model with persistence. Evaluate on unseen seasons/dates. Enforce reporting lags with a clearly labeled observation cutoff. Intervals via earlier residuals or model quantiles.
Each group is a jurisdiction (label full name). Horizon values [1,2] in reporting weeks. Level is the admissions alert threshold (integer, choose per-state default based on training). Actual and predicted values are counts for the target week. Include issue_date or last observed week in each row, plus optional reporting coverage. In summary add hits, misses and false_alarms for forecast and actual >= level. Include data for at least a complete held-out season, preferably two.

## Service contract

Python 3.11 with uv, pyproject.toml (package=false), uv.lock, FastAPI, pytest, Ruff. Module `engine.api:app` lives in engine/api.py. The app runs offline against checked-in public/derived artifacts. No UI or static hosting code. The lead integrates serving and Docker.
- GET /health returns status.
- GET /api/v1/meta returns JSON {groups:[{id:string,label:string}], horizons:[number], default_group:string, default_horizon:number, source:string, source_url:string, methodology:string, limitations:string}.
- GET /api/v1/replay accepts query group (ID), horizon (integer), start and end (inclusive ISO YYYY-MM-DD), level (number), all optional. Defaults use all held-out dates. Reject invalid and empty combinations with 4xx. Return {group,horizon,level,bounds:{start,end},control:{min,max,step,default},rows,summary}. Bounds describe full available dates for group/horizon, independent of filters. Control is level slider limits. Every row has date:ISO, actual, forecast, lower, upper, baseline (finite numbers) plus the domain fields above. Rows chronological, unique. Summary {n,mae,baseline_mae,coverage,...} for selected rows, coverage as fraction within inclusive lower and upper. No strings for numbers. Use consistent units. GET /api/v1/evidence returns JSON with source provenance and evaluation results.
- Validate against real responses and record any contract deviations. Never generate fake production observations.

## Handoffs

### 2026-12-26 — Foundation backend handoff (`feat/foundation`)
- **Modules implemented:**
  - `engine/config.py`: paths, CDC NHSN `ua7e-t2fy` URLs, 12-state model panel (`CA, NY, TX, FL, IL, PA, OH, GA, NC, MI, WA, MA`), full jurisdiction labels, horizons `[1, 2]`, regime milestone dates, `HELD_OUT_START = "2024-11-09"`.
  - `engine/ingest.py`: paginated Socrata ingestion with timeout/retry/count verification/atomic raw caching (`data/raw/`, gitignored), SHA-256 digests, regime classification, and per-state right-edge provisional detection (flagged `2026-12-12`).
  - `engine/eda.py`: offline EDA checking spacing/gaps, missingness, blank vs zero counts, distributions/IQR outliers, regime shifts, autocorrelations, and seasonal peaks -> `data/artifacts/eda_summary.json`.
  - `engine/model.py`: strictly causal expanding-window walk-forward evaluation (`issue_date = target_week - horizon * 7 days`) comparing `persistence`, `pooled_log_growth_ridge`, `local_log_growth_ridge`, `damped_trend_log_ridge`, and `pooled_poisson_glm` on 109 finalized weeks (`2024-11-09`..`2026-12-05`, 1,308 state-weeks/horizon). Primary model: `pooled_poisson_glm` (H1 MAE `85.70` vs `112.27`, skill `+0.2366`, 80% interval cov `0.7890`; H2 MAE `155.49` vs `199.38`, skill `+0.2201`, cov `0.8066`). Builds `data/artifacts/replay_bundle.json` and `data/artifacts/evidence.json` with per-jurisdiction shrunk conformal log-scale intervals and training-only level controls.
  - `engine/service.py` & `engine/api.py`: offline FastAPI service (`engine.api:app`) implementing `GET /health`, `GET /api/v1/meta`, `GET /api/v1/replay`, and `GET /api/v1/evidence`.
  - `tests/test_wardwatch.py`: 30 tests covering artifact integrity/SHA-256, data invariants, strict zero-leakage cutoff verification, summary math (`hits`, `misses`, `false_alarms`, `correct_negatives`, inclusive coverage), normalization/regime rules, real API contracts, and 4xx validation.
- **API schema notes (matches contract; extra domain fields included):**
  - Replay rows include `date`, `issue_date`, `horizon`, `actual`, `forecast`, `lower`, `upper`, `baseline`, `reporting_coverage`, `facilities_reporting`, `reporting_regime`, `season`, `obs_lag_weeks`, `in_interval`. All core numeric fields are finite numbers (no strings for numbers, no `NaN`/`Infinity`).
  - Replay summary includes `n`, `mae`, `rmse`, `baseline_mae`, `baseline_rmse`, `mae_skill`, `coverage`, `mean_interval_width`, `hits`, `misses`, `false_alarms`, `correct_negatives`, `baseline_hits`, `baseline_misses`, `baseline_false_alarms`, `baseline_correct_negatives`, `units`.
  - `bounds` and `control` remain invariant under `start`/`end`/`level` query filters. Invalid/empty combinations return HTTP 400/422.
- **Commands & verification:** `uv sync --python 3.11`, `uv run --locked ruff check engine tests` (pass), `uv run --locked ruff format --check engine tests` (pass), `uv run --locked pytest -v` (30 passed, 1 Starlette deprecation warning).
- **Limitations:** Historical operations study only (never clinical advice). CDC NHSN `ua7e-t2fy` is a revised archival series (no frozen as-reported vintages). `2024-05`..`2024-11` voluntary reporting pause is excluded from training. Provisional trailing week `2026-12-12` is excluded from scoring. Per-jurisdiction 80% interval coverage ranges from `0.661` (`IL` H1) to `0.908` (`CA` H1).

## Web application

The lead implemented the React and TypeScript client in `web/src`. The scenario controls query the service with the selected assumptions. The record explorer, case view, charts and exports share a single response. `serve.py` mounts compiled assets after the API routes. Run `npm --prefix web run build` and `npm --prefix web test` to exercise the production bundle.
