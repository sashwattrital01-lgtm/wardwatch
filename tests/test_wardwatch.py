"""Comprehensive tests for Wardwatch data invariants, leakage checks, modeling, and API."""

from __future__ import annotations

import json
import math
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from engine.api import app
from engine.config import (
    ARTIFACTS_DIR,
    EDA_ARTIFACT_PATH,
    EVIDENCE_ARTIFACT_PATH,
    HELD_OUT_START,
    HORIZONS,
    MODEL_JURISDICTIONS,
    NORMALIZED_CSV_PATH,
    PROVENANCE_ARTIFACT_PATH,
    REPLAY_ARTIFACT_PATH,
)
from engine.ingest import classify_reporting_regime, compute_sha256, normalize_records
from engine.model import FEATURE_COLUMNS, build_supervised_frame, compute_level_control
from engine.service import ServiceValidationError, compute_replay_summary


def _assert_finite_number(value: object, name: str) -> None:
    assert isinstance(value, (int, float)) and not isinstance(value, bool), (
        f"{name} must be numeric (got {type(value).__name__}: {value!r})"
    )
    assert math.isfinite(float(value)), f"{name} must be finite (got {value!r})"


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture(scope="module")
def normalized_df() -> pd.DataFrame:
    df = pd.read_csv(NORMALIZED_CSV_PATH)
    df["is_provisional_right_edge"] = df["is_provisional_right_edge"].astype(bool)
    return df


@pytest.fixture(scope="module")
def replay_bundle() -> dict:
    return json.loads(REPLAY_ARTIFACT_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def provenance() -> dict:
    return json.loads(PROVENANCE_ARTIFACT_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def evidence() -> dict:
    return json.loads(EVIDENCE_ARTIFACT_PATH.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Artifact integrity & data invariants
# ---------------------------------------------------------------------------


def test_required_artifacts_exist_and_are_compact() -> None:
    for path in (
        NORMALIZED_CSV_PATH,
        PROVENANCE_ARTIFACT_PATH,
        EDA_ARTIFACT_PATH,
        REPLAY_ARTIFACT_PATH,
        EVIDENCE_ARTIFACT_PATH,
    ):
        assert path.exists(), f"Missing artifact: {path}"
        assert path.stat().st_size > 100
        # Keep checked-in offline artifacts lightweight (< 5 MB each).
        assert path.stat().st_size < 5 * 1024 * 1024, f"Artifact too large: {path}"
    assert ARTIFACTS_DIR.exists()


def test_normalized_csv_matches_provenance_sha256(provenance: dict) -> None:
    actual_sha = compute_sha256(NORMALIZED_CSV_PATH)
    assert actual_sha == provenance["normalized_subset_sha256"]
    assert provenance["raw_sha256"]
    assert len(provenance["raw_sha256"]) == 64
    assert provenance["raw_row_count"] > 10000


def test_normalized_csv_invariants(normalized_df: pd.DataFrame, provenance: dict) -> None:
    assert normalized_df.duplicated(subset=["jurisdiction", "week_ending_date"]).sum() == 0
    non_null_adm = normalized_df["flu_admissions"].dropna()
    assert (non_null_adm >= 0).all()
    assert set(MODEL_JURISDICTIONS).issubset(set(normalized_df["jurisdiction"].unique()))
    assert provenance["finalized_date_max"] <= provenance["date_max"]
    # Finalized held-out window must have zero blank admissions for all model states.
    eval_slice = normalized_df.loc[
        normalized_df["jurisdiction"].isin(MODEL_JURISDICTIONS)
        & (normalized_df["week_ending_date"] >= HELD_OUT_START)
        & (~normalized_df["is_provisional_right_edge"])
    ]
    assert eval_slice["flu_admissions"].isna().sum() == 0
    assert eval_slice["week_ending_date"].nunique() >= 100


def test_replay_rows_invariants_and_strict_cutoff(replay_bundle: dict, provenance: dict) -> None:
    prov_weeks = set(provenance["provisional_right_edge_weeks"])
    assert len(replay_bundle["groups"]) == len(MODEL_JURISDICTIONS)
    assert replay_bundle["horizons"] == list(HORIZONS)

    for g in replay_bundle["groups"]:
        gid = g["id"]
        entry = replay_bundle["series"][gid]
        ctrl = entry["control"]
        assert ctrl["min"] < ctrl["default"] < ctrl["max"]
        assert ctrl["step"] > 0

        for h in HORIZONS:
            h_entry = entry["horizons"][str(h)]
            rows = h_entry["rows"]
            assert len(rows) >= 100
            dates = [r["date"] for r in rows]
            assert dates == sorted(dates), f"Rows not chronological for {gid} h={h}"
            assert len(dates) == len(set(dates)), f"Duplicate dates for {gid} h={h}"
            assert prov_weeks.isdisjoint(set(dates)), "Provisional week leaked into replay rows"
            assert h_entry["bounds"] == {"start": dates[0], "end": dates[-1]}

            for r in rows:
                t_dt = date.fromisoformat(r["date"])
                i_dt = date.fromisoformat(r["issue_date"])
                assert (t_dt - i_dt) == timedelta(days=7 * h)
                assert r["obs_lag_weeks"] == h
                for field in ("actual", "forecast", "lower", "upper", "baseline"):
                    _assert_finite_number(r[field], f"{gid}.{h}.{r['date']}.{field}")
                assert r["actual"] >= 0
                assert r["baseline"] >= 0
                assert 0 <= r["lower"] <= r["forecast"] <= r["upper"]


# ---------------------------------------------------------------------------
# Strict observation cutoff / leakage tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("horizon", HORIZONS)
def test_feature_builder_has_zero_future_leakage(normalized_df: pd.DataFrame, horizon: int) -> None:
    cutoff = "2025-03-01"
    baseline_sup = build_supervised_frame(normalized_df, horizon)

    # Corrupt EVERY observation strictly after cutoff.
    corrupted = normalized_df.copy()
    future_mask = corrupted["week_ending_date"] > cutoff
    assert future_mask.any()
    for col in ("flu_admissions", "flu_inpatients", "flu_icu_patients", "flu_reporting_pct"):
        corrupted.loc[future_mask, col] = 999999.0

    corrupted_sup = build_supervised_frame(corrupted, horizon)

    # For every row whose issue_date <= cutoff, NO feature column may change!
    keep_cols = ["jurisdiction", "date", "baseline", *FEATURE_COLUMNS]
    lhs = (
        baseline_sup.loc[baseline_sup["issue_date"] <= cutoff, keep_cols]
        .sort_values(["jurisdiction", "date"])
        .reset_index(drop=True)
    )
    rhs = (
        corrupted_sup.loc[corrupted_sup["issue_date"] <= cutoff, keep_cols]
        .sort_values(["jurisdiction", "date"])
        .reset_index(drop=True)
    )
    pd.testing.assert_frame_equal(lhs, rhs)


def test_training_excludes_low_reporting_voluntary_weeks(normalized_df: pd.DataFrame) -> None:
    sup = build_supervised_frame(normalized_df, horizon=1)
    train_rows = sup.loc[sup["is_train_eligible"]]
    assert (train_rows["reporting_coverage"] >= 50.0).all()
    assert (train_rows["lag0_reporting_pct"] >= 50.0).all()


def test_level_control_independent_of_test_data() -> None:
    train_vals = pd.Series(np.linspace(20, 400, 100))
    ctrl = compute_level_control(train_vals)
    assert isinstance(ctrl["min"], int)
    assert isinstance(ctrl["max"], int)
    assert isinstance(ctrl["step"], int)
    assert isinstance(ctrl["default"], int)
    assert ctrl["min"] < ctrl["default"] < ctrl["max"]


# ---------------------------------------------------------------------------
# Summary math & ingestion unit tests
# ---------------------------------------------------------------------------


def test_compute_replay_summary_exact_math() -> None:
    rows = [
        # hit: actual 120 >= 100, forecast 110 >= 100; covered (90 <= 120 <= 120 inclusive!)
        {"actual": 120, "forecast": 110, "lower": 90, "upper": 120, "baseline": 95},
        # miss: actual 150 >= 100, forecast 90 < 100; not covered (upper 140 < 150)
        {"actual": 150, "forecast": 90, "lower": 70, "upper": 140, "baseline": 130},
        # false_alarm: actual 80 < 100, forecast 105 >= 100; covered (lower 80 == actual 80!)
        {"actual": 80, "forecast": 105, "lower": 80, "upper": 130, "baseline": 85},
        # correct_negative: actual 50 < 100, forecast 60 < 100; covered
        {"actual": 50, "forecast": 60, "lower": 40, "upper": 80, "baseline": 60},
    ]
    s = compute_replay_summary(rows, level=100)
    assert s["n"] == 4
    # errors: |10|, |60|, |25|, |10| -> sum 105 -> mae 26.25
    assert s["mae"] == pytest.approx(26.25)
    # baseline errors: |25|, |20|, |5|, |10| -> sum 60 -> mae 15.0
    assert s["baseline_mae"] == pytest.approx(15.0)
    # coverage: 3 / 4 inclusive boundary
    assert s["coverage"] == pytest.approx(0.75)
    assert s["hits"] == 1
    assert s["misses"] == 1
    assert s["false_alarms"] == 1
    assert s["correct_negatives"] == 1
    assert s["hits"] + s["misses"] + s["false_alarms"] + s["correct_negatives"] == s["n"]
    # baseline contingency: row0 miss, row1 hit, row2 CN, row3 CN
    assert s["baseline_hits"] == 1
    assert s["baseline_misses"] == 1
    assert s["baseline_false_alarms"] == 0
    assert s["baseline_correct_negatives"] == 2


def test_compute_replay_summary_rejects_empty() -> None:
    with pytest.raises(ServiceValidationError):
        compute_replay_summary([], level=100)


def test_normalize_records_handles_duplicates_bad_dates_and_negatives() -> None:
    raw = [
        {"weekendingdate": "bad-date", "jurisdiction": "CA", "totalconfflunewadm": "10"},
        {
            "weekendingdate": "2024-03-09T00:00:00.000",
            "jurisdiction": "ca",
            "totalconfflunewadm": "50",
        },
        {
            "weekendingdate": "2024-03-09T00:00:00.000",
            "jurisdiction": "CA",
            "totalconfflunewadm": "55",
        },
        {
            "weekendingdate": "2024-03-16T00:00:00.000",
            "jurisdiction": "CA",
            "totalconfflunewadm": "-3",
        },
    ]
    df, stats = normalize_records(raw)
    assert len(df) == 2
    assert df.loc[df["week_ending_date"] == "2024-03-09", "flu_admissions"].iloc[0] == 55.0
    assert pd.isna(df.loc[df["week_ending_date"] == "2024-03-16", "flu_admissions"].iloc[0])
    reasons = {e["reason"] for e in stats["exclusions"]}
    assert {
        "unparseable_weekendingdate",
        "duplicate_jurisdiction_week",
        "negative_flu_admissions_set_na",
    } == reasons


def test_classify_reporting_regime_boundaries() -> None:
    assert classify_reporting_regime("2022-01-29") == "early_ramp_pre_2022_02"
    assert classify_reporting_regime("2022-02-05") == "mandatory_2022_2024"
    assert classify_reporting_regime("2024-05-04") == "voluntary_transition_2024"
    assert classify_reporting_regime("2024-11-02") == "voluntary_transition_2024"
    assert classify_reporting_regime("2024-11-09") == "mandatory_post_2024_11"


# ---------------------------------------------------------------------------
# FastAPI contract tests
# ---------------------------------------------------------------------------


def test_health_endpoint(client: TestClient) -> None:
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["offline_ready"] is True
    assert body["horizons"] == [1, 2]
    assert body["groups_count"] == len(MODEL_JURISDICTIONS)


def test_meta_endpoint_contract(client: TestClient) -> None:
    r = client.get("/api/v1/meta")
    assert r.status_code == 200
    body = r.json()
    expected_keys = {
        "groups",
        "horizons",
        "default_group",
        "default_horizon",
        "source",
        "source_url",
        "methodology",
        "limitations",
    }
    assert expected_keys.issubset(body.keys())
    assert body["horizons"] == [1, 2]
    assert body["default_group"] == "CA"
    assert body["default_horizon"] == 1
    assert any(g["id"] == "CA" and g["label"] == "California" for g in body["groups"])
    assert body["source_url"].startswith("https://data.cdc.gov/")


def test_replay_default_and_filtered_contract(client: TestClient) -> None:
    full = client.get("/api/v1/replay")
    assert full.status_code == 200
    fb = full.json()
    assert fb["group"] == "CA"
    assert fb["horizon"] == 1
    assert fb["level"] == fb["control"]["default"]
    assert fb["summary"]["n"] == len(fb["rows"])

    # Verify bounds and control remain unchanged when filtering dates.
    start = fb["rows"][10]["date"]
    end = fb["rows"][30]["date"]
    sub = client.get(
        "/api/v1/replay", params={"group": "CA", "horizon": 1, "start": start, "end": end}
    )
    assert sub.status_code == 200
    sb = sub.json()
    assert sb["bounds"] == fb["bounds"]
    assert sb["control"] == fb["control"]
    assert sb["summary"]["n"] == len(sb["rows"]) == 21
    assert sb["rows"][0]["date"] == start
    assert sb["rows"][-1]["date"] == end

    # Verify every numeric summary field is strictly numeric (never strings).
    for key in (
        "n",
        "mae",
        "rmse",
        "baseline_mae",
        "baseline_rmse",
        "coverage",
        "mean_interval_width",
        "hits",
        "misses",
        "false_alarms",
        "correct_negatives",
    ):
        _assert_finite_number(sb["summary"][key], f"summary.{key}")
    assert (
        sb["summary"]["hits"]
        + sb["summary"]["misses"]
        + sb["summary"]["false_alarms"]
        + sb["summary"]["correct_negatives"]
        == sb["summary"]["n"]
    )

    # Verify dynamic level change updates contingency counts properly.
    low_lvl = fb["control"]["min"]
    high_lvl = fb["control"]["max"]
    low_r = client.get(
        "/api/v1/replay", params={"group": "CA", "horizon": 1, "level": low_lvl}
    ).json()
    high_r = client.get(
        "/api/v1/replay", params={"group": "CA", "horizon": 1, "level": high_lvl}
    ).json()
    assert low_r["summary"]["hits"] >= high_r["summary"]["hits"]
    assert low_r["summary"]["correct_negatives"] <= high_r["summary"]["correct_negatives"]


def test_replay_horizon_2_and_multiple_groups(client: TestClient) -> None:
    for group in ("NY", "TX", "FL", "IL"):
        r = client.get("/api/v1/replay", params={"group": group, "horizon": 2})
        assert r.status_code == 200
        body = r.json()
        assert body["group"] == group
        assert body["horizon"] == 2
        assert body["summary"]["n"] == len(body["rows"])
        assert body["summary"]["n"] >= 100


@pytest.mark.parametrize(
    "params",
    [
        {"group": "ZZ"},
        {"horizon": 3},
        {"horizon": 0},
        {"horizon": "abc"},
        {"start": "2025/01/01"},
        {"end": "2025-02-30"},
        {"start": "2025-06-01", "end": "2025-01-01"},
        {"start": "2020-01-01", "end": "2020-02-01"},
        {"group": "CA", "level": -5},
        {"group": "CA", "level": 9999999},
        {"group": "CA", "level": "nan"},
        {"group": "CA", "level": "inf"},
        {"group": "CA", "level": "high"},
    ],
)
def test_replay_rejects_invalid_and_empty_queries(client: TestClient, params: dict) -> None:
    r = client.get("/api/v1/replay", params=params)
    assert 400 <= r.status_code < 500, f"Expected 4xx for {params}, got {r.status_code}: {r.text}"


def test_evidence_endpoint_and_model_comparison(client: TestClient, evidence: dict) -> None:
    r = client.get("/api/v1/evidence")
    assert r.status_code == 200
    body = r.json()
    assert body["dataset_id"] == evidence["dataset_id"] == "ua7e-t2fy"
    assert "provenance" in body
    assert "model_comparison_by_horizon" in body
    assert "overall_evaluation_by_horizon" in body
    assert "observation_cutoff" in body
    assert "eda_highlights" in body
    assert "limitations" in body

    for h in ("1", "2"):
        comp = body["model_comparison_by_horizon"][h]
        assert "persistence" in comp
        primary = body["model_selection"]["primary_model"]
        assert primary in comp
        # Selected primary model should be competitive/verified on real held-out data.
        assert comp[primary]["n"] == comp["persistence"]["n"]
        assert comp[primary]["mae"] < comp["persistence"]["mae"], (
            f"Expected {primary} to beat persistence at horizon {h}, "
            f"got {comp[primary]['mae']} vs {comp['persistence']['mae']}"
        )
