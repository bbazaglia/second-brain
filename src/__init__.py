"""
Second Brain
============
RAG-powered learning assistant with spaced repetition.

Architecture:
    src/
    ├── api/           # Presentation layer (HTTP endpoints)
    ├── services/      # Business logic layer
    ├── repositories/  # Data access layer
    └── core/          # Shared configuration and constants
"""
from src.api import app

__all__ = ["app"]
