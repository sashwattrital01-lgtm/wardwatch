"""Offline artifact loading, request validation, and replay aggregation for Wardwatch."""

from __future__ import annotations

import json
import math
import re
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from engine.config import (
    ARTIFACTS_DIR,
    DEFAULT_GROUP,
    DEFAULT_HORIZON,
    EVIDENCE_ARTIFACT_PATH,
    PROVENANCE_ARTIFACT_PATH,
    REPLAY_ARTIFACT_PATH,
    UNITS,
)

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ServiceValidationError(ValueError):
    """Raised when API query parameters are invalid or yield an empty slice."""


class GroupItem(BaseModel):
    id: str
    label: str


class HealthResponse(BaseModel):
    status: str
    service: str
    offline_ready: bool
    dataset_id: str
    finalized_date_max: str
    groups_count: int
    horizons: list[int]


class MetaResponse(BaseModel):
    groups: list[GroupItem]
    horizons: list[int]
    default_group: str
    default_horizon: int
    source: str
    source_url: str
    methodology: str
    limitations: str


class Bounds(BaseModel):
    start: str
    end: str


class LevelControl(BaseModel):
    min: int
    max: int
    step: int
    default: int


class ReplayRow(BaseModel):
    date: str
    issue_date: str
    horizon: int
    actual: float
    forecast: float
    lower: float
    upper: float
    baseline: float
    reporting_coverage: float | None = None
    facilities_reporting: float | None = None
    reporting_regime: str
    season: str
    obs_lag_weeks: int
    in_interval: bool


class ReplaySummary(BaseModel):
    n: int
    mae: float
    rmse: float
    baseline_mae: float
    baseline_rmse: float
    mae_skill: float | None = None
    coverage: float
    mean_interval_width: float
    hits: int
    misses: int
    false_alarms: int
    correct_negatives: int
    baseline_hits: int
    baseline_misses: int
    baseline_false_alarms: int
    baseline_correct_negatives: int
    units: str = Field(default=UNITS)


class ReplayResponse(BaseModel):
    group: str
    horizon: int
    level: float | int
    bounds: Bounds
    control: LevelControl
    rows: list[ReplayRow]
    summary: ReplaySummary


def _parse_iso_date(raw: str, name: str) -> str:
    if not _ISO_DATE_RE.match(raw):
        raise ServiceValidationError(f"Invalid {name} date '{raw}': expected ISO YYYY-MM-DD.")
    try:
        parsed = date.fromisoformat(raw)
    except ValueError as exc:
        raise ServiceValidationError(
            f"Invalid {name} date '{raw}': not a valid calendar date."
        ) from exc
    return parsed.isoformat()


def _finite_float(val: float | int, name: str) -> float:
    f = float(val)
    if not math.isfinite(f):
        raise ServiceValidationError(f"Parameter '{name}' must be a finite number.")
    return f


def compute_replay_summary(rows: list[dict[str, Any]], level: float) -> dict[str, Any]:
    """Compute error, interval coverage, and alert contingency counts for selected rows."""
    n = len(rows)
    if n == 0:
        raise ServiceValidationError("Cannot compute summary over empty row selection.")

    abs_err = 0.0
    sq_err = 0.0
    base_abs_err = 0.0
    base_sq_err = 0.0
    covered = 0
    width_sum = 0.0

    hits = misses = false_alarms = correct_negatives = 0
    b_hits = b_misses = b_false_alarms = b_correct_negatives = 0

    for row in rows:
        actual = float(row["actual"])
        forecast = float(row["forecast"])
        lower = float(row["lower"])
        upper = float(row["upper"])
        baseline = float(row["baseline"])

        err = forecast - actual
        b_err = baseline - actual
        abs_err += abs(err)
        sq_err += err * err
        base_abs_err += abs(b_err)
        base_sq_err += b_err * b_err

        if lower <= actual <= upper:
            covered += 1
        width_sum += upper - lower

        actual_alert = actual >= level
        fcst_alert = forecast >= level
        base_alert = baseline >= level

        if fcst_alert and actual_alert:
            hits += 1
        elif (not fcst_alert) and actual_alert:
            misses += 1
        elif fcst_alert and (not actual_alert):
            false_alarms += 1
        else:
            correct_negatives += 1

        if base_alert and actual_alert:
            b_hits += 1
        elif (not base_alert) and actual_alert:
            b_misses += 1
        elif base_alert and (not actual_alert):
            b_false_alarms += 1
        else:
            b_correct_negatives += 1

    mae = abs_err / n
    rmse = math.sqrt(sq_err / n)
    baseline_mae = base_abs_err / n
    baseline_rmse = math.sqrt(base_sq_err / n)
    mae_skill = round(1.0 - (mae / baseline_mae), 4) if baseline_mae > 0 else None

    return {
        "n": n,
        "mae": round(mae, 2),
        "rmse": round(rmse, 2),
        "baseline_mae": round(baseline_mae, 2),
        "baseline_rmse": round(baseline_rmse, 2),
        "mae_skill": mae_skill,
        "coverage": round(covered / n, 4),
        "mean_interval_width": round(width_sum / n, 2),
        "hits": hits,
        "misses": misses,
        "false_alarms": false_alarms,
        "correct_negatives": correct_negatives,
        "baseline_hits": b_hits,
        "baseline_misses": b_misses,
        "baseline_false_alarms": b_false_alarms,
        "baseline_correct_negatives": b_correct_negatives,
        "units": UNITS,
    }


class WardwatchStore:
    """In-memory read-only store loaded from checked-in offline JSON artifacts."""

    def __init__(self, artifacts_dir: Path = ARTIFACTS_DIR) -> None:
        self.artifacts_dir = artifacts_dir
        self.replay_path = (
            artifacts_dir / "replay_bundle.json"
            if artifacts_dir != ARTIFACTS_DIR
            else REPLAY_ARTIFACT_PATH
        )
        self.evidence_path = (
            artifacts_dir / "evidence.json"
            if artifacts_dir != ARTIFACTS_DIR
            else EVIDENCE_ARTIFACT_PATH
        )
        self.provenance_path = (
            artifacts_dir / "provenance.json"
            if artifacts_dir != ARTIFACTS_DIR
            else PROVENANCE_ARTIFACT_PATH
        )

        self.replay_bundle: dict[str, Any] = self._load_json(self.replay_path)
        self.evidence: dict[str, Any] = self._load_json(self.evidence_path)
        self.provenance: dict[str, Any] = self._load_json(self.provenance_path)

        self.groups: list[dict[str, str]] = self.replay_bundle["groups"]
        self.group_ids: set[str] = {g["id"] for g in self.groups}
        self.horizons: list[int] = [int(h) for h in self.replay_bundle["horizons"]]
        self.default_group: str = str(self.replay_bundle.get("default_group", DEFAULT_GROUP))
        self.default_horizon: int = int(self.replay_bundle.get("default_horizon", DEFAULT_HORIZON))

    @staticmethod
    def _load_json(path: Path) -> dict[str, Any]:
        if not path.exists():
            raise FileNotFoundError(
                f"Required offline artifact not found: {path}. "
                "Run ingestion, EDA, and modeling pipeline first."
            )
        return json.loads(path.read_text(encoding="utf-8"))

    def health(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "wardwatch",
            "offline_ready": True,
            "dataset_id": self.provenance["dataset_id"],
            "finalized_date_max": self.provenance["finalized_date_max"],
            "groups_count": len(self.groups),
            "horizons": self.horizons,
        }

    def meta(self) -> dict[str, Any]:
        return {
            "groups": self.groups,
            "horizons": self.horizons,
            "default_group": self.default_group,
            "default_horizon": self.default_horizon,
            "source": self.replay_bundle["source"],
            "source_url": self.replay_bundle["source_url"],
            "methodology": self.replay_bundle["methodology"],
            "limitations": self.replay_bundle["limitations"],
        }

    def get_evidence(self) -> dict[str, Any]:
        return self.evidence

    def replay(
        self,
        group: str | None = None,
        horizon: int | None = None,
        start: str | None = None,
        end: str | None = None,
        level: float | None = None,
    ) -> dict[str, Any]:
        resolved_group = self.default_group if group is None else group.strip().upper()
        if resolved_group not in self.group_ids:
            allowed = ", ".join(sorted(self.group_ids))
            raise ServiceValidationError(
                f"Unknown group '{group}'. Supported jurisdictions: {allowed}."
            )

        resolved_horizon = self.default_horizon if horizon is None else int(horizon)
        if resolved_horizon not in self.horizons:
            raise ServiceValidationError(
                f"Unsupported horizon '{resolved_horizon}'. Supported horizons: {self.horizons}."
            )

        series_key = str(resolved_horizon)
        group_entry = self.replay_bundle["series"][resolved_group]
        horizon_entry = group_entry["horizons"][series_key]
        bounds = horizon_entry["bounds"]
        control = group_entry["control"]
        all_rows: list[dict[str, Any]] = horizon_entry["rows"]

        if level is None:
            resolved_level: float | int = int(control["default"])
        else:
            lvl_f = _finite_float(level, "level")
            if lvl_f < float(control["min"]) or lvl_f > float(control["max"]):
                raise ServiceValidationError(
                    f"Parameter 'level' ({lvl_f}) is outside allowed range "
                    f"[{control['min']}, {control['max']}] for group '{resolved_group}'."
                )
            resolved_level = int(lvl_f) if lvl_f.is_integer() else round(lvl_f, 2)

        start_iso = _parse_iso_date(start, "start") if start is not None else bounds["start"]
        end_iso = _parse_iso_date(end, "end") if end is not None else bounds["end"]
        if start_iso > end_iso:
            raise ServiceValidationError(
                f"Invalid date range: start ({start_iso}) must be <= end ({end_iso})."
            )

        filtered = [row for row in all_rows if start_iso <= row["date"] <= end_iso]
        if not filtered:
            raise ServiceValidationError(
                f"No observations available for group='{resolved_group}', "
                f"horizon={resolved_horizon}, start='{start_iso}', end='{end_iso}'. "
                f"Available bounds: [{bounds['start']}, {bounds['end']}]."
            )

        summary = compute_replay_summary(filtered, float(resolved_level))
        return {
            "group": resolved_group,
            "horizon": resolved_horizon,
            "level": resolved_level,
            "bounds": {"start": bounds["start"], "end": bounds["end"]},
            "control": {
                "min": int(control["min"]),
                "max": int(control["max"]),
                "step": int(control["step"]),
                "default": int(control["default"]),
            },
            "rows": filtered,
            "summary": summary,
        }
