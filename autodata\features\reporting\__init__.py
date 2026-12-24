"""Public API of the reporting feature slice."""

from .routes import create_blueprint
from .service import ReportingService

__all__ = ["ReportingService", "create_blueprint"]
