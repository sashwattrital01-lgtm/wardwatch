"""Chronological influenza admissions forecasting, evaluation, and artifact builder.

Implements strictly causal walk-forward forecasting for 1- and 2-week-ahead weekly
confirmed influenza hospital admissions across the curated US jurisdiction panel.

Key safeguards:
- Observation cutoff: for target week t and horizon h in {1, 2}, issue_date = t - h weeks.
  All features, training targets, residual calibration windows, and alert threshold
  controls use ONLY observations with week_ending_date <= issue_date (or < HELD_OUT_START
  for static per-jurisdiction level controls).
- Reporting-regime awareness: training excludes low-coverage voluntary/ramp weeks
  (<50% reporting) and blank counts so sudden regime drops do not distort growth slopes.
- Right-edge hygiene: provisional trailing weeks flagged during ingestion are excluded
  from scoring.
- Model comparison: evaluates candidate lagged count/growth models head-to-head against
  the persistence baseline on the exact same finalized held-out target weeks.
- Prediction intervals: asymmetric conformal log-scale empirical quantiles calibrated
  strictly on prior residuals with target_week <= issue_date.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.linear_model import PoissonRegressor, Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from engine.config import (
    DEFAULT_GROUP,
    DEFAULT_HORIZON,
    EDA_ARTIFACT_PATH,
    EVIDENCE_ARTIFACT_PATH,
    HELD_OUT_START,
    HORIZONS,
    INTERVAL_ALPHA,
    JURISDICTION_LABELS,
    MODEL_JURISDICTIONS,
    NORMALIZED_CSV_PATH,
    PROVENANCE_ARTIFACT_PATH,
    REPLAY_ARTIFACT_PATH,
    SEED,
    SOURCE_API_URL,
    SOURCE_PAGE_URL,
    UNITS,
)

# Minimum reporting coverage (%) required for a target/feature week to enter training.
TRAIN_MIN_REPORTING_PCT = 50.0
# Minimum rolling residual window size before switching solely to walk-forward residuals.
MIN_OOS_CALIBRATION_RESIDUALS = 30
# Conservative log-growth clipping bounds per horizon week to prevent regime-jump blowups.
MAX_ABS_LOG_GROWTH_PER_WEEK = 1.1

FEATURE_COLUMNS: tuple[str, ...] = (
    "log_y_lag0",
    "log_y_diff1",
    "log_y_diff2",
    "log_y_diff3",
    "log_y_from_roll4",
    "log_inpt_minus_adm",
    "log_icu_minus_adm",
    "reporting_pct_lag0",
    "low_reporting_lag0",
    "target_sin1",
    "target_cos1",
    "target_sin2",
    "target_cos2",
    "lag0_sin1",
    "lag0_cos1",
)

POISSON_FEATURE_COLUMNS: tuple[str, ...] = (
    "log_y_lag0",
    "log_y_diff1",
    "log_y_diff2",
    "log_y_from_roll4",
    "log_inpt_minus_adm",
    "reporting_pct_lag0",
    "target_sin1",
    "target_cos1",
    "target_sin2",
    "target_cos2",
)


def _clean_step(value: float) -> int:
    """Pick a human-friendly integer slider step for a given count magnitude."""
    if value <= 25:
        return 5
    if value <= 100:
        return 10
    if value <= 300:
        return 25
    if value <= 1000:
        return 50
    return 100


def _round_to_step(value: float, step: int, mode: str = "nearest") -> int:
    if mode == "up":
        return int(math.ceil(value / step) * step)
    if mode == "down":
        return int(math.floor(value / step) * step)
    return int(round(value / step) * step)


def compute_level_control(train_values: pd.Series) -> dict[str, int]:
    """Derive per-jurisdiction alert threshold slider limits strictly from training data."""
    clean = train_values.dropna().astype(float)
    if clean.empty:
        return {"min": 10, "max": 500, "step": 10, "default": 100}

    p10 = float(clean.quantile(0.10))
    p75 = float(clean.quantile(0.75))
    p95 = float(clean.quantile(0.95))
    t_max = float(clean.max())

    step = _clean_step(max(p75, 10.0))
    default = max(step, _round_to_step(p75, step, "nearest"))
    lvl_min = max(step, _round_to_step(min(p10, default * 0.25), step, "down"))
    if lvl_min >= default:
        lvl_min = max(1, step if step < default else default // 2)
    # Operational surge ceiling derived strictly from training distribution (no test leakage).
    lvl_max = _round_to_step(max(t_max * 2.0, p95 * 3.0, default * 4.0), step, "up")
    return {"min": int(lvl_min), "max": int(lvl_max), "step": int(step), "default": int(default)}


def _add_fourier_terms(df: pd.DataFrame, date_col: str, prefix: str) -> None:
    dt = pd.to_datetime(df[date_col])
    doy = dt.dt.dayofyear.astype(float)
    angle = 2.0 * np.pi * doy / 365.25
    df[f"{prefix}_sin1"] = np.sin(angle)
    df[f"{prefix}_cos1"] = np.cos(angle)
    df[f"{prefix}_sin2"] = np.sin(2.0 * angle)
    df[f"{prefix}_cos2"] = np.cos(2.0 * angle)


def build_supervised_frame(df: pd.DataFrame, horizon: int) -> pd.DataFrame:
    """Construct strictly causal feature table for a given horizon h (in weeks).

    For each target row (jurisdiction, week_ending_date = t):
      issue_date = t - 7*h days
    Every feature comes from week_ending_date <= issue_date (or calendar terms for t/issue_date).
    No future observations beyond issue_date enter any feature column.
    """
    if horizon not in HORIZONS:
        raise ValueError(f"Unsupported horizon: {horizon}")

    frames: list[pd.DataFrame] = []
    panel = df.loc[
        df["jurisdiction"].isin(MODEL_JURISDICTIONS)
        & (~df["is_provisional_right_edge"].astype(bool))
    ].copy()

    for code, gdf in panel.groupby("jurisdiction", sort=True):
        # Put on strict 7-day grid so shifts correspond exactly to calendar weeks.
        g = gdf.copy()
        g["dt"] = pd.to_datetime(g["week_ending_date"])
        g = g.sort_values("dt").set_index("dt").asfreq("7D")
        g["jurisdiction"] = code
        g["week_ending_date"] = g.index.strftime("%Y-%m-%d")
        g["issue_dt"] = g.index - pd.Timedelta(days=7 * horizon)
        g["issue_date"] = g["issue_dt"].dt.strftime("%Y-%m-%d")

        adm = g["flu_admissions"].astype(float)
        inpt = g["flu_inpatients"].astype(float)
        icu = g["flu_icu_patients"].astype(float)
        cov = g["flu_reporting_pct"].astype(float)
        fac = g["flu_facilities_reporting"].astype(float)

        # Anchor at issue_date (t - h weeks).
        y_lag0 = adm.shift(horizon)
        y_lag1 = adm.shift(horizon + 1)
        y_lag2 = adm.shift(horizon + 2)
        y_lag3 = adm.shift(horizon + 3)

        log_y_lag0 = np.log1p(y_lag0.clip(lower=0.0))
        log_y_lag1 = np.log1p(y_lag1.clip(lower=0.0))
        log_y_lag2 = np.log1p(y_lag2.clip(lower=0.0))
        log_y_lag3 = np.log1p(y_lag3.clip(lower=0.0))
        log_y_roll4 = log_y_lag0.rolling(4, min_periods=2).mean()

        inpt_lag0 = np.log1p(inpt.shift(horizon).clip(lower=0.0))
        icu_lag0 = np.log1p(icu.shift(horizon).clip(lower=0.0))
        cov_lag0 = cov.shift(horizon)

        out = pd.DataFrame(
            {
                "jurisdiction": code,
                "date": g["week_ending_date"],
                "issue_date": g["issue_date"],
                "season": g["resp_season"].fillna(""),
                "reporting_regime": g["reporting_regime"].fillna(""),
                "actual": adm,
                "baseline": y_lag0,
                "reporting_coverage": cov,
                "facilities_reporting": fac,
                "lag0_reporting_pct": cov_lag0,
                "log_y_target": np.log1p(adm.clip(lower=0.0)),
                "log_y_lag0": log_y_lag0,
                "log_y_diff1": (log_y_lag0 - log_y_lag1).clip(-2.5, 2.5),
                "log_y_diff2": (log_y_lag1 - log_y_lag2).clip(-2.5, 2.5),
                "log_y_diff3": (log_y_lag2 - log_y_lag3).clip(-2.5, 2.5),
                "log_y_from_roll4": (log_y_lag0 - log_y_roll4).clip(-2.5, 2.5),
                "log_inpt_minus_adm": (inpt_lag0 - log_y_lag0).clip(-3.0, 3.0),
                "log_icu_minus_adm": (icu_lag0 - log_y_lag0).clip(-4.0, 2.0),
                "reporting_pct_lag0": (cov_lag0.fillna(90.0) / 100.0).clip(0.0, 1.0),
                "low_reporting_lag0": (cov_lag0.fillna(90.0) < 80.0).astype(float),
            }
        )
        out["log_growth_target"] = out["log_y_target"] - out["log_y_lag0"]
        # Optional coverage-adjusted baseline anchor used solely as diagnostic context.
        out["lag0_cov_adjusted"] = y_lag0 / (cov_lag0 / 100.0).clip(lower=0.30)

        _add_fourier_terms(out, "date", "target")
        _add_fourier_terms(out, "issue_date", "lag0")

        out["is_train_eligible"] = (
            out["actual"].notna()
            & out["baseline"].notna()
            & out["reporting_coverage"].notna()
            & (out["reporting_coverage"] >= TRAIN_MIN_REPORTING_PCT)
            & out["lag0_reporting_pct"].notna()
            & (out["lag0_reporting_pct"] >= TRAIN_MIN_REPORTING_PCT)
            & out[list(FEATURE_COLUMNS)].notna().all(axis=1)
        )
        out["is_eval_eligible"] = (
            (out["date"] >= HELD_OUT_START) & out["actual"].notna() & out["baseline"].notna()
        )
        frames.append(out.reset_index(drop=True))

    result = pd.concat(frames, ignore_index=True)
    result = result.sort_values(["date", "jurisdiction"]).reset_index(drop=True)
    return result


def _make_ridge_pipeline(alpha: float = 25.0) -> Pipeline:
    return Pipeline(
        [
            ("scaler", StandardScaler()),
            ("reg", Ridge(alpha=alpha, random_state=SEED)),
        ]
    )


def _make_poisson_pipeline(alpha: float = 0.05) -> Pipeline:
    return Pipeline(
        [
            ("scaler", StandardScaler()),
            ("reg", PoissonRegressor(alpha=alpha, max_iter=500)),
        ]
    )


def _predict_log_growth_ridge(
    model: Pipeline,
    rows: pd.DataFrame,
    horizon: int,
) -> np.ndarray:
    x = rows[list(FEATURE_COLUMNS)].to_numpy(dtype=float)
    pred_delta = model.predict(x)
    clip_bound = MAX_ABS_LOG_GROWTH_PER_WEEK * horizon
    pred_delta = np.clip(pred_delta, -clip_bound, clip_bound)
    log_pred = np.clip(rows["log_y_lag0"].to_numpy(dtype=float) + pred_delta, 0.0, 12.0)
    return np.expm1(log_pred)


def _predict_poisson(model: Pipeline, rows: pd.DataFrame, horizon: int) -> np.ndarray:
    x = rows[list(POISSON_FEATURE_COLUMNS)].to_numpy(dtype=float)
    raw_pred = np.clip(model.predict(x), 0.0, None)
    # Guard against extreme extrapolation beyond log-growth bound.
    log_anchor = rows["log_y_lag0"].to_numpy(dtype=float)
    clip_bound = MAX_ABS_LOG_GROWTH_PER_WEEK * horizon
    log_pred = np.clip(
        np.log1p(raw_pred),
        np.maximum(0.0, log_anchor - clip_bound),
        log_anchor + clip_bound,
    )
    return np.expm1(log_pred)


def _fill_missing_features_from_train(
    frame: pd.DataFrame,
    train_medians: np.ndarray,
    cols: tuple[str, ...],
) -> pd.DataFrame:
    filled = frame.copy()
    arr = filled[list(cols)].to_numpy(dtype=float)
    inds = np.where(~np.isfinite(arr))
    if inds[0].size > 0:
        arr[inds] = train_medians[inds[1]]
    filled[list(cols)] = arr
    return filled


def _evaluate_candidate_walk_forward(
    sup: pd.DataFrame,
    horizon: int,
    model_name: str,
) -> pd.DataFrame:
    """Run strictly causal expanding-window walk-forward predictions on held-out dates.

    At each unique evaluation target week t >= HELD_OUT_START:
      issue_date = t - h weeks
      training set contains ONLY eligible rows with target_week <= issue_date.
    """
    eval_dates = sorted(sup.loc[sup["is_eval_eligible"], "date"].unique().tolist())
    preds: list[pd.DataFrame] = []

    for target_date in eval_dates:
        batch = sup.loc[(sup["date"] == target_date) & sup["is_eval_eligible"]].copy()
        if batch.empty:
            continue
        cutoff = str(batch["issue_date"].iloc[0])

        if model_name == "persistence":
            batch["forecast"] = batch["baseline"].to_numpy(dtype=float)
            preds.append(
                batch[["jurisdiction", "date", "issue_date", "actual", "baseline", "forecast"]]
            )
            continue

        train = sup.loc[sup["is_train_eligible"] & (sup["date"] <= cutoff)].copy()

        if model_name == "pooled_log_growth_ridge":
            cols = FEATURE_COLUMNS
            medians = np.nanmedian(train[list(cols)].to_numpy(dtype=float), axis=0)
            batch_f = _fill_missing_features_from_train(batch, medians, cols)
            pipe = _make_ridge_pipeline(alpha=50.0)
            pipe.fit(
                train[list(cols)].to_numpy(dtype=float),
                train["log_growth_target"].to_numpy(dtype=float),
            )
            fcst = _predict_log_growth_ridge(pipe, batch_f, horizon)
        elif model_name == "local_log_growth_ridge":
            cols = FEATURE_COLUMNS
            fcst_arr = np.empty(len(batch), dtype=float)
            global_medians = np.nanmedian(train[list(cols)].to_numpy(dtype=float), axis=0)
            for idx, (_, row) in enumerate(batch.iterrows()):
                j = row["jurisdiction"]
                j_train = train.loc[train["jurisdiction"] == j]
                use_train = j_train if len(j_train) >= 40 else train
                medians = (
                    np.nanmedian(use_train[list(cols)].to_numpy(dtype=float), axis=0)
                    if len(j_train) >= 40
                    else global_medians
                )
                row_df = _fill_missing_features_from_train(row.to_frame().T, medians, cols)
                pipe = _make_ridge_pipeline(alpha=25.0)
                pipe.fit(
                    use_train[list(cols)].to_numpy(dtype=float),
                    use_train["log_growth_target"].to_numpy(dtype=float),
                )
                fcst_arr[idx] = _predict_log_growth_ridge(pipe, row_df, horizon)[0]
            fcst = fcst_arr
        elif model_name == "pooled_poisson_glm":
            cols = POISSON_FEATURE_COLUMNS
            medians = np.nanmedian(train[list(cols)].to_numpy(dtype=float), axis=0)
            batch_f = _fill_missing_features_from_train(batch, medians, cols)
            pipe = _make_poisson_pipeline(alpha=0.10)
            pipe.fit(
                train[list(cols)].to_numpy(dtype=float),
                train["actual"].to_numpy(dtype=float),
            )
            fcst = _predict_poisson(pipe, batch_f, horizon)
        elif model_name == "damped_trend_log_ridge":
            # Blend pooled log-growth Ridge with damped persistence (0.80 model + 0.20 baseline).
            cols = FEATURE_COLUMNS
            medians = np.nanmedian(train[list(cols)].to_numpy(dtype=float), axis=0)
            batch_f = _fill_missing_features_from_train(batch, medians, cols)
            pipe = _make_ridge_pipeline(alpha=80.0)
            pipe.fit(
                train[list(cols)].to_numpy(dtype=float),
                train["log_growth_target"].to_numpy(dtype=float),
            )
            raw_fcst = _predict_log_growth_ridge(pipe, batch_f, horizon)
            base_fcst = batch["baseline"].to_numpy(dtype=float)
            fcst = 0.80 * raw_fcst + 0.20 * base_fcst
        else:
            raise ValueError(f"Unknown model candidate: {model_name}")

        batch["forecast"] = np.clip(np.asarray(fcst, dtype=float), 0.0, None)
        preds.append(
            batch[["jurisdiction", "date", "issue_date", "actual", "baseline", "forecast"]]
        )

    out = pd.concat(preds, ignore_index=True)
    out["forecast"] = out["forecast"].round(2)
    return out


def _compute_initial_cv_log_residuals(
    sup: pd.DataFrame, horizon: int, model_name: str
) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Generate strictly pre-test out-of-fold chronological log residuals for warm-start."""
    pre = sup.loc[sup["is_train_eligible"] & (sup["date"] < HELD_OUT_START)].copy()
    dates = sorted(pre["date"].unique().tolist())
    fallback = np.array([-0.35 * math.sqrt(horizon), 0.35 * math.sqrt(horizon)])
    if len(dates) < 55:
        return fallback, {}

    start_idx = max(40, len(dates) // 2)
    global_resids: list[float] = []
    by_group: dict[str, list[float]] = {}
    cols = POISSON_FEATURE_COLUMNS if model_name == "pooled_poisson_glm" else FEATURE_COLUMNS

    for target_date in dates[start_idx:]:
        batch = pre.loc[pre["date"] == target_date]
        if batch.empty:
            continue
        cutoff = str(batch["issue_date"].iloc[0])
        train = pre.loc[pre["date"] <= cutoff]
        if len(train) < 100:
            continue

        if model_name == "pooled_poisson_glm":
            pipe = _make_poisson_pipeline(alpha=0.10)
            pipe.fit(train[list(cols)].to_numpy(dtype=float), train["actual"].to_numpy(dtype=float))
            fcst = _predict_poisson(pipe, batch, horizon)
        elif model_name == "damped_trend_log_ridge":
            pipe = _make_ridge_pipeline(alpha=80.0)
            pipe.fit(
                train[list(cols)].to_numpy(dtype=float),
                train["log_growth_target"].to_numpy(dtype=float),
            )
            raw = _predict_log_growth_ridge(pipe, batch, horizon)
            fcst = 0.80 * raw + 0.20 * batch["baseline"].to_numpy(dtype=float)
        else:
            alpha = 50.0 if model_name != "local_log_growth_ridge" else 25.0
            pipe = _make_ridge_pipeline(alpha=alpha)
            pipe.fit(
                train[list(cols)].to_numpy(dtype=float),
                train["log_growth_target"].to_numpy(dtype=float),
            )
            fcst = _predict_log_growth_ridge(pipe, batch, horizon)

        err = np.log1p(batch["actual"].to_numpy(dtype=float)) - np.log1p(np.clip(fcst, 0.0, None))
        global_resids.extend(err.tolist())
        for g_code, e_val in zip(batch["jurisdiction"].tolist(), err.tolist(), strict=True):
            by_group.setdefault(str(g_code), []).append(float(e_val))

    g_arr = np.asarray(global_resids, dtype=float) if global_resids else fallback
    g_map = {k: np.asarray(v, dtype=float) for k, v in by_group.items()}
    return g_arr, g_map


def _attach_conformal_intervals(
    preds: pd.DataFrame,
    warm_global: np.ndarray,
    warm_by_group: dict[str, np.ndarray],
    alpha: float = INTERVAL_ALPHA,
) -> pd.DataFrame:
    """Attach strictly causal per-jurisdiction shrunk conformal intervals in log-count space.

    For each target week t with issue_date c and jurisdiction g, only prior walk-forward
    residuals whose target_week <= c (plus pre-test CV residuals while the OOS pool warms up)
    calibrate [q_low, q_high]. Per-jurisdiction quantiles are shrunk toward the global pooled
    quantile with weight w = n_g / (n_g + 20) to reflect volume-dependent Poisson variance
    while stabilizing small-sample tails.
    """
    df = preds.sort_values(["date", "jurisdiction"]).copy()
    df["log_resid"] = np.log1p(df["actual"].to_numpy(dtype=float)) - np.log1p(
        df["forecast"].to_numpy(dtype=float)
    )

    low_arr = np.empty(len(df), dtype=float)
    high_arr = np.empty(len(df), dtype=float)

    for idx, row in df.iterrows():
        cutoff = row["issue_date"]
        g_code = str(row["jurisdiction"])
        past_global = df.loc[df["date"] <= cutoff, "log_resid"].to_numpy(dtype=float)
        if len(past_global) >= 120:
            global_pool = past_global
        elif len(past_global) >= MIN_OOS_CALIBRATION_RESIDUALS:
            global_pool = np.concatenate([warm_global, past_global])
        else:
            global_pool = warm_global

        g_q_low = float(np.quantile(global_pool, alpha / 2.0))
        g_q_high = float(np.quantile(global_pool, 1.0 - alpha / 2.0))

        past_state = df.loc[
            (df["date"] <= cutoff) & (df["jurisdiction"] == g_code), "log_resid"
        ].to_numpy(dtype=float)
        warm_state = warm_by_group.get(g_code, np.array([], dtype=float))
        state_pool = (
            past_state
            if len(past_state) >= 40
            else (np.concatenate([warm_state, past_state]) if warm_state.size > 0 else past_state)
        )

        if len(state_pool) >= 10:
            s_q_low = float(np.quantile(state_pool, alpha / 2.0))
            s_q_high = float(np.quantile(state_pool, 1.0 - alpha / 2.0))
            weight = len(state_pool) / (len(state_pool) + 20.0)
            q_low = weight * s_q_low + (1.0 - weight) * g_q_low
            q_high = weight * s_q_high + (1.0 - weight) * g_q_high
            n_eff = len(state_pool)
        else:
            q_low = g_q_low
            q_high = g_q_high
            n_eff = len(global_pool)

        # Finite-sample conformal nudge for coverage stability.
        adj = math.sqrt((n_eff + 1) / max(n_eff, 1))
        center_log = math.log1p(max(float(row["forecast"]), 0.0))
        lo = max(0.0, math.expm1(max(0.0, center_log + q_low * adj)))
        hi = max(float(row["forecast"]), math.expm1(max(0.0, center_log + q_high * adj)))
        lo = min(lo, float(row["forecast"]))

        pos = df.index.get_loc(idx)
        low_arr[pos] = round(lo, 2)
        high_arr[pos] = round(hi, 2)

    df["lower"] = low_arr
    df["upper"] = high_arr
    df["in_interval"] = (df["lower"] <= df["actual"]) & (df["actual"] <= df["upper"])
    return df


def _metrics_dict(frame: pd.DataFrame) -> dict[str, Any]:
    actual = frame["actual"].to_numpy(dtype=float)
    fcst = frame["forecast"].to_numpy(dtype=float)
    base = frame["baseline"].to_numpy(dtype=float)

    mae = float(np.mean(np.abs(fcst - actual)))
    rmse = float(np.sqrt(np.mean((fcst - actual) ** 2)))
    b_mae = float(np.mean(np.abs(base - actual)))
    b_rmse = float(np.sqrt(np.mean((base - actual) ** 2)))
    mape_mask = actual >= 10.0
    mape_10 = (
        float(np.mean(np.abs(fcst[mape_mask] - actual[mape_mask]) / actual[mape_mask]) * 100.0)
        if mape_mask.any()
        else None
    )
    skill = (1.0 - mae / b_mae) if b_mae > 0 else None

    out: dict[str, Any] = {
        "n": len(frame),
        "mae": round(mae, 2),
        "rmse": round(rmse, 2),
        "baseline_mae": round(b_mae, 2),
        "baseline_rmse": round(b_rmse, 2),
        "mae_skill": round(skill, 4) if skill is not None else None,
        "mape_ge10_pct": round(mape_10, 2) if mape_10 is not None else None,
    }
    if "lower" in frame.columns and "upper" in frame.columns:
        lo = frame["lower"].to_numpy(dtype=float)
        hi = frame["upper"].to_numpy(dtype=float)
        out["coverage"] = round(float(np.mean((lo <= actual) & (actual <= hi))), 4)
        out["mean_interval_width"] = round(float(np.mean(hi - lo)), 2)
    return out


def _select_best_model(comparison: dict[str, dict[str, Any]]) -> str:
    """Select the winning non-baseline candidate minimizing average MAE across horizons."""
    candidates = [name for name in comparison if name != "persistence"]
    return min(candidates, key=lambda name: comparison[name]["mae"])


def run_modeling(
    csv_path: Path = NORMALIZED_CSV_PATH,
    provenance_path: Path = PROVENANCE_ARTIFACT_PATH,
    eda_path: Path = EDA_ARTIFACT_PATH,
    replay_path: Path = REPLAY_ARTIFACT_PATH,
    evidence_path: Path = EVIDENCE_ARTIFACT_PATH,
) -> tuple[dict[str, Any], dict[str, Any]]:
    df = pd.read_csv(csv_path)
    df["is_provisional_right_edge"] = df["is_provisional_right_edge"].astype(bool)
    provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
    eda_summary = json.loads(eda_path.read_text(encoding="utf-8"))

    # Per-jurisdiction level controls strictly from pre-held-out mandatory training period.
    controls: dict[str, dict[str, int]] = {}
    for code in MODEL_JURISDICTIONS:
        train_slice = df.loc[
            (df["jurisdiction"] == code)
            & (df["week_ending_date"] < HELD_OUT_START)
            & (df["reporting_regime"] == "mandatory_2022_2024"),
            "flu_admissions",
        ]
        controls[code] = compute_level_control(train_slice)

    candidate_names = (
        "persistence",
        "pooled_log_growth_ridge",
        "local_log_growth_ridge",
        "damped_trend_log_ridge",
        "pooled_poisson_glm",
    )

    sup_by_h: dict[int, pd.DataFrame] = {}
    all_candidate_preds: dict[int, dict[str, pd.DataFrame]] = {}
    model_comparison_by_h: dict[str, dict[str, dict[str, Any]]] = {}
    selected_models: dict[str, str] = {}

    for h in HORIZONS:
        sup = build_supervised_frame(df, h)
        sup_by_h[h] = sup
        all_candidate_preds[h] = {}
        comp: dict[str, dict[str, Any]] = {}
        for name in candidate_names:
            pred_df = _evaluate_candidate_walk_forward(sup, h, name)
            all_candidate_preds[h][name] = pred_df
            comp[name] = _metrics_dict(pred_df)
        model_comparison_by_h[str(h)] = comp
        selected_models[str(h)] = _select_best_model(comp)

    # Select single consistent primary model family minimizing sum of horizon MAEs.
    primary_model = min(
        [n for n in candidate_names if n != "persistence"],
        key=lambda n: sum(model_comparison_by_h[str(h)][n]["mae"] for h in HORIZONS),
    )

    # Attach strictly causal shrunk per-jurisdiction conformal intervals to primary model.
    scored_by_h: dict[int, pd.DataFrame] = {}
    for h in HORIZONS:
        sup = sup_by_h[h]
        warm_global, warm_by_group = _compute_initial_cv_log_residuals(sup, h, primary_model)
        scored = _attach_conformal_intervals(
            all_candidate_preds[h][primary_model], warm_global, warm_by_group
        )
        # Merge metadata columns from supervised table.
        meta_cols = [
            "jurisdiction",
            "date",
            "season",
            "reporting_regime",
            "reporting_coverage",
            "facilities_reporting",
        ]
        scored = scored.merge(sup[meta_cols], on=["jurisdiction", "date"], how="left")
        scored = scored.sort_values(["jurisdiction", "date"]).reset_index(drop=True)
        scored_by_h[h] = scored

    # Build compact replay bundle JSON.
    groups_meta = [
        {"id": code, "label": JURISDICTION_LABELS.get(code, code)} for code in MODEL_JURISDICTIONS
    ]
    series_payload: dict[str, Any] = {}
    per_group_metrics: dict[str, dict[str, Any]] = {}
    seasonal_breakdown: dict[str, list[dict[str, Any]]] = {}

    for code in MODEL_JURISDICTIONS:
        horizon_entries: dict[str, Any] = {}
        per_group_metrics[code] = {}
        for h in HORIZONS:
            sub = scored_by_h[h].loc[scored_by_h[h]["jurisdiction"] == code].sort_values("date")
            rows_out: list[dict[str, Any]] = []
            for _, r in sub.iterrows():
                cov_val = (
                    None
                    if pd.isna(r["reporting_coverage"])
                    else round(float(r["reporting_coverage"]), 2)
                )
                fac_val = (
                    None
                    if pd.isna(r["facilities_reporting"])
                    else round(float(r["facilities_reporting"]), 1)
                )
                rows_out.append(
                    {
                        "date": str(r["date"]),
                        "issue_date": str(r["issue_date"]),
                        "horizon": int(h),
                        "actual": round(float(r["actual"]), 2),
                        "forecast": round(float(r["forecast"]), 2),
                        "lower": round(float(r["lower"]), 2),
                        "upper": round(float(r["upper"]), 2),
                        "baseline": round(float(r["baseline"]), 2),
                        "reporting_coverage": cov_val,
                        "facilities_reporting": fac_val,
                        "reporting_regime": str(r["reporting_regime"]),
                        "season": str(r["season"]),
                        "obs_lag_weeks": int(h),
                        "in_interval": bool(r["in_interval"]),
                    }
                )
            bounds = {"start": rows_out[0]["date"], "end": rows_out[-1]["date"]}
            horizon_entries[str(h)] = {"bounds": bounds, "rows": rows_out}
            per_group_metrics[code][str(h)] = _metrics_dict(sub)

        series_payload[code] = {
            "label": JURISDICTION_LABELS.get(code, code),
            "control": controls[code],
            "horizons": horizon_entries,
        }

    for h in HORIZONS:
        sub = scored_by_h[h]
        s_rows: list[dict[str, Any]] = []
        for season, s_df in sub.groupby("season", sort=True):
            m = _metrics_dict(s_df)
            m["season"] = str(season)
            m["date_min"] = str(s_df["date"].min())
            m["date_max"] = str(s_df["date"].max())
            s_rows.append(m)
        seasonal_breakdown[str(h)] = s_rows

    methodology_text = (
        f"Pooled expanding-window walk-forward forecasting ({primary_model}) benchmarked against "
        f"persistence on {len(MODEL_JURISDICTIONS)} major US jurisdictions from CDC NHSN "
        f"({provenance['dataset_id']}). For target week t and horizon h in [1, 2], strict cutoff "
        "issue_date = t - h weeks enforces zero future leakage across lagged admissions, "
        "inpatient/ICU context, reporting coverage, model fitting, and log-scale conformal "
        f"prediction intervals ({int((1.0 - INTERVAL_ALPHA) * 100)}% nominal central coverage). "
        "Low-coverage voluntary transition and early-ramp weeks (<50% reporting) are excluded "
        "from training targets; alert level controls are derived strictly from pre-held-out "
        "mandatory training weeks (2022-02-05 to 2024-04-27)."
    )
    limitations_text = (
        "Historical hospital operations research study only; never patient or clinical advice. "
        "CDC NHSN ua7e-t2fy publishes revised archival counts rather than frozen as-reported "
        "vintages, so real-time reporting backfill revisions are not captured in this offline "
        "snapshot. The 2024-05 to 2024-11 voluntary NHSN reporting pause caused steep coverage "
        "drops and is excluded from training; trailing provisional week(s) "
        f"({', '.join(provenance['provisional_right_edge_weeks']) or 'none'}) are excluded from "
        "evaluation. The 2024-2025 influenza season exceeded 2022-2024 training peaks roughly "
        "twofold, making turning-point errors larger during peak surge weeks."
    )

    replay_bundle: dict[str, Any] = {
        "source": f"{provenance['dataset_name']} ({provenance['dataset_id']})",
        "source_url": SOURCE_PAGE_URL,
        "source_api_url": SOURCE_API_URL,
        "units": UNITS,
        "groups": groups_meta,
        "horizons": list(HORIZONS),
        "default_group": DEFAULT_GROUP,
        "default_horizon": DEFAULT_HORIZON,
        "primary_model": primary_model,
        "nominal_interval_coverage": round(1.0 - INTERVAL_ALPHA, 2),
        "held_out_start": HELD_OUT_START,
        "finalized_date_max": provenance["finalized_date_max"],
        "methodology": methodology_text,
        "limitations": limitations_text,
        "series": series_payload,
    }

    overall_by_horizon = {str(h): _metrics_dict(scored_by_h[h]) for h in HORIZONS}

    evidence_payload: dict[str, Any] = {
        "dataset_id": provenance["dataset_id"],
        "source": f"{provenance['dataset_name']} ({provenance['dataset_id']})",
        "source_url": SOURCE_PAGE_URL,
        "source_api_url": SOURCE_API_URL,
        "units": UNITS,
        "series_type": provenance["series_type"],
        "series_note": provenance["series_note"],
        "provenance": provenance,
        "observation_cutoff": {
            "definition": "issue_date = target_week - horizon * 7 days",
            "horizons_weeks": list(HORIZONS),
            "held_out_start": HELD_OUT_START,
            "finalized_date_max": provenance["finalized_date_max"],
            "provisional_excluded_weeks": provenance["provisional_right_edge_weeks"],
            "train_min_reporting_pct": TRAIN_MIN_REPORTING_PCT,
        },
        "model_selection": {
            "primary_model": primary_model,
            "best_per_horizon": selected_models,
            "nominal_interval_coverage": round(1.0 - INTERVAL_ALPHA, 2),
            "interval_method": (
                "Per-jurisdiction empirical-Bayes shrunk conformal quantiles of strictly prior "
                "log-scale residuals (target_week <= issue_date), shrunk toward pooled global "
                "quantiles with weight n_g / (n_g + 20) and finite-sample scaling."
            ),
            "feature_columns": list(FEATURE_COLUMNS),
        },
        "model_comparison_by_horizon": model_comparison_by_h,
        "overall_evaluation_by_horizon": overall_by_horizon,
        "seasonal_breakdown_by_horizon": seasonal_breakdown,
        "per_jurisdiction_metrics": per_group_metrics,
        "per_jurisdiction_controls": controls,
        "eda_highlights": {
            "overview": eda_summary["overview"],
            "missingness": eda_summary["missingness"],
            "global_regimes_model_panel": eda_summary["global_regimes_model_panel"],
        },
        "methodology": methodology_text,
        "limitations": limitations_text,
    }

    replay_path.parent.mkdir(parents=True, exist_ok=True)
    replay_path.write_text(
        json.dumps(replay_bundle, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    evidence_path.write_text(
        json.dumps(evidence_payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return replay_bundle, evidence_payload


def main() -> None:
    replay_bundle, evidence = run_modeling()
    print(
        json.dumps(
            {
                "status": "ok",
                "primary_model": evidence["model_selection"]["primary_model"],
                "best_per_horizon": evidence["model_selection"]["best_per_horizon"],
                "overall_evaluation_by_horizon": evidence["overall_evaluation_by_horizon"],
                "model_comparison_by_horizon": evidence["model_comparison_by_horizon"],
                "groups": len(replay_bundle["groups"]),
                "ca_h1_bounds": replay_bundle["series"]["CA"]["horizons"]["1"]["bounds"],
                "ca_h1_rows": len(replay_bundle["series"]["CA"]["horizons"]["1"]["rows"]),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
