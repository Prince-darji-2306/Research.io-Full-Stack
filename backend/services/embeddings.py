import asyncio
import logging
import numpy as np
from functools import lru_cache
from sentence_transformers import CrossEncoder, SentenceTransformer
from core.config import settings

logger = logging.getLogger(__name__)

QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "


@lru_cache(maxsize=1)
def get_embedding_model() -> SentenceTransformer:
    return SentenceTransformer(settings.EMBED_MODEL)


@lru_cache(maxsize=1)
def get_reranker_model() -> CrossEncoder:
    return CrossEncoder(settings.RERANK_MODEL)


def embed_texts_sync(texts: list[str]) -> list[list[float]]:
    """Synchronous batch embedding using the local SentenceTransformer model."""
    if not texts:
        return []

    model = get_embedding_model()
    logger.info(f"Embedding {len(texts)} texts with {settings.EMBED_MODEL}...")
    embeddings = model.encode(
        texts,
        batch_size=settings.EMBED_BATCH_SIZE,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )
    logger.info(f"Finished embedding {len(embeddings)} vectors.")
    return np.asarray(embeddings).tolist()


def embed_query_sync(query: str) -> list[float]:
    """Synchronous single-query embedding with the BGE retrieval instruction."""
    return embed_texts_sync([QUERY_INSTRUCTION + query])[0]


async def embed_texts(texts: list[str]) -> list[list[float]]:
    """
    Async batch embedding using the local SentenceTransformer model.
    Runs the sync model in a thread pool to avoid blocking the event loop.
    Returns list of 384-dim float vectors.
    """
    return await asyncio.to_thread(embed_texts_sync, texts)


async def embed_query(query: str) -> list[float]:
    """Async single-query embedding using the local SentenceTransformer model."""
    return await asyncio.to_thread(embed_query_sync, query)
