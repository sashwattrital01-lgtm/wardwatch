# Wardwatch architecture

```mermaid
flowchart LR
    S[Public source] --> C[Validated local cache]
    C --> N[Normalized dated observations]
    N --> A[Exploratory analysis]
    N --> M[Chronological forecast evaluation]
    M --> D[Offline artifacts]
    D --> F[FastAPI replay and scenarios]
    F --> W[Interactive web client]
    W --> X[CSV and PDF]
```

Source ingestion must use timeouts, retries, caching and integrity checks. Record dates, units, coverage, original URLs, digests, missing data and exclusions. Raw caches, credentials, environments and large artifacts stay out of Git. Provide runnable EDA with distribution and missingness checks, deterministic out-of-sample scoring and baseline. Training and calibration use earlier observations only. Score on the same dates and label assumptions and revised series. Test invalid input, data invariants, model performance calculations, information cutoff and real API responses. Keep test fixtures out of production.

## Methods and reproducibility

### Data ingestion and provenance (`engine/ingest.py`)
- Source: CDC NHSN Weekly Hospital Respiratory Data (HRD) Metrics by Jurisdiction (`ua7e-t2fy`), Socrata JSON API `https://data.cdc.gov/resource/ua7e-t2fy.json` (selected 16 core columns) with reference CSV `https://data.cdc.gov/api/views/ua7e-t2fy/rows.csv?accessType=DOWNLOAD`.
- Safeguards: `httpx` client with 30s timeout, up to 4 attempts with exponential backoff, `$select=count(*)` completeness check, atomic temp-file writes, raw cache in `data/raw/` (gitignored), and SHA-256 verification on reload.
- Snapshot: 22,244 raw rows across 2020-08-08 to 2026-12-12 (raw SHA-256 `722f3fdfff29ef7d75cd00abeaeac6c1c50fa4866ae71c9b879fa2b9d189a57e`). Normalized compact panel retains 12 regional states (`CA, NY, TX, FL, IL, PA, OH, GA, NC, MI, WA, MA`, median 57.2% of U.S. total) plus `USA` national reference: 4,316 rows (CSV SHA-256 `9b82456e45dbfe3b579526dc705b7dd50ea4059e670b0e178db65526e23f2055`).
- Reporting regimes classified explicitly:
  - `early_ramp_pre_2022_02` (`< 2022-02-05`): sparse early reporting in several states (91 blank admissions, min 0.0% reporting).
  - `mandatory_2022_2024` (`2022-02-05` to `2024-04-27`): 1,404 model-panel state-weeks, 0 blanks, median 92.2% reporting (min 80.8%).
  - `voluntary_transition_2024` (`2024-05-04` to `2024-11-02`): 324 model-panel state-weeks, 17 blanks, median 36.1% reporting (min 0.0%).
  - `mandatory_post_2024_11` (`>= 2024-11-09`): 1,308 finalized model-panel state-weeks through `2026-12-05`, 0 blanks, median 91.7% reporting (min 72.5%).
- Right-edge provisional cutoff: trailing week `2026-12-12` is flagged provisional and excluded from scoring because per-state median reporting ratio vs prior 8-week median dropped below `0.95` (e.g., CA dropped -13.4 percentage points from 93.4% to 80.0%).

### Exploratory analysis (`engine/eda.py`)
- Runs offline against `data/processed/nhsn_flu_weekly.csv` and writes `data/artifacts/eda_summary.json`.
- Checks weekly spacing/gaps, missingness across admissions/inpatient/ICU/reporting columns, blank vs zero distinctions, distribution quantiles/skewness/IQR outliers, regime shifts, seasonal totals/peaks, autocorrelations (lags 1, 2, 4, 52), and panel share of `USA` aggregate.

### Forecasting, cutoff enforcement, and calibration (`engine/model.py`)
- Task: 1- and 2-week-ahead weekly confirmed influenza hospital admissions (count).
- Observation cutoff: for target week `t` and horizon `h in [1, 2]`, `issue_date = t - 7*h days`. Every lagged feature, inpatient/ICU ratio, reporting-coverage covariate, training target (`target_week <= issue_date`), and residual calibration sample obeys this strict cutoff.
- Training hygiene: excludes blank targets and low-reporting weeks (`flu_reporting_pct < 50%` on either target or anchor lag) so the 2024 voluntary reporting crash does not corrupt growth slopes. Evaluation covers all 109 finalized weeks (`2024-11-09` to `2026-12-05`, 1,308 state-weeks per horizon), spanning two complete seasons (`2024-2025`, `2025-2026`) plus early `2026-2027`.
- Models compared head-to-head on identical held-out dates (expanding-window walk-forward):
  - `persistence` baseline (`y_hat(t) = y(issue_date)`)
  - `pooled_log_growth_ridge`
  - `local_log_growth_ridge`
  - `damped_trend_log_ridge`
  - `pooled_poisson_glm` (`PoissonRegressor(alpha=0.10)` with `StandardScaler`, log-growth clipping guardrail) — **selected primary model** on both horizons.
- Prediction intervals: 80% central (`alpha = 0.20`) asymmetric conformal quantiles computed in log-count space (`log1p(actual) - log1p(forecast)`) strictly from prior residuals (`target_week <= issue_date`), using per-jurisdiction quantiles shrunk toward the pooled global quantile (`w = n_g / (n_g + 20)`) with finite-sample scaling.
- Per-jurisdiction alert threshold `control`: `{min, max, step, default}` derived strictly from pre-held-out `mandatory_2022_2024` training weeks (`default` ~ training p75 rounded to clean step).
- Revised-series caveat: `ua7e-t2fy` provides revised archival counts rather than frozen as-reported vintages; real-time backfill revisions cannot be reproduced from this snapshot.

### Out-of-sample evaluation summary (finalized `2024-11-09` to `2026-12-05`, n = 1,308 per horizon)
- **Horizon 1 (1 week ahead):** `pooled_poisson_glm` MAE `85.70` (RMSE `200.30`) vs `persistence` MAE `112.27` (RMSE `232.85`), **MAE skill `+0.2366`**, empirical 80% interval coverage **`0.7890`** (mean width `327.44`).
- **Horizon 2 (2 weeks ahead):** `pooled_poisson_glm` MAE `155.49` (RMSE `378.56`) vs `persistence` MAE `199.38` (RMSE `410.12`), **MAE skill `+0.2201`**, empirical 80% interval coverage **`0.8066`** (mean width `526.57`).
- `pooled_poisson_glm` outperforms `persistence` on all 12 jurisdictions, both horizons, and every season (`2024-2025`, `2025-2026`, and `2026-2027`).

### Offline artifacts (checked in, compact)
- `data/processed/nhsn_flu_weekly.csv` (~550 KB): normalized weekly panel (12 model states + `USA`).
- `data/artifacts/provenance.json` (~4 KB): URLs, timestamps, SHA-256 digests, row counts, regime rules, exclusions.
- `data/artifacts/eda_summary.json` (~89 KB): distributions, missingness, regime shifts, autocorrelations, seasonal peaks.
- `data/artifacts/replay_bundle.json` (~1.48 MB): precomputed replay series, bounds, level controls, metadata.
- `data/artifacts/evidence.json` (~25 KB): model comparison, seasonal and per-jurisdiction metrics, calibration summary, provenance, EDA highlights, limitations.

### Reproducible commands
```powershell
uv sync --python 3.11
uv run --locked python -m engine.ingest          # uses verified data/raw/ cache; add --force to re-fetch
uv run --locked python -m engine.eda             # offline EDA from data/processed/nhsn_flu_weekly.csv
uv run --locked python -m engine.model           # deterministic walk-forward scoring & artifact generation
uv run --locked pytest -v
uv run --locked ruff check engine tests
uv run --locked ruff format --check engine tests
uv run --locked uvicorn engine.api:app --host 127.0.0.1 --port 8000
```
