"""Public API of the profiling feature slice."""

from .routes import create_blueprint
from .service import ProfilingService

__all__ = ["ProfilingService", "create_blueprint"]
