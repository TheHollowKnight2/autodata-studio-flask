"""Application configuration dataclass."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field


@dataclass(frozen=True)
class AppConfig:
    secret_key: str = field(default_factory=lambda: os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32))
    max_upload_bytes: int = 200 * 1024 * 1024  # 200 MB
    max_undo_snapshots: int = 15
    port: int = field(default_factory=lambda: int(os.environ.get("PORT", 5001)))
    host: str = "0.0.0.0"
    debug: bool = False
