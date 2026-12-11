"""Turn the shared queue into image and PDF-page jobs."""

from __future__ import annotations

import os

from copypro_qt.legacy import ct


def expand(paths, images=True, pdfs=True, other=False):
    jobs = []
    for path in paths:
        ext = os.path.splitext(path)[1].lower()
        if ext == ".pdf" and pdfs:
            try:
                doc = ct.fitz.open(path)
                count = doc.page_count
                detected_by_page = []
                for page in range(count):
                    detected_by_page.append(ct.detect_pdf_bleed_mm(doc[page]))
                doc.close()
            except Exception:
                continue
            for page in range(count):
                detected = detected_by_page[page] if page < len(detected_by_page) else None
                jobs.append({
                    "key": f"{path}#{page}",
                    "path": path,
                    "page": page,
                    "label": f"{os.path.basename(path)} — page {page + 1}",
                    "detected_bleed_mm": detected,
                    "premade_bleed": bool(detected),
                })
        elif ext in ct.IMAGE_EXTS and images:
            jobs.append({
                "key": path, "path": path, "page": None, "label": os.path.basename(path),
                "detected_bleed_mm": None, "premade_bleed": False,
            })
        elif other:
            jobs.append({
                "key": path, "path": path, "page": None, "label": os.path.basename(path),
                "detected_bleed_mm": None, "premade_bleed": False,
            })
    return jobs


def sources_of(jobs):
    """Map job key → (filesystem path, pdf page or None). Supports duplicate keys."""
    return {
        job["key"]: (job["path"], job["page"])
        for job in jobs
        if job.get("path")
    }


def premade_bleed_of(jobs):
    """Map job key → detected per-side bleed dict for premade-bleed PDFs."""
    return {
        job["key"]: job.get("detected_bleed_mm")
        for job in jobs
        if job.get("path") and job.get("premade_bleed") and job.get("detected_bleed_mm")
    }
