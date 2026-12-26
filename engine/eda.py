"""Exploratory data analysis (EDA) for normalized CDC NHSN weekly influenza admissions.

Runs offline directly against data/processed/nhsn_flu_weekly.csv and produces a compact,
deterministic JSON report at data/artifacts/eda_summary.json covering:
- date spacing, gap checks, and finalized vs provisional right-edge weeks
- missingness (blanks vs zeros) across admissions and reporting-coverage columns
- distributions (quantiles, mean, std, skewness, IQR outlier counts)
- reporting-regime shifts (mandatory vs 2024 voluntary pause vs renewed mandatory)
- seasonal totals/peaks and lagged autocorrelations (lags 1, 2, 4, 52)
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from engine.config import (
    EDA_ARTIFACT_PATH,
    MODEL_JURISDICTIONS,
    NORMALIZED_CSV_PATH,
    UNITS,
)


def _round_or_none(value: Any, digits: int = 4) -> float | None:
    if value is None or pd.isna(value):
        return None
    f = float(value)
    if not math.isfinite(f):
        return None
    return round(f, digits)


def _autocorr(series: pd.Series, lag: int) -> float | None:
    s = series.dropna()
    if len(s) <= lag + 2:
        return None
    val = s.autocorr(lag=lag)
    return _round_or_none(val, 4)


def _check_weekly_gaps(dates: pd.Series) -> dict[str, Any]:
    dt = pd.to_datetime(dates).sort_values().drop_duplicates()
    if len(dt) < 2:
        return {"gap_count": 0, "max_gap_days": 0, "gaps": []}
    diffs = dt.diff().dt.days.dropna()
    gap_mask = diffs != 7
    gaps = []
    for idx in diffs.index[gap_mask]:
        pos = dt.index.get_loc(idx)
        prev_date = dt.iloc[pos - 1].strftime("%Y-%m-%d")
        cur_date = dt.iloc[pos].strftime("%Y-%m-%d")
        gaps.append({"from": prev_date, "to": cur_date, "days": int(diffs.loc[idx])})
    return {
        "gap_count": int(gap_mask.sum()),
        "max_gap_days": int(diffs.max()),
        "gaps": gaps[:20],
    }


def _summarize_series_distribution(values: pd.Series) -> dict[str, Any]:
    clean = values.dropna().astype(float)
    if clean.empty:
        return {"non_null_n": 0}
    q = clean.quantile([0.10, 0.25, 0.50, 0.75, 0.90, 0.95, 0.99])
    q1 = float(q.loc[0.25])
    q3 = float(q.loc[0.75])
    iqr = q3 - q1
    upper_fence = q3 + 1.5 * iqr
    skew = float(clean.skew()) if len(clean) >= 3 and clean.std() > 0 else 0.0
    return {
        "non_null_n": len(clean),
        "min": _round_or_none(clean.min(), 2),
        "p10": _round_or_none(q.loc[0.10], 2),
        "p25": _round_or_none(q1, 2),
        "p50": _round_or_none(q.loc[0.50], 2),
        "p75": _round_or_none(q3, 2),
        "p90": _round_or_none(q.loc[0.90], 2),
        "p95": _round_or_none(q.loc[0.95], 2),
        "p99": _round_or_none(q.loc[0.99], 2),
        "max": _round_or_none(clean.max(), 2),
        "mean": _round_or_none(clean.mean(), 2),
        "std": _round_or_none(clean.std(ddof=1), 2) if len(clean) > 1 else 0.0,
        "skewness": _round_or_none(skew, 3),
        "iqr_upper_fence": _round_or_none(upper_fence, 2),
        "iqr_outlier_count": int((clean > upper_fence).sum()),
        "zero_count": int((clean == 0).sum()),
        "negative_count": int((clean < 0).sum()),
    }


def _summarize_regimes(gdf: pd.DataFrame) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for regime, sub in gdf.groupby("reporting_regime", sort=True):
        adm = sub["flu_admissions"]
        cov = sub["flu_reporting_pct"]
        result[str(regime)] = {
            "weeks": len(sub),
            "date_min": str(sub["week_ending_date"].min()),
            "date_max": str(sub["week_ending_date"].max()),
            "blank_admissions": int(adm.isna().sum()),
            "zero_admissions": int((adm == 0).sum()),
            "mean_admissions": _round_or_none(adm.mean(), 2),
            "median_reporting_pct": _round_or_none(cov.median(), 2),
            "min_reporting_pct": _round_or_none(cov.min(), 2),
            "mean_reporting_pct": _round_or_none(cov.mean(), 2),
            "weeks_below_80pct_reporting": int((cov.dropna() < 80.0).sum()),
            "weeks_below_50pct_reporting": int((cov.dropna() < 50.0).sum()),
        }
    return result


def _summarize_seasons(gdf: pd.DataFrame) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for season, sub in gdf.groupby("resp_season", sort=True):
        if not season:
            continue
        clean = sub.dropna(subset=["flu_admissions"])
        peak_date = None
        peak_adm = None
        if not clean.empty:
            peak_idx = clean["flu_admissions"].idxmax()
            peak_date = str(clean.loc[peak_idx, "week_ending_date"])
            peak_adm = _round_or_none(clean.loc[peak_idx, "flu_admissions"], 1)
        rows.append(
            {
                "season": str(season),
                "weeks": len(sub),
                "non_null_weeks": len(clean),
                "date_min": str(sub["week_ending_date"].min()),
                "date_max": str(sub["week_ending_date"].max()),
                "total_admissions": _round_or_none(clean["flu_admissions"].sum(), 1),
                "peak_admissions": peak_adm,
                "peak_week": peak_date,
                "median_reporting_pct": _round_or_none(sub["flu_reporting_pct"].median(), 2),
                "min_reporting_pct": _round_or_none(sub["flu_reporting_pct"].min(), 2),
            }
        )
    return rows


def compute_eda(df: pd.DataFrame) -> dict[str, Any]:
    """Compute complete EDA report for normalized dataset."""
    df = df.copy().sort_values(["jurisdiction", "week_ending_date"]).reset_index(drop=True)
    df["is_provisional_right_edge"] = df["is_provisional_right_edge"].astype(bool)

    provisional_weeks = sorted(
        df.loc[df["is_provisional_right_edge"], "week_ending_date"].unique().tolist()
    )
    finalized_df = df.loc[~df["is_provisional_right_edge"]].copy()

    # Global missingness across tracked numeric columns.
    check_cols = [
        "flu_admissions",
        "flu_admissions_adult",
        "flu_admissions_ped",
        "flu_facilities_reporting",
        "flu_reporting_pct",
        "flu_inpatients",
        "flu_icu_patients",
        "pct_flu_inpatient_beds",
        "pct_inpatient_beds_occupied",
        "inpatient_beds",
    ]
    missingness = {
        col: {
            "missing_count": int(df[col].isna().sum()),
            "missing_pct": _round_or_none(100.0 * df[col].isna().mean(), 3),
        }
        for col in check_cols
        if col in df.columns
    }

    # Global regime summary across model jurisdictions.
    model_finalized = finalized_df.loc[finalized_df["jurisdiction"].isin(MODEL_JURISDICTIONS)]
    global_regimes = _summarize_regimes(model_finalized)

    # Per-jurisdiction detailed analysis.
    per_jurisdiction: dict[str, dict[str, Any]] = {}
    for code in sorted(df["jurisdiction"].unique()):
        gdf = df.loc[df["jurisdiction"] == code].sort_values("week_ending_date")
        gf = gdf.loc[~gdf["is_provisional_right_edge"]].sort_values("week_ending_date")
        # Align series on a strict weekly grid for honest lag autocorrelation.
        adm_series = gf.set_index(pd.to_datetime(gf["week_ending_date"]))["flu_admissions"]
        adm_series = adm_series.asfreq("7D")

        per_jurisdiction[code] = {
            "label": str(gdf["jurisdiction_name"].iloc[0]),
            "in_model_panel": code in MODEL_JURISDICTIONS,
            "total_rows": len(gdf),
            "finalized_rows": len(gf),
            "date_min": str(gdf["week_ending_date"].min()),
            "date_max": str(gdf["week_ending_date"].max()),
            "finalized_date_max": str(gf["week_ending_date"].max()) if not gf.empty else None,
            "weekly_gaps": _check_weekly_gaps(gf["week_ending_date"]),
            "missing_admissions_finalized": int(gf["flu_admissions"].isna().sum()),
            "missing_reporting_pct_finalized": int(gf["flu_reporting_pct"].isna().sum()),
            "blank_vs_zero_admissions": {
                "blank_count": int(gf["flu_admissions"].isna().sum()),
                "zero_count": int((gf["flu_admissions"] == 0).sum()),
                "positive_count": int((gf["flu_admissions"] > 0).sum()),
            },
            "distribution": _summarize_series_distribution(gf["flu_admissions"]),
            "reporting_pct_distribution": _summarize_series_distribution(gf["flu_reporting_pct"]),
            "autocorrelation": {
                "lag_1": _autocorr(adm_series, 1),
                "lag_2": _autocorr(adm_series, 2),
                "lag_4": _autocorr(adm_series, 4),
                "lag_52": _autocorr(adm_series, 52),
            },
            "regimes": _summarize_regimes(gf),
            "seasons": _summarize_seasons(gf),
        }

    # Check USA national reference weekly trend consistency vs sum of model panel.
    panel_sum = (
        model_finalized.groupby("week_ending_date")["flu_admissions"]
        .sum(min_count=len(MODEL_JURISDICTIONS))
        .rename("panel_sum")
    )
    usa_series = (
        finalized_df.loc[finalized_df["jurisdiction"] == "USA"]
        .set_index("week_ending_date")["flu_admissions"]
        .rename("usa_total")
    )
    merged = pd.concat([panel_sum, usa_series], axis=1).dropna()
    panel_share = (merged["panel_sum"] / merged["usa_total"].replace(0, np.nan)).dropna()

    report: dict[str, Any] = {
        "units": UNITS,
        "overview": {
            "rows_total": len(df),
            "rows_finalized": len(finalized_df),
            "jurisdictions_count": int(df["jurisdiction"].nunique()),
            "model_jurisdictions": list(MODEL_JURISDICTIONS),
            "date_min": str(df["week_ending_date"].min()),
            "date_max": str(df["week_ending_date"].max()),
            "finalized_date_max": str(finalized_df["week_ending_date"].max()),
            "provisional_right_edge_weeks": provisional_weeks,
            "duplicate_jurisdiction_weeks": int(
                df.duplicated(subset=["jurisdiction", "week_ending_date"]).sum()
            ),
            "model_panel_share_of_usa_median": _round_or_none(panel_share.median(), 4),
            "model_panel_share_of_usa_mean": _round_or_none(panel_share.mean(), 4),
        },
        "missingness": missingness,
        "global_regimes_model_panel": global_regimes,
        "per_jurisdiction": per_jurisdiction,
    }
    return report


def run_eda(
    csv_path: Path = NORMALIZED_CSV_PATH,
    output_path: Path = EDA_ARTIFACT_PATH,
) -> dict[str, Any]:
    df = pd.read_csv(csv_path)
    report = compute_eda(df)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def main() -> None:
    report = run_eda()
    ov = report["overview"]
    print(
        json.dumps(
            {
                "status": "ok",
                "rows_finalized": ov["rows_finalized"],
                "date_min": ov["date_min"],
                "finalized_date_max": ov["finalized_date_max"],
                "provisional_right_edge_weeks": ov["provisional_right_edge_weeks"],
                "model_panel_share_of_usa_median": ov["model_panel_share_of_usa_median"],
                "global_regimes": report["global_regimes_model_panel"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
