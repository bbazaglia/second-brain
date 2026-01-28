"""
FSRS Scheduler
==============
Free Spaced Repetition Scheduler - calculates optimal review intervals.
"""
from datetime import datetime, timedelta


class FSRS:
    """
    FSRS (Free Spaced Repetition Scheduler)
    
    Acts as a 'Personal Trainer' for memory. Takes the current state
    of a memory and the latest rating, then calculates the optimal
    date for the next review.
    """

    def schedule(self, current_state: dict | None, rating: int) -> tuple[dict, datetime]:
        """
        Calculate the next review date and update card state.

        Args:
            current_state: Current card state with 'interval', 'ease', 'repetitions'.
                          None for new cards.
            rating: User's grade (1=Again, 2=Hard, 3=Good, 4=Easy)

        Returns:
            Tuple of (new_state dict, next_review_date)
        """
        # Initialize new cards
        if not current_state:
            current_state = {
                "interval": 1,    # Start with 1-day gap
                "ease": 2.5,      # Standard multiplier (Anki default)
                "repetitions": 0  # Streak is 0
            }
        
        interval = current_state.get("interval", 1)
        ease = current_state.get("ease", 2.5)
        repetitions = current_state.get("repetitions", 0)

        # Calculate new interval based on rating
        if rating == 1:  # Again - forgot
            new_interval = 1
            repetitions = 0
            ease = max(1.3, ease - 0.2)
        
        elif rating == 2:  # Hard - struggled
            new_interval = max(1, interval * 1.2)
            repetitions += 1
            ease = max(1.3, ease - 0.15)
            
        elif rating == 3:  # Good - standard recall
            new_interval = max(1, interval * 2.5)
            repetitions += 1
            # No ease change
            
        elif rating == 4:  # Easy - instant recall
            new_interval = max(1, interval * 1.3 * ease)
            repetitions += 1
            ease += 0.15
        
        else:
            raise ValueError(f"Invalid rating: {rating}. Must be 1-4.")

        new_state = {
            "interval": round(new_interval, 2),
            "ease": round(ease, 2),
            "repetitions": repetitions
        }
        
        next_review_date = datetime.now() + timedelta(days=new_interval)
        
        return new_state, next_review_date
