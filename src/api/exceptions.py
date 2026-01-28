"""
API Exceptions
==============
Custom exception classes for domain-specific errors.
"""


class SecondBrainError(Exception):
    """Base exception for all Second Brain errors."""
    pass


class IngestionError(SecondBrainError):
    """Base error for ingestion operations."""
    pass


class QuizError(SecondBrainError):
    """Base error for quiz operations."""
    pass


class CardNotFoundError(QuizError):
    """Flashcard not found."""
    pass


class InvalidRatingError(QuizError):
    """Invalid review rating provided."""
    pass


class StorageError(SecondBrainError):
    """Base error for storage operations."""
    pass
