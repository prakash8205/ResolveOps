"""Embeddings client for the course bge-small endpoint (batching, retries, disk cache)."""
from resolveops.embeddings.client import EmbeddingCache, EmbeddingClient, get_embedder

__all__ = ["EmbeddingCache", "EmbeddingClient", "get_embedder"]
