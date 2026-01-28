"""
FastAPI Application
===================
Main application setup, middleware, and route registration.
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware

from src.api.routes import ingestion_router, quiz_router
from src.api.models import HealthResponse
from src.api.exceptions import (
    SecondBrainError,
    IngestionError,
    CardNotFoundError,
    InvalidRatingError,
    StorageError,
)
from src.core.dependencies import get_vector_store_repository

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan: startup and shutdown events."""
    logger.info("Starting Second Brain API...")
    get_vector_store_repository().configure_llm()
    logger.info("LLM configured")
    yield
    logger.info("Shutting down Second Brain API...")


app = FastAPI(
    title="Second Brain API",
    description="RAG-powered learning assistant with spaced repetition",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None,      # Disable Swagger UI
    redoc_url=None,     # Disable ReDoc
    openapi_url=None,   # Disable OpenAPI schema
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ==========================================
# CENTRALIZED ERROR HANDLERS
# ==========================================

@app.exception_handler(CardNotFoundError)
async def card_not_found_handler(request: Request, exc: CardNotFoundError):
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(InvalidRatingError)
async def invalid_rating_handler(request: Request, exc: InvalidRatingError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(IngestionError)
async def ingestion_error_handler(request: Request, exc: IngestionError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(StorageError)
async def storage_error_handler(request: Request, exc: StorageError):
    logger.error("Storage error: %s", exc)
    return JSONResponse(status_code=503, content={"detail": "Storage service unavailable"})


@app.exception_handler(SecondBrainError)
async def second_brain_error_handler(request: Request, exc: SecondBrainError):
    logger.error("Domain error: %s", exc)
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(ConnectionError)
async def connection_error_handler(request: Request, exc: ConnectionError):
    logger.error("Connection error: %s", exc)
    return JSONResponse(
        status_code=503,
        content={
            "detail": "Connection error. Please check your database connection and try again.",
            "error": str(exc)
        }
    )


# ==========================================
# ROUTES
# ==========================================

app.include_router(ingestion_router)
app.include_router(quiz_router)


@app.get("/")
async def root():
    """Redirect to Streamlit UI."""
    return RedirectResponse(url="http://localhost:8501")


@app.get("/health")
async def health_check():
    """
    Health check endpoint for monitoring.
    
    Verifies connectivity to:
    - Vector store (PostgreSQL/pgvector)
    - Supabase (flashcards table)
    
    Returns 200 if all services are healthy, 503 if any service is down.
    """
    from src.core.dependencies import get_flashcards_repository
    
    health_status = {
        "status": "healthy",
        "services": {
            "vector_store": "unknown",
            "flashcards_db": "unknown",
        }
    }
    all_healthy = True
    
    try:
        vector_repo = get_vector_store_repository()
        vector_repo.list_documents()
        health_status["services"]["vector_store"] = "connected"
    except Exception as e:
        health_status["services"]["vector_store"] = f"error: {str(e)[:100]}"
        all_healthy = False
        logger.error("Health check - vector store failed: %s", e)
    
    try:
        flashcards_repo = get_flashcards_repository()
        flashcards_repo.get_due_cards(limit=1)
        health_status["services"]["flashcards_db"] = "connected"
    except Exception as e:
        health_status["services"]["flashcards_db"] = f"error: {str(e)[:100]}"
        all_healthy = False
        logger.error("Health check - flashcards DB failed: %s", e)
    
    if not all_healthy:
        health_status["status"] = "unhealthy"
        return JSONResponse(status_code=503, content=health_status)
    
    return health_status
