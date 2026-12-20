"""Compatibility shim for the legacy chat routes import path.

The live unified chat + agent routes are defined in
``app.routes.chat_controller`` and registered from ``app.create_app``.
This module preserves the old ``chat_bp`` import name without duplicating
blueprint endpoints or importing a non-existent agent module.
"""

from app.routes.chat_controller import unified_chat_bp as chat_bp

__all__ = ["chat_bp"]
