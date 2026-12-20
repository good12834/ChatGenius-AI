"""Read contents of a document or file.

Uses security-restricted path access - only files within the private uploads
directory (and, inside an authenticated request, the caller's own upload
directory) are accessible. This prevents exposure of system files and other
users' uploads.
"""

from __future__ import annotations

import os
from pathlib import Path

from app.extensions import ALLOWED_UPLOAD_DIR

MAX_FILE_READ_CHARS = 200_000


def _upload_root() -> Path:
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            configured = current_app.config.get("UPLOAD_FOLDER")
            if configured:
                return Path(configured).resolve()
    except Exception:
        pass
    return Path(ALLOWED_UPLOAD_DIR).resolve()


def _request_user_id():
    """Return the authenticated user's id when called in a request context."""
    try:
        from flask import has_request_context
        from flask_jwt_extended import get_jwt_identity

        if not has_request_context():
            return None
        identity = get_jwt_identity()
        if identity is None:
            return None
        return int(identity)
    except Exception:
        return None


def _resolve_allowed_path(relative_path: str) -> Path:
    root = _upload_root()
    user_id = _request_user_id()
    allowed_root = (root / str(user_id)).resolve() if user_id is not None else root

    cleaned = relative_path.replace("\\", "/").strip()
    if not cleaned or cleaned.startswith("/"):
        raise ValueError("A relative file path is required.")

    relative = Path(cleaned)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Access denied: file outside allowed uploads directory.")

    # Primary: path relative to the user's upload directory (authenticated)
    # or the upload root. Fallback: root-relative path such as "1/file.pdf"
    # which still must resolve inside the user's directory.
    candidates = [(allowed_root / relative).resolve()]
    if user_id is not None:
        candidates.append((root / relative).resolve())

    for candidate in candidates:
        try:
            if not candidate.is_relative_to(allowed_root):
                continue
        except ValueError:
            continue
        if candidate.exists() and candidate.is_file():
            return candidate

    if any(
        candidate.is_relative_to(allowed_root)
        for candidate in candidates
        if candidate.exists()
    ):
        raise FileNotFoundError("Path is a directory, not a file.")

    raise FileNotFoundError("File not found")


def read_file(file_path: str = "", arguments=None):
    """Read a text/document file from the private uploads directory.

    The registry invokes handlers with keyword arguments
    (``read_file(file_path=...)``); accepting ``arguments`` as well keeps
    older direct callers working.

    Returns a dict with ``success``, ``content``, ``path`` and
    ``file_size`` or ``success=False`` with an ``error`` message.
    """
    if isinstance(arguments, dict) and not file_path:
        file_path = arguments.get("file_path", "")

    if not isinstance(file_path, str) or not file_path.strip():
        return {
            "success": False,
            "error": "A file_path argument is required.",
        }

    try:
        requested_path = _resolve_allowed_path(file_path)
    except ValueError as exc:
        return {"success": False, "error": str(exc)}
    except FileNotFoundError as exc:
        return {"success": False, "error": str(exc)}

    try:
        with open(requested_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read(MAX_FILE_READ_CHARS)
        return {
            "success": True,
            "content": content,
            "path": file_path,
            "file_size": requested_path.stat().st_size,
        }
    except Exception:
        try:
            with open(requested_path, "rb") as f:
                content = f.read(MAX_FILE_READ_CHARS).decode(
                    "latin-1", errors="replace"
                )
            return {
                "success": True,
                "content": content,
                "path": file_path,
                "file_size": requested_path.stat().st_size,
                "is_binary": True,
            }
        except Exception as exc:
            return {
                "success": False,
                "error": f"Failed to read file: {exc}",
            }
