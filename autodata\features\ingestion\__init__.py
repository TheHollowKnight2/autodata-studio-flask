"""Public API of the ingestion feature slice."""

from .routes import create_blueprint
from .service import IngestionService

__all__ = ["IngestionService", "create_blueprint"]
