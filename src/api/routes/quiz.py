"""
Quiz Routes
===========
Endpoints for quiz generation and spaced repetition review.
"""
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from src.api.models import (
    QuizRequest,
    ReviewRequest,
    QuizResponse,
    ReviewResponse,
    CardsResponse,
    FlashcardResponse,
)
from src.core.dependencies import get_quiz_service
from src.services.quiz import QuizService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Quiz"])

QuizDep = Annotated[QuizService, Depends(get_quiz_service)]


@router.post("/quiz", response_model=QuizResponse)
async def generate_quiz(
    request: QuizRequest,
    service: QuizDep,
) -> QuizResponse:
    """Generate quiz question using RAG and save to flashcards."""
    result = service.generate_quiz(request.current_topic)
    return QuizResponse(**result)


@router.post("/review", response_model=ReviewResponse)
async def review_card(
    payload: ReviewRequest,
    service: QuizDep,
) -> ReviewResponse:
    """Submit review rating (1=Again, 2=Hard, 3=Good, 4=Easy)."""
    result = service.review_card(payload.card_id, payload.rating)
    return ReviewResponse(**result)


@router.get("/cards", response_model=CardsResponse)
async def get_cards(
    service: QuizDep,
    limit: int = Query(default=10, ge=1, le=100, description="Maximum cards to return"),
) -> CardsResponse:
    """Get flashcards ready for review."""
    cards = service.get_due_cards(limit)
    return CardsResponse(
        cards=[FlashcardResponse(**card) for card in cards],
        count=len(cards),
    )
