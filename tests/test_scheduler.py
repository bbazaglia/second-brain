"""
Unit Tests: FSRS Scheduler
==========================
Tests for the spaced repetition scheduling algorithm.
"""
import pytest
from datetime import datetime, timedelta

from src.services.scheduler import FSRS


class TestFSRS:
    """Tests for FSRS scheduler."""
    
    @pytest.fixture
    def scheduler(self):
        """Create FSRS instance."""
        return FSRS()
    
    # ==========================================
    # NEW CARD TESTS
    # ==========================================
    
    def test_new_card_initializes_state(self, scheduler):
        """New cards should get default state."""
        new_state, _ = scheduler.schedule(None, rating=3)
        
        assert new_state["interval"] == 2.5  # 1 * 2.5 for Good
        assert new_state["ease"] == 2.5
        assert new_state["repetitions"] == 1
    
    def test_new_card_returns_future_date(self, scheduler):
        """Next review should be in the future."""
        _, next_date = scheduler.schedule(None, rating=3)
        
        assert next_date > datetime.now()
    
    # ==========================================
    # RATING BEHAVIOR TESTS
    # ==========================================
    
    def test_again_resets_interval_to_one(self, scheduler):
        """Rating 1 (Again) should reset interval to 1 day."""
        state = {"interval": 10, "ease": 2.5, "repetitions": 5}
        new_state, _ = scheduler.schedule(state, rating=1)
        
        assert new_state["interval"] == 1
        assert new_state["repetitions"] == 0  # Reset streak
    
    def test_again_decreases_ease(self, scheduler):
        """Rating 1 (Again) should decrease ease factor."""
        state = {"interval": 5, "ease": 2.5, "repetitions": 3}
        new_state, _ = scheduler.schedule(state, rating=1)
        
        assert new_state["ease"] == 2.3  # 2.5 - 0.2
    
    def test_hard_increases_interval_slowly(self, scheduler):
        """Rating 2 (Hard) should increase interval by 1.2x."""
        state = {"interval": 10, "ease": 2.5, "repetitions": 3}
        new_state, _ = scheduler.schedule(state, rating=2)
        
        assert new_state["interval"] == 12  # 10 * 1.2
        assert new_state["repetitions"] == 4
    
    def test_hard_decreases_ease(self, scheduler):
        """Rating 2 (Hard) should decrease ease by 0.15."""
        state = {"interval": 5, "ease": 2.5, "repetitions": 2}
        new_state, _ = scheduler.schedule(state, rating=2)
        
        assert new_state["ease"] == 2.35  # 2.5 - 0.15
    
    def test_good_doubles_interval(self, scheduler):
        """Rating 3 (Good) should multiply interval by 2.5."""
        state = {"interval": 4, "ease": 2.5, "repetitions": 2}
        new_state, _ = scheduler.schedule(state, rating=3)
        
        assert new_state["interval"] == 10  # 4 * 2.5
        assert new_state["ease"] == 2.5  # Unchanged
        assert new_state["repetitions"] == 3
    
    def test_easy_uses_ease_multiplier(self, scheduler):
        """Rating 4 (Easy) should use ease factor in calculation."""
        state = {"interval": 4, "ease": 2.5, "repetitions": 2}
        new_state, _ = scheduler.schedule(state, rating=4)
        
        # 4 * 1.3 * 2.5 = 13
        assert new_state["interval"] == 13
        assert new_state["ease"] == 2.65  # 2.5 + 0.15
        assert new_state["repetitions"] == 3
    
    # ==========================================
    # EDGE CASES
    # ==========================================
    
    def test_ease_has_minimum_floor(self, scheduler):
        """Ease should never go below 1.3."""
        state = {"interval": 1, "ease": 1.35, "repetitions": 0}
        new_state, _ = scheduler.schedule(state, rating=1)
        
        # 1.35 - 0.2 = 1.15, but floor is 1.3
        assert new_state["ease"] == 1.3
    
    def test_interval_minimum_is_one_day(self, scheduler):
        """Interval should never be less than 1 day."""
        state = {"interval": 0.5, "ease": 2.5, "repetitions": 1}
        new_state, _ = scheduler.schedule(state, rating=2)
        
        # 0.5 * 1.2 = 0.6, but minimum is 1
        assert new_state["interval"] >= 1
    
    def test_invalid_rating_raises_error(self, scheduler):
        """Invalid ratings should raise ValueError."""
        state = {"interval": 5, "ease": 2.5, "repetitions": 2}
        
        with pytest.raises(ValueError, match="Invalid rating"):
            scheduler.schedule(state, rating=5)
        
        with pytest.raises(ValueError, match="Invalid rating"):
            scheduler.schedule(state, rating=0)
    
    def test_next_date_matches_interval(self, scheduler):
        """Next review date should match calculated interval."""
        state = {"interval": 7, "ease": 2.5, "repetitions": 3}
        new_state, next_date = scheduler.schedule(state, rating=3)
        
        # Good rating: 7 * 2.5 = 17.5 days
        expected_interval = new_state["interval"]
        now = datetime.now()
        
        # Allow 1 second tolerance for test execution time
        expected_date = now + timedelta(days=expected_interval)
        assert abs((next_date - expected_date).total_seconds()) < 1
