"""Kept for the graphs' imports: every AI call goes through the model gateway (app/ai/gateway.py)."""
from .ai.gateway import SYSTEM, ask, ask_file, ocr_file, ocr_pdf, set_fake  # noqa: F401
