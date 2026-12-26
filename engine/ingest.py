"""CDC NHSN Weekly Hospital Respiratory Data (ua7e-t2fy) ingestion and normalization.

Features:
- Socrata paginated JSON ingestion with timeouts, exponential backoff retries, and atomic writes.
- Local raw cache under data/raw/ (gitignored) with SHA-256 integrity checks.
- Strict schema validation, date normalization, numeric coercion, duplicate detection, and
  explicit exclusions tracking.
- Normalized compact CSV under data/processed/ and provenance manifest under data/artifacts/.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pandas as pd

from engine.config import (
    DATASET_ID,
    DATASET_NAME,
    EARLY_MANDATORY_START,
    JURISDICTION_LABELS,
    MANDATORY_PAUSE_DATE,
    MANDATORY_RESUME_DATE,
    MODEL_JURISDICTIONS,
    NORMALIZED_CSV_PATH,
    PROVENANCE_ARTIFACT_PATH,
    RAW_CACHE_PATH,
    RAW_PROVENANCE_PATH,
    RIGHT_EDGE_COVERAGE_RATIO_MIN,
    SELECTED_COLUMNS,
    SOURCE_API_URL,
    SOURCE_CSV_URL,
    SOURCE_PAGE_URL,
    UNITS,
)

PAGE_SIZE = 5000
REQUEST_TIMEOUT_SEC = 30.0
MAX_RETRIES = 4
RETRY_BACKOFF_SEC = 1.5

NUMERIC_COLUMNS: tuple[str, ...] = (
    "totalconfflunewadm",
    "totalconfflunewadmadult",
    "totalconfflunewadmped",
    "totalconfflunewadmhosprep",
    "totalconfflunewadmperchosprep",
    "totalconfflunewadmper100k",
    "totalconffluhosppats",
    "totalconffluicupats",
    "pctconffluinptbeds",
    "pctinptbedsocc",
    "numinptbeds",
    "numinptbedshosprep",
    "numinptbedsperchosprep",
)

RENAMED_COLUMNS: dict[str, str] = {
    "weekendingdate": "week_ending_date",
    "jurisdiction": "jurisdiction",
    "respseason": "resp_season",
    "totalconfflunewadm": "flu_admissions",
    "totalconfflunewadmadult": "flu_admissions_adult",
    "totalconfflunewadmped": "flu_admissions_ped",
    "totalconfflunewadmhosprep": "flu_facilities_reporting",
    "totalconfflunewadmperchosprep": "flu_reporting_pct",
    "totalconfflunewadmper100k": "flu_admissions_per_100k",
    "totalconffluhosppats": "flu_inpatients",
    "totalconffluicupats": "flu_icu_patients",
    "pctconffluinptbeds": "pct_flu_inpatient_beds",
    "pctinptbedsocc": "pct_inpatient_beds_occupied",
    "numinptbeds": "inpatient_beds",
    "numinptbedshosprep": "inpatient_facilities_reporting",
    "numinptbedsperchosprep": "inpatient_reporting_pct",
}


def compute_sha256(path: Path) -> str:
    """Return hex SHA-256 digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, suffix=".part")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.remove(tmp_name)
        raise


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    encoded = (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _atomic_write_bytes(path, encoded)


def _fetch_page(
    client: httpx.Client,
    params: dict[str, Any],
    max_retries: int = MAX_RETRIES,
) -> list[dict[str, Any]]:
    last_err: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            response = client.get(SOURCE_API_URL, params=params, timeout=REQUEST_TIMEOUT_SEC)
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, list):
                raise ValueError(f"Expected JSON list from CDC API, got {type(payload).__name__}")
            return payload
        except (httpx.HTTPError, ValueError) as exc:
            last_err = exc
            if attempt < max_retries:
                time.sleep(RETRY_BACKOFF_SEC * (2 ** (attempt - 1)))
    raise RuntimeError(f"Failed to fetch CDC NHSN page after {max_retries} attempts: {last_err}")


def fetch_raw_dataset(
    force: bool = False,
    raw_cache_path: Path = RAW_CACHE_PATH,
    raw_provenance_path: Path = RAW_PROVENANCE_PATH,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch full dataset (selected columns) with caching and SHA-256 verification."""
    if not force and raw_cache_path.exists() and raw_provenance_path.exists():
        meta = json.loads(raw_provenance_path.read_text(encoding="utf-8"))
        actual_sha = compute_sha256(raw_cache_path)
        if actual_sha != meta.get("raw_sha256"):
            raise ValueError(
                f"Cached raw file integrity check failed: expected {meta.get('raw_sha256')}, "
                f"got {actual_sha}"
            )
        records = json.loads(raw_cache_path.read_text(encoding="utf-8"))
        meta["loaded_from_cache"] = True
        return records, meta

    select_clause = ",".join(SELECTED_COLUMNS)
    headers = {"User-Agent": "wardwatch-foundation/0.1 (reproducible public health research)"}
    all_rows: list[dict[str, Any]] = []
    pages_fetched = 0

    with httpx.Client(headers=headers, follow_redirects=True) as client:
        # Query expected count first for completeness check.
        count_rows = _fetch_page(client, {"$select": "count(*) AS cnt"})
        expected_count = int(count_rows[0]["cnt"]) if count_rows else None

        offset = 0
        while True:
            params = {
                "$select": select_clause,
                "$order": "weekendingdate ASC, jurisdiction ASC",
                "$limit": PAGE_SIZE,
                "$offset": offset,
            }
            page = _fetch_page(client, params)
            if not page:
                break
            all_rows.extend(page)
            pages_fetched += 1
            if len(page) < PAGE_SIZE:
                break
            offset += PAGE_SIZE

    if expected_count is not None and len(all_rows) != expected_count:
        raise RuntimeError(
            f"Incomplete CDC download: fetched {len(all_rows)} rows, expected {expected_count}"
        )

    raw_bytes = json.dumps(all_rows, sort_keys=True, separators=(",", ":")).encode("utf-8")
    _atomic_write_bytes(raw_cache_path, raw_bytes)
    raw_sha = compute_sha256(raw_cache_path)
    fetched_at = datetime.now(UTC).isoformat()

    query_url = (
        f"{SOURCE_API_URL}?$select={select_clause}&$order=weekendingdate%20ASC,jurisdiction%20ASC"
    )
    meta: dict[str, Any] = {
        "dataset_id": DATASET_ID,
        "dataset_name": DATASET_NAME,
        "source_api_url": SOURCE_API_URL,
        "source_query_url": query_url,
        "source_csv_url": SOURCE_CSV_URL,
        "source_page_url": SOURCE_PAGE_URL,
        "fetched_at_utc": fetched_at,
        "raw_row_count": len(all_rows),
        "expected_row_count": expected_count,
        "pages_fetched": pages_fetched,
        "selected_columns": list(SELECTED_COLUMNS),
        "raw_sha256": raw_sha,
        "raw_size_bytes": len(raw_bytes),
        "loaded_from_cache": False,
    }
    _atomic_write_json(raw_provenance_path, meta)
    return all_rows, meta


def classify_reporting_regime(week_ending_date: str) -> str:
    """Classify NHSN reporting regime by week-ending date."""
    if week_ending_date < EARLY_MANDATORY_START:
        return "early_ramp_pre_2022_02"
    if week_ending_date < MANDATORY_PAUSE_DATE:
        return "mandatory_2022_2024"
    if week_ending_date < MANDATORY_RESUME_DATE:
        return "voluntary_transition_2024"
    return "mandatory_post_2024_11"


def normalize_records(
    raw_rows: list[dict[str, Any]],
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Normalize raw CDC Socrata JSON rows into a validated, sorted DataFrame."""
    if not raw_rows:
        raise ValueError("Cannot normalize empty CDC NHSN payload")

    df = pd.DataFrame(raw_rows)
    missing_cols = [
        c for c in ("weekendingdate", "jurisdiction", "totalconfflunewadm") if c not in df
    ]
    if missing_cols:
        raise ValueError(f"Missing required source columns: {missing_cols}")

    for col in SELECTED_COLUMNS:
        if col not in df.columns:
            df[col] = pd.NA

    df = df[list(SELECTED_COLUMNS)].copy()

    # Standardize ISO YYYY-MM-DD week-ending date.
    parsed_dates = pd.to_datetime(df["weekendingdate"], format="ISO8601", errors="coerce")
    bad_date_count = int(parsed_dates.isna().sum())
    exclusions: list[dict[str, Any]] = []
    if bad_date_count:
        exclusions.append({"reason": "unparseable_weekendingdate", "rows": bad_date_count})
    df = df.loc[parsed_dates.notna()].copy()
    df["weekendingdate"] = parsed_dates.loc[parsed_dates.notna()].dt.strftime("%Y-%m-%d")

    df["jurisdiction"] = df["jurisdiction"].astype(str).str.strip().str.upper()
    df["respseason"] = df["respseason"].fillna("").astype(str).str.strip()

    for col in NUMERIC_COLUMNS:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    # Detect and drop exact duplicate (jurisdiction, weekendingdate) keys, keeping last non-null.
    df = df.sort_values(["jurisdiction", "weekendingdate"])
    dup_mask = df.duplicated(subset=["jurisdiction", "weekendingdate"], keep="last")
    dup_count = int(dup_mask.sum())
    if dup_count:
        exclusions.append({"reason": "duplicate_jurisdiction_week", "rows": dup_count})
        df = df.loc[~dup_mask].copy()

    # Track negative admission counts (unexpected in raw data).
    neg_count = int((df["totalconfflunewadm"].dropna() < 0).sum())
    if neg_count:
        exclusions.append({"reason": "negative_flu_admissions_set_na", "rows": neg_count})
        df.loc[df["totalconfflunewadm"] < 0, "totalconfflunewadm"] = pd.NA

    df = df.rename(columns=RENAMED_COLUMNS)
    df["jurisdiction_name"] = df["jurisdiction"].map(
        lambda code: JURISDICTION_LABELS.get(code, code)
    )
    df["reporting_regime"] = df["week_ending_date"].map(classify_reporting_regime)

    # Flag provisional right-edge weeks for model jurisdictions based on per-state reporting drop
    # relative to each jurisdiction's own trailing 8-week median reporting percentage.
    model_df = (
        df.loc[df["jurisdiction"].isin(MODEL_JURISDICTIONS)]
        .sort_values(["jurisdiction", "week_ending_date"])
        .copy()
    )
    model_df["state_trail_8wk_med"] = model_df.groupby("jurisdiction")[
        "flu_reporting_pct"
    ].transform(lambda s: s.shift(1).rolling(8, min_periods=4).median())
    model_df["state_cov_ratio"] = model_df["flu_reporting_pct"] / model_df[
        "state_trail_8wk_med"
    ].where(model_df["state_trail_8wk_med"] > 0)
    weekly_cov = (
        model_df.groupby("week_ending_date", as_index=False)
        .agg(
            median_state_ratio=("state_cov_ratio", "median"),
            min_state_ratio=("state_cov_ratio", "min"),
        )
        .sort_values("week_ending_date")
    )
    latest_weeks = weekly_cov.tail(4).copy()
    provisional_weeks: list[str] = []
    for _, row in latest_weeks.iterrows():
        med_ratio = row["median_state_ratio"]
        min_ratio = row["min_state_ratio"]
        if (
            pd.isna(med_ratio)
            or med_ratio < RIGHT_EDGE_COVERAGE_RATIO_MIN
            or (pd.notna(min_ratio) and min_ratio < 0.88)
        ):
            provisional_weeks.append(str(row["week_ending_date"]))

    # Also propagate provisional flag backwards from earliest flagged trailing week.
    if provisional_weeks:
        first_prov = min(provisional_weeks)
        all_prov = sorted(
            weekly_cov.loc[weekly_cov["week_ending_date"] >= first_prov, "week_ending_date"]
            .astype(str)
            .tolist()
        )
    else:
        all_prov = []

    df["is_provisional_right_edge"] = df["week_ending_date"].isin(all_prov)

    # Sort deterministically.
    df = df.sort_values(["jurisdiction", "week_ending_date"]).reset_index(drop=True)

    # Track blanks & coverage stats for provenance.
    blank_adm_all = int(df["flu_admissions"].isna().sum())
    blank_adm_model = int(
        df.loc[df["jurisdiction"].isin(MODEL_JURISDICTIONS), "flu_admissions"].isna().sum()
    )
    unknown_codes = sorted(set(df["jurisdiction"].unique()) - set(JURISDICTION_LABELS.keys()))

    stats: dict[str, Any] = {
        "normalized_row_count": len(df),
        "jurisdiction_count": int(df["jurisdiction"].nunique()),
        "jurisdictions_present": sorted(df["jurisdiction"].unique().tolist()),
        "unknown_jurisdiction_codes": unknown_codes,
        "date_min": str(df["week_ending_date"].min()),
        "date_max": str(df["week_ending_date"].max()),
        "unique_weeks": int(df["week_ending_date"].nunique()),
        "blank_flu_admissions_all": blank_adm_all,
        "blank_flu_admissions_model_jurisdictions": blank_adm_model,
        "provisional_right_edge_weeks": all_prov,
        "finalized_date_max": (
            str(df.loc[~df["is_provisional_right_edge"], "week_ending_date"].max())
            if (~df["is_provisional_right_edge"]).any()
            else str(df["week_ending_date"].max())
        ),
        "exclusions": exclusions,
    }
    return df, stats


def write_normalized_outputs(
    df: pd.DataFrame,
    fetch_meta: dict[str, Any],
    norm_stats: dict[str, Any],
    csv_path: Path = NORMALIZED_CSV_PATH,
    provenance_path: Path = PROVENANCE_ARTIFACT_PATH,
) -> dict[str, Any]:
    """Write normalized CSV (all jurisdictions kept compact) and provenance artifact."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    # Keep checked-in CSV compact by storing only the model jurisdictions + USA national reference.
    keep_codes = sorted(set(MODEL_JURISDICTIONS) | {"USA"})
    subset = df.loc[df["jurisdiction"].isin(keep_codes)].copy()

    csv_bytes = subset.to_csv(index=False, lineterminator="\n").encode("utf-8")
    _atomic_write_bytes(csv_path, csv_bytes)
    csv_sha = compute_sha256(csv_path)

    # Also record full-dataset summary without bloating the checked-in CSV.
    excluded_jurisdictions = sorted(set(norm_stats["jurisdictions_present"]) - set(keep_codes))
    provenance: dict[str, Any] = {
        "dataset_id": fetch_meta["dataset_id"],
        "dataset_name": fetch_meta["dataset_name"],
        "source_api_url": fetch_meta["source_api_url"],
        "source_query_url": fetch_meta["source_query_url"],
        "source_csv_url": fetch_meta["source_csv_url"],
        "source_page_url": fetch_meta["source_page_url"],
        "fetched_at_utc": fetch_meta["fetched_at_utc"],
        "units": UNITS,
        "series_type": "revised_archival_series",
        "series_note": (
            "CDC NHSN ua7e-t2fy reports revised historical weekly counts rather than frozen "
            "as-reported vintages. Evaluation enforces strict cutoff dates (issue_date = "
            "target_week - horizon weeks) on the revised series; real-time backfill revision "
            "error is not directly observable in this snapshot."
        ),
        "raw_row_count": fetch_meta["raw_row_count"],
        "raw_sha256": fetch_meta["raw_sha256"],
        "raw_size_bytes": fetch_meta["raw_size_bytes"],
        "selected_columns": fetch_meta["selected_columns"],
        "normalized_all_row_count": norm_stats["normalized_row_count"],
        "normalized_subset_row_count": len(subset),
        "normalized_subset_path": str(csv_path.relative_to(csv_path.parent.parent.parent)).replace(
            "\\", "/"
        ),
        "normalized_subset_sha256": csv_sha,
        "normalized_subset_size_bytes": len(csv_bytes),
        "date_min": norm_stats["date_min"],
        "date_max": norm_stats["date_max"],
        "finalized_date_max": norm_stats["finalized_date_max"],
        "unique_weeks": norm_stats["unique_weeks"],
        "provisional_right_edge_weeks": norm_stats["provisional_right_edge_weeks"],
        "provisional_rule": (
            "Trailing weeks where the median across model jurisdictions of "
            "(reporting_pct / jurisdiction_prior_8wk_median_reporting_pct) drops below "
            f"{RIGHT_EDGE_COVERAGE_RATIO_MIN:.2f} or any model jurisdiction drops below 0.88."
        ),
        "jurisdictions_total_in_source": norm_stats["jurisdiction_count"],
        "jurisdictions_retained": keep_codes,
        "model_jurisdictions": list(MODEL_JURISDICTIONS),
        "jurisdictions_excluded_from_compact_csv": excluded_jurisdictions,
        "unknown_jurisdiction_codes": norm_stats["unknown_jurisdiction_codes"],
        "blank_flu_admissions_all_source": norm_stats["blank_flu_admissions_all"],
        "blank_flu_admissions_model_jurisdictions": norm_stats[
            "blank_flu_admissions_model_jurisdictions"
        ],
        "exclusions": norm_stats["exclusions"],
        "reporting_regimes": {
            "early_ramp_pre_2022_02": (
                f"< {EARLY_MANDATORY_START} "
                "(early NHSN flu reporting ramp; sparse in several states)"
            ),
            "mandatory_2022_2024": (
                f"{EARLY_MANDATORY_START} to before {MANDATORY_PAUSE_DATE} "
                "(mandatory HHS/NHSN influenza admissions reporting)"
            ),
            "voluntary_transition_2024": (
                f"{MANDATORY_PAUSE_DATE} to before {MANDATORY_RESUME_DATE} "
                "(voluntary interim NHSN reporting pause/transition)"
            ),
            "mandatory_post_2024_11": (
                f">= {MANDATORY_RESUME_DATE} (renewed mandatory CMS/NHSN reporting)"
            ),
        },
    }
    _atomic_write_json(provenance_path, provenance)
    return provenance


def run_ingestion(force: bool = False) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Run full ingestion -> normalization -> provenance pipeline."""
    raw_rows, fetch_meta = fetch_raw_dataset(force=force)
    df, norm_stats = normalize_records(raw_rows)
    provenance = write_normalized_outputs(df, fetch_meta, norm_stats)
    return df, provenance


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Ingest and normalize CDC NHSN influenza admissions."
    )
    parser.add_argument(
        "--force", action="store_true", help="Re-download ignoring local raw cache."
    )
    args = parser.parse_args()
    _, provenance = run_ingestion(force=args.force)
    print(
        json.dumps(
            {
                "status": "ok",
                "raw_row_count": provenance["raw_row_count"],
                "normalized_subset_row_count": provenance["normalized_subset_row_count"],
                "date_min": provenance["date_min"],
                "date_max": provenance["date_max"],
                "finalized_date_max": provenance["finalized_date_max"],
                "provisional_right_edge_weeks": provenance["provisional_right_edge_weeks"],
                "raw_sha256": provenance["raw_sha256"],
                "normalized_subset_sha256": provenance["normalized_subset_sha256"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
