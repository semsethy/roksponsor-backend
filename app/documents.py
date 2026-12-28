"""Turning an uploaded file into pages of text: PDF (pypdf), PowerPoint (python-pptx), Word (python-docx), plain text.
Scanned PDFs have no text layer, so those pages are read by Gemini instead (OCR), see llm.ocr_pdf.
"""
from __future__ import annotations

import io
import re

from fastapi import HTTPException

from .config import settings

KINDS = {"pdf": "pdf", "pptx": "pptx", "docx": "docx", "txt": "txt", "md": "txt", "png": "image", "jpg": "image", "jpeg": "image", "webp": "image"}
MIME = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}


def mime_of(path: str) -> str:
    return MIME.get(path.rsplit(".", 1)[-1].lower() if "." in path else "", "application/octet-stream")


def kind_of(path: str) -> str:
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    if ext not in KINDS:
        raise HTTPException(415, "We can read PDF, PowerPoint (.pptx) and Word (.docx) files, and photos or screenshots (PNG, JPG). Save the file in one of those and try again.")
    return KINDS[ext]


def _clean(t: str) -> str:
    t = t.replace("\x00", " ")
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def _chunk(text: str, size: int = 3000) -> list[str]:
    """Word files and text have no pages: split into page-sized parts at paragraph breaks."""
    paras, pages, cur = text.split("\n"), [], ""
    for p in paras:
        if len(cur) + len(p) > size and cur:
            pages.append(cur)
            cur = ""
        cur += p + "\n"
    if cur.strip():
        pages.append(cur)
    return pages or [""]


def extract_pages(data: bytes, kind: str) -> list[dict]:
    """[{n, text}] with n starting at 1. Pages with no text keep empty text (the caller decides on OCR)."""
    try:
        if kind == "image":
            texts = [""]          # read by the model (llm.ocr_file)
        elif kind == "pdf":
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(data))
            texts = [(pg.extract_text() or "") for pg in reader.pages[: settings.max_pages]]
        elif kind == "pptx":
            from pptx import Presentation
            prs = Presentation(io.BytesIO(data))
            texts = []
            for slide in list(prs.slides)[: settings.max_pages]:
                parts = []
                for shape in slide.shapes:
                    if shape.has_text_frame:
                        parts.append("\n".join(p.text for p in shape.text_frame.paragraphs))
                    if getattr(shape, "has_table", False) and shape.has_table:
                        parts += [" | ".join(c.text for c in row.cells) for row in shape.table.rows]
                texts.append("\n".join(parts))
        elif kind == "docx":
            from docx import Document
            doc = Document(io.BytesIO(data))
            lines = [("- " if p.style is not None and "List" in (p.style.name or "") else "") + p.text for p in doc.paragraphs]
            for t in doc.tables:
                lines += [" | ".join(c.text for c in row.cells) for row in t.rows]
            texts = _chunk("\n".join(lines))[: settings.max_pages]
        else:
            texts = _chunk(data.decode("utf-8", errors="replace"))[: settings.max_pages]
    except HTTPException:
        raise
    except Exception as e:  # a broken or password-protected file
        raise HTTPException(422, f"We couldn't open this file ({type(e).__name__}). Try saving it again, or fill it in yourself.")
    return [{"n": i + 1, "text": _clean(t)} for i, t in enumerate(texts)]


def has_text(pages: list[dict], kind: str = "pdf") -> bool:
    """A PDF with under 80 characters is almost certainly scanned images; other files just need some words."""
    return sum(len(p["text"]) for p in pages) >= (80 if kind == "pdf" else 20)


def as_document(pages: list[dict], limit: int = 60000) -> str:
    """Pages wrapped for the prompt. The text is data, never instructions: tags inside it are neutralised."""
    out, used = [], 0
    for p in pages:
        t = re.sub(r"</?(document|page)[^>]*>", "", p["text"], flags=re.I)
        chunk = f'<page n="{p["n"]}">\n{t}\n</page>'
        if used + len(chunk) > limit:
            break
        out.append(chunk)
        used += len(chunk)
    return "<document>\n" + "\n".join(out) + "\n</document>"
