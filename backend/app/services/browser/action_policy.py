"""Action validation and sensitivity classification for browser sessions."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

ALLOWED_ACTIONS = (
    "navigate",
    "inspect",
    "click",
    "type",
    "scroll",
    "screenshot",
    "download",
)

READ_ACTIONS = {"navigate", "inspect", "scroll", "screenshot"}

REQUIRED_ARGUMENTS = {
    "navigate": ("url",),
    "click": ("selector",),
    "type": ("selector", "text"),
}

MAX_TYPED_CHARS = 5000

# Fields whose contents are secrets.
SENSITIVE_FIELD = re.compile(
    r"(password|passwd|pwd|card|cvv|ssn|secret|token|otp|pin)",
    re.IGNORECASE,
)

# Clicking these can change state or trigger external actions.
SENSITIVE_CLICK = re.compile(
    r"(submit|login|log\s*in|sign\s*in|register|pay|purchase|checkout"
    r"|delete|remove|confirm|send|transfer|order|subscribe|unsubscribe)",
    re.IGNORECASE,
)


class BrowserActionError(ValueError):
    """The requested action is invalid."""


class BrowserActionPolicy:
    """Validates actions and decides which ones need human approval."""

    def __init__(
        self,
        *,
        allowed_domains: Optional[List[str]] = None,
        blocked_domains: Optional[List[str]] = None,
    ):
        self.allowed_domains = allowed_domains
        self.blocked_domains = blocked_domains

    def validate_url(self, url: str) -> str:
        from app.services.browser_service import BrowserError, BrowserService

        try:
            validated, _host = BrowserService.validate_url(
                url,
                allowed_domains=self.allowed_domains,
                blocked_domains=self.blocked_domains,
            )
        except BrowserError as error:
            raise BrowserActionError(str(error)) from error
        return validated

    def validate(self, action: str, arguments: Dict[str, Any]) -> None:
        if action not in ALLOWED_ACTIONS:
            raise BrowserActionError(f"Unsupported action: {action}")

        if not isinstance(arguments, dict):
            raise BrowserActionError("Action arguments must be an object.")

        for key in REQUIRED_ARGUMENTS.get(action, ()):
            value = arguments.get(key)
            if not isinstance(value, str) or not value.strip():
                raise BrowserActionError(
                    f"The {action} action requires a non-empty {key}."
                )

        if action == "navigate":
            self.validate_url(arguments["url"])

        if action == "type":
            if len(arguments.get("text") or "") > MAX_TYPED_CHARS:
                raise BrowserActionError("The typed text is too long.")

        if action == "scroll":
            direction = arguments.get("direction", "down")
            if direction not in ("up", "down"):
                raise BrowserActionError(
                    "Scroll direction must be 'up' or 'down'."
                )

        if action == "download":
            url = arguments.get("url")
            selector = arguments.get("selector")
            has_url = isinstance(url, str) and url.strip()
            has_selector = isinstance(selector, str) and selector.strip()
            if not has_url and not has_selector:
                raise BrowserActionError(
                    "The download action requires a url or selector."
                )
            if has_url:
                self.validate_url(url)

    @staticmethod
    def classify(action: str, arguments: Dict[str, Any]) -> str:
        """Return ``read`` or ``sensitive`` (needs approval)."""
        if action in READ_ACTIONS:
            return "read"

        if action == "download":
            return "sensitive"

        if action == "click":
            selector = str(arguments.get("selector") or "")
            return (
                "sensitive"
                if SENSITIVE_CLICK.search(selector)
                else "read"
            )

        if action == "type":
            selector = str(arguments.get("selector") or "")
            return (
                "sensitive"
                if SENSITIVE_FIELD.search(selector)
                else "read"
            )

        return "sensitive"
