import asyncio
import logging
import os
import re
from typing import Optional

import cloudinary
import cloudinary.uploader
from dotenv import load_dotenv

from core.database import get_pool
from models.paper import update_paper_storage_url

load_dotenv()

logger = logging.getLogger(__name__)


def _sanitize_pdf_filename(filename: str) -> str:
    base = os.path.basename(filename).strip() or "paper.pdf"
    if not base.lower().endswith(".pdf"):
        base += ".pdf"
    stem, ext = os.path.splitext(base)
    clean_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-") or "paper"
    return f"{clean_stem[:100]}{ext.lower()}"


def _upload_to_cloudinary_sync(file_path: str, filename: str) -> Optional[str]:
    """Synchronous function to upload a PDF to Cloudinary as a raw asset."""
    try:
        cloudinary.config(
            cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
            api_key=os.getenv("CLOUDINARY_API_KEY"),
            api_secret=os.getenv("CLOUDINARY_API_SECRET"),
        )

        safe_name = _sanitize_pdf_filename(filename)
        response = cloudinary.uploader.upload(
            file_path,
            resource_type="raw",
            folder="research_io/pdfs",
            public_id=safe_name,
            use_filename=True,
            unique_filename=True,
        )
        secure_url = response.get("secure_url")
        logger.info(f"PDF uploaded to Cloudinary (raw). URL: {secure_url}")
        return secure_url
    except Exception as e:
        logger.error(f"Failed to upload to Cloudinary: {e}")
        return None


async def upload_pdf_to_cloudinary(paper_id: str, file_path: str, filename: str):
    logger.info(f"Starting background upload for paper {paper_id} to Cloudinary...")
    storage_url = await asyncio.to_thread(_upload_to_cloudinary_sync, file_path, filename)

    if storage_url:
        pool = get_pool()
        async with pool.acquire() as conn:
            await update_paper_storage_url(conn, paper_id, storage_url)
            logger.info(f"Updated storage_url for paper {paper_id} in database.")
    else:
        logger.info(f"Skipping database update for paper {paper_id} as storage_url is None.")
