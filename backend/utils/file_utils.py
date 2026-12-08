"""
File system utilities shared across routers.
"""
from pathlib import Path
from core.config import settings

MAX_CACHED_PDFS = 25


def pdf_path(paper_id: str) -> Path:
    """Return the local filesystem path for a paper's PDF."""
    return Path(settings.IMAGES_DIR).parent / "pdfs" / f"{paper_id}.pdf"


def prune_pdf_cache(max_files: int = MAX_CACHED_PDFS) -> None:
    """Keep at most `max_files` most recently modified PDFs in local static cache."""
    pdf_dir = Path(settings.IMAGES_DIR).parent / "pdfs"
    if not pdf_dir.exists():
        return
    files = sorted(
        (f for f in pdf_dir.glob("*.pdf") if f.is_file()),
        key=lambda f: f.stat().st_mtime,
        reverse=True,
    )
    for stale in files[max_files:]:
        try:
            stale.unlink()
        except OSError:
            pass


def save_pdf(paper_id: str, pdf_bytes: bytes):
    """Save PDF bytes to the local filesystem and prune stale cache entries."""
    p = pdf_path(paper_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(pdf_bytes)
    prune_pdf_cache()