"""Kept for the graphs' imports: every AI call goes through the model gateway (app/ai/gateway.py)."""
from .ai.gateway import SYSTEM, ask, ocr_pdf, set_fake  # noqa: F401
