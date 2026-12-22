"""Vercel entry point: Vercel looks for a FastAPI `app` in index.py at the top of the project and imports it from here,
so the backend's package (app/) is imported the normal way."""
from app.main import app  # noqa: F401
