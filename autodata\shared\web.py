"""Session identity & clean filename helpers shared across HTTP blueprints."""

from __future__ import annotations

import uuid

from flask import session


def get_workspace_id() -> str:
    """Return the signed-cookie workspace UUID, initializing one if absent."""
    sid = session.get("sid")
    if not sid:
        sid = str(uuid.uuid4())
        session["sid"] = sid
    return sid
