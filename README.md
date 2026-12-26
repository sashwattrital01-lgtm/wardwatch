# Wardwatch

[![Verify](https://github.com/sashwattrital01-lgtm/wardwatch/actions/workflows/ci.yml/badge.svg)](https://github.com/sashwattrital01-lgtm/wardwatch/actions/workflows/ci.yml)

A hospital operations team can review which weeks an admissions alert would have flagged, which surges it would have missed and how reporting coverage changed. Wardwatch compares twelve US states at two forecast horizons.

![Wardwatch interactive dashboard](docs/overview.png)

[Mobile view](docs/mobile.png) · [Architecture and reproduction notes](ARCHITECTURE.md) · [Data and API contract](CONTEXT.md)

## What the backtest shows

**The one-week model reduced average absolute error by 23.7% relative to repeating the last observed count.** Across 1,308 state-weeks, mean absolute error fell from 112.27 to 85.70 admissions. At two weeks it fell from 199.38 to 155.49. The 80% bands covered 78.9% and 80.7% of observations, respectively.

In California the 300-admission scenario flagged 50 of 52 high weeks at the one-week horizon. The two misses are useful cases to inspect before designing an operational alert. No patient data or clinical decisions are involved.

## Try a decision

Choose **California**, one week and a 300-admission threshold. Select a red segment in **Alert history** to inspect a missed week. Raise the threshold and compare misses, false alerts and the persistence baseline. Switch to two weeks to see how the trade-off changes.

Use the date picker or its two sliders to narrow the evaluation window. Hover a chart or focus it and use the arrow keys. Press Enter on the history chart to select a record. **Export** downloads the current selection as CSV or a one-page PDF with assumptions and model results. **Method** compares errors on the same observations.

## Run locally

The checked-in snapshot supports offline analysis after installation. Use Python 3.11, uv, Node.js 24 and npm. On Windows, `./run.ps1` installs the locked dependencies, builds the client and starts the server. The equivalent commands work across platforms.

```sh
git clone https://github.com/sashwattrital01-lgtm/wardwatch.git
cd wardwatch
uv sync --locked --python 3.11
npm --prefix web ci
npm --prefix web run build
uv run --locked uvicorn serve:app --host 127.0.0.1 --port 8000
```

Open [the dashboard](http://127.0.0.1:8000) or [interactive API documentation](http://127.0.0.1:8000/docs). Request [an example scenario](http://127.0.0.1:8000/api/v1/replay?group=CA&horizon=1&level=300) or inspect [evaluation metadata](http://127.0.0.1:8000/api/v1/evidence).

### Docker

```sh
docker build -t wardwatch .
docker run --rm -p 127.0.0.1:8000:8000 wardwatch
```

The image bundles the compiled client, service and snapshot for one origin. It runs as a non-root user. The health endpoint is `/health`.

## Data and methods

The model treats the weekly count $Y$ as a Poisson response with conditional mean $\mu=\exp(X\beta)$. An expanding window pools observations across states. Each forecast for week $t$ at horizon $h$ uses data through reporting week $t-h$. Features include earlier admissions, hospital context, reporting coverage and seasonality. The baseline repeats the last available count.

Intervals come from earlier log-count forecast errors. Local quantiles are shrunk toward pooled quantiles with weight $n/(n+20)$. An alert requires the forecast to reach the selected threshold. A hit also requires the observation to reach it. The comparison period informed the choice among candidate models, so these are retrospective model-comparison results.

[CDC NHSN Weekly Hospital Respiratory Data](https://data.cdc.gov/Public-Health-Surveillance/Weekly-Hospital-Respiratory-Data-HRD-Metrics-by-Ju/ua7e-t2fy/about_data) provide aggregate, revised reports. The study excludes the voluntary reporting transition from training targets and the last provisional week from scoring. It scores 109 weeks from November 9, 2024 through December 5, 2026. Reporting-week separation differs from the time available after a public release. Results measure regional demand and cannot prescribe staffing levels or treatment.

Inspect [provenance](data/artifacts/provenance.json), [EDA](data/artifacts/eda_summary.json) and [model comparisons](data/artifacts/evidence.json).

## Architecture

```mermaid
flowchart LR
    A["CDC NHSN"] --> B["Retry, cache and validate"]
    B --> C["Dated observations"]
    C --> D["EDA and quality checks"]
    C --> E["Forecast and baseline"]
    E --> F["Out-of-sample records"]
    F --> G["FastAPI scenarios"]
    G --> H["React and TypeScript"]
    H --> I["CSV and PDF"]
```

### Reproduce the analysis

Run from the repository root after installation. Rebuilding can fetch historical files and replace derived outputs. A changed upstream snapshot can produce different results. Use a separate checkout to preserve the published analysis.

```sh
uv run --locked python -m engine.ingest
uv run --locked python -m engine.eda
uv run --locked python -m engine.model
```

### Verify the build

```sh
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest -q
cd web
npm ci
npm run build
npx playwright install chromium
npm test
```

Playwright launches the real service on a temporary local port. To refresh the screenshots, run the final command with `CAPTURE=1` in the environment. For a hosted demo, deploy the container on port 8000 and check both the dashboard and the health endpoint before adding the public demo link here. This repository provides a local demo.
