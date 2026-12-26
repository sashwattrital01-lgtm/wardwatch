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
