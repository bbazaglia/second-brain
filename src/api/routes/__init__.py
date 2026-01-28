"""
API Routes
==========
HTTP endpoint definitions organized by feature.
"""
from src.api.routes.ingestion import router as ingestion_router
from src.api.routes.quiz import router as quiz_router

__all__ = ["ingestion_router", "quiz_router"]
