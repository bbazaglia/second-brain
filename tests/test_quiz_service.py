"""
Unit Tests: Quiz Service
========================
Tests for quiz generation and review functionality.
"""
import pytest
from unittest.mock import Mock, MagicMock
from datetime import datetime

from src.services.quiz import QuizService
from src.api.exceptions import CardNotFoundError, InvalidRatingError


class TestQuizService:
    """Tests for QuizService."""
    
    @pytest.fixture
    def mock_vector_repo(self):
        """Create mock vector store repository."""
        repo = Mock()
        response = Mock()
        response.response = "[STRATEGY]: Deep Dive\n[QUESTION]: How would you...?\n[ANSWER]: You would..."
        repo.query.return_value = response
        return repo
    
    @pytest.fixture
    def mock_flashcards_repo(self):
        """Create mock flashcards repository."""
        repo = Mock()
        repo.create.return_value = {
            "id": "card-123",
            "topic": "Python",
            "question": "Test question",
            "answer": "Test answer",
            "state": None,
            "due_date": datetime.now().isoformat(),
        }
        repo.get_by_id.return_value = {
            "id": "card-123",
            "topic": "Python",
            "question": "Test question",
            "state": {"interval": 1, "ease": 2.5, "repetitions": 0},
            "due_date": datetime.now().isoformat(),
        }
        repo.update.return_value = {"id": "card-123"}
        repo.get_due_cards.return_value = []
        return repo
    
    @pytest.fixture
    def service(self, mock_vector_repo, mock_flashcards_repo):
        """Create QuizService with mocked dependencies."""
        return QuizService(mock_vector_repo, mock_flashcards_repo)
    
    # ==========================================
    # QUIZ GENERATION TESTS
    # ==========================================
    
    def test_generate_quiz_returns_card_id(self, service, mock_flashcards_repo):
        """generate_quiz should return card_id in response."""
        result = service.generate_quiz("Python decorators")
        
        assert "card_id" in result
        assert result["card_id"] == "card-123"
    
    def test_generate_quiz_returns_topic(self, service):
        """generate_quiz should include topic in response."""
        result = service.generate_quiz("Python decorators")
        
        assert result["topic"] == "Python decorators"
    
    def test_generate_quiz_returns_ai_response(self, service):
        """generate_quiz should include AI response."""
        result = service.generate_quiz("Python decorators")
        
        assert "ai_response" in result
        assert "[QUESTION]" in result["ai_response"]
    
    def test_generate_quiz_queries_vector_store(self, service, mock_vector_repo):
        """generate_quiz should query vector store with topic."""
        service.generate_quiz("Python decorators")
        
        mock_vector_repo.query.assert_called_once()
        call_args = mock_vector_repo.query.call_args
        assert call_args[0][0] == "Python decorators"
    
    def test_generate_quiz_creates_flashcard(self, service, mock_flashcards_repo):
        """generate_quiz should create a flashcard."""
        service.generate_quiz("Python decorators")
        
        mock_flashcards_repo.create.assert_called_once()
        call_kwargs = mock_flashcards_repo.create.call_args[1]
        assert call_kwargs["topic"] == "Python decorators"
    
    # ==========================================
    # REVIEW TESTS
    # ==========================================
    
    def test_review_card_returns_success(self, service):
        """review_card should return success status."""
        result = service.review_card("card-123", rating=3)
        
        assert result["status"] == "success"
        assert "next_review" in result
    
    def test_review_card_updates_flashcard(self, service, mock_flashcards_repo):
        """review_card should update flashcard state."""
        service.review_card("card-123", rating=3)
        
        mock_flashcards_repo.update.assert_called_once()
        call_args = mock_flashcards_repo.update.call_args
        assert call_args[0][0] == "card-123"
        assert "state" in call_args[1]
        assert "due_date" in call_args[1]
    
    def test_review_card_not_found_raises_error(self, service, mock_flashcards_repo):
        """review_card should raise CardNotFoundError if card doesn't exist."""
        mock_flashcards_repo.get_by_id.return_value = None
        
        with pytest.raises(CardNotFoundError, match="Card not found"):
            service.review_card("nonexistent-id", rating=3)
    
    def test_review_card_invalid_rating_raises_error(self, service):
        """review_card should raise InvalidRatingError for invalid ratings."""
        with pytest.raises(InvalidRatingError):
            service.review_card("card-123", rating=0)
        
        with pytest.raises(InvalidRatingError):
            service.review_card("card-123", rating=5)
    
    # ==========================================
    # DUE CARDS TESTS
    # ==========================================
    
    def test_get_due_cards_returns_list(self, service, mock_flashcards_repo):
        """get_due_cards should return list of cards."""
        mock_flashcards_repo.get_due_cards.return_value = [
            {"id": "card-1", "topic": "Topic 1"},
            {"id": "card-2", "topic": "Topic 2"},
        ]
        
        result = service.get_due_cards(limit=10)
        
        assert len(result) == 2
    
    def test_get_due_cards_respects_limit(self, service, mock_flashcards_repo):
        """get_due_cards should pass limit to repository."""
        service.get_due_cards(limit=5)
        
        mock_flashcards_repo.get_due_cards.assert_called_once_with(5)
    
    def test_get_due_cards_empty_returns_empty_list(self, service, mock_flashcards_repo):
        """get_due_cards should return empty list when no cards are due."""
        mock_flashcards_repo.get_due_cards.return_value = []
        
        result = service.get_due_cards()
        
        assert result == []
