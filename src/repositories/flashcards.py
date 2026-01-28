"""
Flashcards Repository
=====================
Handles all flashcards table SQL operations.
"""
import logging
from datetime import datetime
from typing import Any
from time import sleep

from supabase import create_client, Client
from httpx import ConnectError, TimeoutException

from src.core.config import get_settings

logger = logging.getLogger(__name__)


class FlashcardsRepository:
    """Repository for flashcards table operations."""
    
    def __init__(self):
        config = get_settings()
        self._client: Client = create_client(config.supabase_url, config.supabase_key)
        self._table = "flashcards"
    
    def create(
        self,
        topic: str,
        question: str,
        answer: str = "Check context for answer",
        state: dict | None = None,
        due_date: datetime | None = None
    ) -> dict[str, Any]:
        """
        Create a new flashcard.
        
        Args:
            topic: The topic being studied
            question: The generated question
            answer: The answer (optional)
            state: FSRS state dict (optional)
            due_date: When the card is due (defaults to now)
            
        Returns:
            The created flashcard record
        """
        if due_date is None:
            due_date = datetime.now()
        
        # Retry logic for connection issues
        max_retries = 3
        for attempt in range(max_retries):
            try:
                response = self._client.table(self._table).insert({
                    "topic": topic,
                    "question": question,
                    "answer": answer,
                    "state": state,
                    "due_date": due_date.isoformat()
                }).execute()
                
                logger.info("Created flashcard for topic: %s", topic)
                return response.data[0]
            except (ConnectError, TimeoutException) as e:
                if attempt < max_retries - 1:
                    wait_time = 2 ** attempt  # Exponential backoff: 1s, 2s, 4s
                    logger.warning(
                        "Connection error creating flashcard (attempt %d/%d): %s. Retrying in %ds...",
                        attempt + 1, max_retries, str(e), wait_time
                    )
                    sleep(wait_time)
                else:
                    logger.error("Failed to create flashcard after %d attempts: %s", max_retries, str(e))
                    raise ConnectionError(
                        f"Could not connect to Supabase after {max_retries} attempts. "
                        "Please check your internet connection and Supabase configuration."
                    ) from e
    
    def get_by_id(self, card_id: str) -> dict[str, Any] | None:
        """
        Get a flashcard by ID.
        
        Args:
            card_id: The flashcard ID
            
        Returns:
            The flashcard record or None if not found
        """
        response = self._client.table(self._table).select("*").eq("id", card_id).execute()
        return response.data[0] if response.data else None
    
    def update(self, card_id: str, **fields) -> dict[str, Any]:
        """
        Update a flashcard.
        
        Args:
            card_id: The flashcard ID
            **fields: Fields to update (state, due_date, etc.)
            
        Returns:
            The updated flashcard record
        """
        # Convert datetime to ISO string if present
        if "due_date" in fields and isinstance(fields["due_date"], datetime):
            fields["due_date"] = fields["due_date"].isoformat()
        
        response = self._client.table(self._table).update(fields).eq("id", card_id).execute()
        logger.info("Updated flashcard: %s", card_id)
        return response.data[0]
    
    def get_due_cards(self, limit: int = 10) -> list[dict[str, Any]]:
        """
        Get flashcards that are due for review.
        
        Args:
            limit: Maximum number of cards to return
            
        Returns:
            List of due flashcard records
        """
        now = datetime.now().isoformat()
        response = (
            self._client.table(self._table)
            .select("*")
            .lte("due_date", now)
            .order("due_date")
            .limit(limit)
            .execute()
        )
        return response.data
