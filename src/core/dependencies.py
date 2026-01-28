"""
Dependency Injection
====================
FastAPI dependencies for services and repositories.
Use @lru_cache for expensive objects (DB connections, clients).
"""
from functools import lru_cache
from typing import Annotated

from fastapi import Depends

from src.core.config import Settings, get_settings


@lru_cache
def get_vector_store_repository():
    from src.repositories.vector_store import VectorStoreRepository
    return VectorStoreRepository()


@lru_cache
def get_s3_repository():
    from src.repositories.s3 import S3Repository
    return S3Repository()


@lru_cache
def get_flashcards_repository():
    from src.repositories.flashcards import FlashcardsRepository
    return FlashcardsRepository()


@lru_cache
def get_document_status_repository():
    from src.repositories.document_status import DocumentStatusRepository
    return DocumentStatusRepository()


def get_ingestion_service(
    config: Annotated[Settings, Depends(get_settings)],
    s3_repo=Depends(get_s3_repository),
    doc_status_repo=Depends(get_document_status_repository),
):
    from src.services.ingestion import IngestionService
    return IngestionService(config, s3_repo, doc_status_repo)


def get_quiz_service(
    vector_repo=Depends(get_vector_store_repository),
    flashcards_repo=Depends(get_flashcards_repository),
):
    from src.services.quiz import QuizService
    return QuizService(vector_repo, flashcards_repo)


SettingsDep = Annotated[Settings, Depends(get_settings)]
