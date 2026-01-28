"""
Quiz Service
============
Business logic for quiz generation and spaced repetition.
"""
import logging
from typing import Any, TYPE_CHECKING
from datetime import datetime

from llama_index.core import PromptTemplate

from src.services.scheduler import FSRS
from src.api.exceptions import CardNotFoundError, InvalidRatingError
from src.core.config import get_settings

if TYPE_CHECKING:
    from src.repositories.vector_store import VectorStoreRepository
    from src.repositories.flashcards import FlashcardsRepository

logger = logging.getLogger(__name__)

QUIZ_PROMPT = PromptTemplate("""
<role>
You are an uncompromising "Active Recall Engine." Your goal is to strengthen the user's long-term retention.
</role>

<input_data>
1. USER_TOPIC (What the user is studying right now):
---------------------
{query_str}
---------------------

2. KNOWLEDGE_BASE (Related notes retrieved from the user's brain):
---------------------
{context_str} 
---------------------
</input_data>

<instructions>
Step 1: **Analyze Connections.**
   - Does the 'KNOWLEDGE_BASE' contain specific details related to 'USER_TOPIC'?
   - If 'KNOWLEDGE_BASE' is empty or irrelevant, ignore it and focus only on the topic.

Step 2: **Formulate Question.**
   - Create a scenario-based question that tests understanding.
   - If there is a connection, ask the user to synthesize both concepts.
   - If no connection, drill deep into the 'USER_TOPIC' alone.

Step 3: **Refine Output.**
   - **Constraint:** NO "What is..." questions.
   - **Constraint:** NO meta-references. Never say "in the background context", "as seen in the provided text", or "according to the database."
   - **Constraint:** Speak naturally, as if you already know this information is in the user's head.
</instructions>

<examples>
Bad: "According to the background context, how does X affect Y?"
Good: "Consider the relationship between X and Y. How would a change in X impact the system's stability?"
</examples>

<output_format>
[STRATEGY]: (Briefly explain your pedagogical approach)
[QUESTION]: (The scenario-based question)
[ANSWER]: (The comprehensive answer/insight)
</output_format>
""")


class QuizService:
    """Service for quiz generation and review scheduling."""
    
    def __init__(
        self,
        vector_repo: "VectorStoreRepository",
        flashcards_repo: "FlashcardsRepository",
    ):
        self._vector_repo = vector_repo
        self._flashcards_repo = flashcards_repo
        self._scheduler = FSRS()
        self._config = get_settings()
    
    def generate_quiz(
        self, 
        topic: str, 
        similarity_cutoff: float | None = None,
        use_hybrid: bool | None = None
    ) -> dict[str, Any]:
        """
        Generate a quiz question using RAG with optional hybrid search.
        
        Args:
            topic: The topic to generate a quiz about
            similarity_cutoff: Minimum similarity score for context retrieval 
                             (uses config default if not specified)
            use_hybrid: If True, use hybrid search (vector + full-text).
                       If False, use pure vector search.
        """
        if similarity_cutoff is None:
            similarity_cutoff = self._config.similarity_cutoff
        
        logger.info(
            "Generating quiz for topic: %s (threshold: %s, hybrid: %s)", 
            topic, similarity_cutoff, use_hybrid
        )
        
        should_use_hybrid = use_hybrid if use_hybrid is not None else self._config.use_hybrid_search
        
        if should_use_hybrid:
            return self._generate_with_hybrid_search(topic, similarity_cutoff)
        else:
            return self._generate_with_vector_search(topic, similarity_cutoff)
    
    def _generate_with_hybrid_search(
        self, 
        topic: str, 
        min_score: float
    ) -> dict[str, Any]:
        """
        Generate quiz using hybrid search (vector + full-text).
        
        Hybrid search solves the "spaghetti problem" where pure vector search
        returns semantically similar but keyword-irrelevant results.
        """
        # Get results using hybrid search with config weights
        results = self._vector_repo.hybrid_query(
            query_text=topic,
            top_k=3,  # Get top 3 for context
            semantic_weight=self._config.semantic_weight,
            fulltext_weight=self._config.fulltext_weight,
            min_score=0.0  # We'll filter by similarity below
        )
        
        # Filter results by similarity threshold
        # Hybrid search may return low-similarity results if they have good text match
        filtered_results = [
            r for r in results 
            if r['similarity'] >= min_score or r['text_rank'] > 0.01
        ]
        
        if not filtered_results:
            warning_message = (
                f"⚠️ No content found for '{topic}'. "
                "Hybrid search found no matches above the quality threshold. "
                "Please try: (1) A different topic, (2) Adding documents about this topic."
            )
            logger.warning("Hybrid search: no relevant context for '%s'", topic)
            
            return {
                "topic": topic,
                "warning": warning_message,
                "retrieved_context": [],
                "no_content": True
            }
        
        # Use the best result for context
        best_result = filtered_results[0]
        context_text = best_result['text']
        
        # Build context snippets for response
        context_snippets = []
        for r in filtered_results:
            snippet = r['text'][:500]
            if len(r['text']) > 500:
                snippet += "..."
            
            context_snippets.append({
                "text": snippet,
                "score": r['similarity'],
                "text_rank": r['text_rank'],
                "combined_score": r['combined_score'],
                "metadata": {"filename": r['filename']}
            })
        
        from llama_index.llms.openai import OpenAI
        
        llm = OpenAI(
            model=self._config.llm_model,
            temperature=self._config.llm_temperature
        )
        
        prompt = QUIZ_PROMPT.format(
            query_str=topic,
            context_str=context_text[:2000]
        )
        
        response = llm.complete(prompt)
        ai_response = response.text
        
        card = self._flashcards_repo.create(
            topic=topic,
            question=ai_response,
            due_date=datetime.now()
        )
        
        return {
            "card_id": card["id"],
            "topic": topic,
            "ai_response": ai_response,
            "retrieved_context": context_snippets,
            "no_content": False,
            "search_type": "hybrid"
        }
    
    def _generate_with_vector_search(
        self, 
        topic: str, 
        similarity_cutoff: float
    ) -> dict[str, Any]:
        """Generate quiz using pure vector search (original method)."""
        response = self._vector_repo.query(
            topic, 
            QUIZ_PROMPT, 
            top_k=1, 
            similarity_cutoff=similarity_cutoff
        )
        
        # Extract retrieved context from source nodes
        context_snippets = []
        
        for node in response.source_nodes:
            snippet = node.node.text[:500]
            if len(node.node.text) > 500:
                snippet += "..."
            
            score = round(node.score, 3) if node.score else None
            
            context_snippets.append({
                "text": snippet,
                "score": score,
                "metadata": node.node.metadata or {}
            })
        
        has_relevant_context = len(context_snippets) > 0
        
        if not has_relevant_context:
            warning_message = (
                f"⚠️ No content found above similarity threshold ({similarity_cutoff}) for '{topic}'. "
                "Your knowledge base doesn't contain relevant information about this topic. "
                "Please try: (1) A different topic, (2) Adding documents about this topic, "
                "or (3) Lowering SIMILARITY_CUTOFF in .env for looser matching."
            )
            logger.warning("No relevant context for topic '%s' (threshold: %.2f)", topic, similarity_cutoff)
            
            return {
                "topic": topic,
                "warning": warning_message,
                "retrieved_context": [],
                "no_content": True
            }
        
        card = self._flashcards_repo.create(
            topic=topic,
            question=response.response,
            due_date=datetime.now()
        )
        
        return {
            "card_id": card["id"],
            "topic": topic,
            "ai_response": response.response,
            "retrieved_context": context_snippets,
            "no_content": False,
            "search_type": "vector"
        }
    
    def review_card(self, card_id: str, rating: int) -> dict[str, Any]:
        """
        Process card review and schedule next review.
        
        Args:
            card_id: The flashcard ID
            rating: 1=Again, 2=Hard, 3=Good, 4=Easy
            
        Raises:
            CardNotFoundError: If card doesn't exist
            InvalidRatingError: If rating is not 1-4
        """
        if not 1 <= rating <= 4:
            raise InvalidRatingError(f"Rating must be 1-4, got: {rating}")
        
        logger.info("Reviewing card %s with rating %d", card_id, rating)
        
        card = self._flashcards_repo.get_by_id(card_id)
        if not card:
            raise CardNotFoundError(f"Card not found: {card_id}")
        
        new_state, next_due_date = self._scheduler.schedule(card['state'], rating)
        
        self._flashcards_repo.update(
            card_id,
            state=new_state,
            due_date=next_due_date
        )
        
        return {
            "status": "success",
            "message": "Card rescheduled",
            "next_review": next_due_date
        }
    
    def get_due_cards(self, limit: int = 10) -> list[dict[str, Any]]:
        """Get cards that are due for review."""
        return self._flashcards_repo.get_due_cards(limit)
