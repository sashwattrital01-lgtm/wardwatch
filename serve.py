"""Serve the compiled browser client after the analytics routes."""

from pathlib import Path

from fastapi.staticfiles import StaticFiles

from engine.api import app

app.mount(
    "/",
    StaticFiles(directory=Path(__file__).resolve().parent / "web" / "dist", html=True),
    name="web",
)
