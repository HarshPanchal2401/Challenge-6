"""Lightweight verified knowledge base and local retrieval for grounded AI answers."""

from clearair.knowledge.corpus import Document, RetrievedDoc, format_for_prompt, retrieve

__all__ = ["Document", "RetrievedDoc", "format_for_prompt", "retrieve"]
