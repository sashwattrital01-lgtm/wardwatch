"""Central configuration, constants, and jurisdiction metadata for Wardwatch."""

from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
ARTIFACTS_DIR = DATA_DIR / "artifacts"

RAW_CACHE_PATH = RAW_DIR / "nhsn_ua7e_t2fy_raw.json"
RAW_PROVENANCE_PATH = RAW_DIR / "fetch_provenance.json"
NORMALIZED_CSV_PATH = PROCESSED_DIR / "nhsn_flu_weekly.csv"

PROVENANCE_ARTIFACT_PATH = ARTIFACTS_DIR / "provenance.json"
EDA_ARTIFACT_PATH = ARTIFACTS_DIR / "eda_summary.json"
REPLAY_ARTIFACT_PATH = ARTIFACTS_DIR / "replay_bundle.json"
EVIDENCE_ARTIFACT_PATH = ARTIFACTS_DIR / "evidence.json"

DATASET_ID = "ua7e-t2fy"
DATASET_NAME = "CDC NHSN Weekly Hospital Respiratory Data (HRD) Metrics by Jurisdiction"
SOURCE_API_URL = "https://data.cdc.gov/resource/ua7e-t2fy.json"
SOURCE_CSV_URL = "https://data.cdc.gov/api/views/ua7e-t2fy/rows.csv?accessType=DOWNLOAD"
SOURCE_PAGE_URL = "https://data.cdc.gov/Public-Health-Surveillance/Weekly-Hospital-Respiratory-Data-HRD-Metrics-by-Ju/ua7e-t2fy"
UNITS = "weekly confirmed influenza hospital admissions (count)"

# Minimal set of columns required from Socrata endpoint (keeps payload compact and auditable).
SELECTED_COLUMNS: tuple[str, ...] = (
    "weekendingdate",
    "jurisdiction",
    "respseason",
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

# Full jurisdiction label mapping (50 states + DC + PR + territories + national aggregate).
JURISDICTION_LABELS: dict[str, str] = {
    "USA": "United States",
    "AL": "Alabama",
    "AK": "Alaska",
    "AZ": "Arizona",
    "AR": "Arkansas",
    "CA": "California",
    "CO": "Colorado",
    "CT": "Connecticut",
    "DE": "Delaware",
    "DC": "District of Columbia",
    "FL": "Florida",
    "GA": "Georgia",
    "HI": "Hawaii",
    "ID": "Idaho",
    "IL": "Illinois",
    "IN": "Indiana",
    "IA": "Iowa",
    "KS": "Kansas",
    "KY": "Kentucky",
    "LA": "Louisiana",
    "ME": "Maine",
    "MD": "Maryland",
    "MA": "Massachusetts",
    "MI": "Michigan",
    "MN": "Minnesota",
    "MS": "Mississippi",
    "MO": "Missouri",
    "MT": "Montana",
    "NE": "Nebraska",
    "NV": "Nevada",
    "NH": "New Hampshire",
    "NJ": "New Jersey",
    "NM": "New Mexico",
    "NY": "New York",
    "NC": "North Carolina",
    "ND": "North Dakota",
    "OH": "Ohio",
    "OK": "Oklahoma",
    "OR": "Oregon",
    "PA": "Pennsylvania",
    "PR": "Puerto Rico",
    "RI": "Rhode Island",
    "SC": "South Carolina",
    "SD": "South Dakota",
    "TN": "Tennessee",
    "TX": "Texas",
    "UT": "Utah",
    "VT": "Vermont",
    "VA": "Virginia",
    "WA": "Washington",
    "WV": "West Virginia",
    "WI": "Wisconsin",
    "WY": "Wyoming",
    "AS": "American Samoa",
    "GU": "Guam",
    "MP": "Northern Mariana Islands",
    "VI": "U.S. Virgin Islands",
}

# Target regional jurisdictions for replay/modeling (major US states across regions + national USA).
# Note: All jurisdictions present in CDC data are ingested and checked in EDA;
# replay models focus on high-volume, consistently reported jurisdictions.
MODEL_JURISDICTIONS: tuple[str, ...] = (
    "CA",
    "NY",
    "TX",
    "FL",
    "IL",
    "PA",
    "OH",
    "GA",
    "NC",
    "MI",
    "WA",
    "MA",
)

DEFAULT_GROUP = "CA"
HORIZONS: tuple[int, ...] = (1, 2)
DEFAULT_HORIZON = 1

# Reporting regime transition milestones documented by CDC NHSN.
EARLY_MANDATORY_START = "2022-02-05"
MANDATORY_PAUSE_DATE = "2024-05-04"
MANDATORY_RESUME_DATE = "2024-11-09"

# Two full held-out respiratory seasons (2024-2025 mandatory window and 2025-2026),
# plus the finalized start of 2026-2027.
HELD_OUT_START = "2024-11-09"

# Right-edge provisional cutoff: trailing weeks whose median reporting coverage ratio
# (relative to the prior 8-week median across model jurisdictions) drops below 0.95
# are excluded from evaluation as unfinalized provisional reports.
RIGHT_EDGE_COVERAGE_RATIO_MIN = 0.95

# Central nominal interval coverage (10th to 90th percentile -> 80% interval).
INTERVAL_ALPHA = 0.20

# Minimum training history (weeks) before generating walk-forward forecasts.
MIN_TRAIN_WEEKS = 52
# Random seed for any deterministic numerical routines.
SEED = 20261226
