"""FastAPI offline replay and evidence service for Wardwatch."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query

from engine.service import (
    HealthResponse,
    MetaResponse,
    ReplayResponse,
    ServiceValidationError,
    WardwatchStore,
)


@lru_cache(maxsize=1)
def get_store() -> WardwatchStore:
    """Load offline artifacts once per process."""
    return WardwatchStore()


def create_app() -> FastAPI:
    application = FastAPI(
        title="Wardwatch API",
        version="0.1.0",
        description=(
            "Offline historical replay API for 1- and 2-week-ahead confirmed influenza "
            "hospital admissions forecasts derived from CDC NHSN (ua7e-t2fy)."
        ),
    )

    @application.get("/health", response_model=HealthResponse, tags=["system"])
    def health(store: WardwatchStore = Depends(get_store)) -> dict[str, Any]:
        return store.health()

    @application.get("/api/v1/meta", response_model=MetaResponse, tags=["replay"])
    def meta(store: WardwatchStore = Depends(get_store)) -> dict[str, Any]:
        return store.meta()

    @application.get("/api/v1/replay", response_model=ReplayResponse, tags=["replay"])
    def replay(
        group: str | None = Query(default=None, description="Jurisdiction ID (e.g. CA, NY, TX)."),
        horizon: int | None = Query(
            default=None, description="Forecast horizon in weeks (1 or 2)."
        ),
        start: str | None = Query(default=None, description="Inclusive start date (YYYY-MM-DD)."),
        end: str | None = Query(default=None, description="Inclusive end date (YYYY-MM-DD)."),
        level: float | None = Query(
            default=None, description="Admissions alert threshold (weekly count)."
        ),
        store: WardwatchStore = Depends(get_store),
    ) -> dict[str, Any]:
        try:
            return store.replay(
                group=group,
                horizon=horizon,
                start=start,
                end=end,
                level=level,
            )
        except ServiceValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.get("/api/v1/evidence", tags=["evidence"])
    def evidence(store: WardwatchStore = Depends(get_store)) -> dict[str, Any]:
        return store.get_evidence()

    return application


app = create_app()
