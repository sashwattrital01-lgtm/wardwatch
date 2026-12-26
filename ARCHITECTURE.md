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
