"""
API Models
==========
Pydantic request/response models for API validation.
"""
from datetime import datetime
from pydantic import BaseModel, Field

from src.core.config import get_settings

_config = get_settings()
MAX_TOPIC_LENGTH = _config.max_topic_length


class QuizRequest(BaseModel):
    """Request model for quiz generation."""
    current_topic: str = Field(..., min_length=1, max_length=MAX_TOPIC_LENGTH)


class ReviewRequest(BaseModel):
    """Request model for card review."""
    card_id: str
    rating: int = Field(..., ge=1, le=4)


class PdfIngestResponse(BaseModel):
    """Response for PDF ingestion (async processing)."""
    status: str = "processing"
    job_id: str
    message: str
    s3_location: str
    filename: str


class ContextSnippet(BaseModel):
    """A snippet of retrieved context from the knowledge base."""
    text: str
    score: float | None = None
    metadata: dict = {}


class QuizResponse(BaseModel):
    """Response for quiz generation."""
    card_id: str | None = None
    topic: str
    ai_response: str | None = None
    retrieved_context: list[ContextSnippet] = []
    warning: str | None = None
    no_content: bool = False


class ReviewResponse(BaseModel):
    """Response for card review."""
    status: str
    message: str
    next_review: datetime


class FSRSState(BaseModel):
    """FSRS algorithm state."""
    interval: float
    ease: float
    repetitions: int


class FlashcardResponse(BaseModel):
    """Response model for a flashcard."""
    id: str
    topic: str
    question: str
    answer: str
    state: FSRSState | None = None
    due_date: datetime
    created_at: datetime | None = None


class CardsResponse(BaseModel):
    """Response for cards listing."""
    cards: list[FlashcardResponse]
    count: int


class HealthResponse(BaseModel):
    """Health check response."""
    status: str
