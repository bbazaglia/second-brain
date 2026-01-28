"""
Repositories Module
===================
Data access layer - handles all external data storage operations.
"""
from src.repositories.vector_store import VectorStoreRepository
from src.repositories.flashcards import FlashcardsRepository
from src.repositories.s3 import S3Repository
from src.repositories.document_status import DocumentStatusRepository

__all__ = [
    "VectorStoreRepository",
    "FlashcardsRepository",
    "S3Repository",
    "DocumentStatusRepository",
]
