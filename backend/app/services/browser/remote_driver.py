"""Driver that delegates browser actions to an isolated worker over HTTP.

The worker runs the real Playwright browser inside its own isolated
environment; the Flask API never launches a browser itself when a worker is
configured. This keeps the security boundary (container, non-root user,
resource limits, restricted network) outside the API process.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

import requests

from app.services.browser.driver import (
    BrowserActionUnsupported,
    BrowserCapabilities,
    BrowserDriver,
    PageSnapshot,
)
from app.services.browser_service import BrowserError

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 120
_SNAPSHOT_FIELDS = (
    "url",
    "title",
    "text",
    "tables",
    "links",
    "forms",
    "accessibility",
    "screenshot",
    "driver",
)


def _snapshot(data: Dict[str, Any]) -> PageSnapshot:
    values = {
        key: data.get(key)
        for key in _SNAPSHOT_FIELDS
        if key in data
    }
    values["driver"] = "remote"
    return PageSnapshot(**values)


def _snapshot_from(outcome: Dict[str, Any]) -> PageSnapshot:
    if isinstance(outcome, dict) and isinstance(
        outcome.get("snapshot"), dict
    ):
        return _snapshot(outcome["snapshot"])
    return _snapshot(outcome if isinstance(outcome, dict) else {})


class RemoteBrowserDriver(BrowserDriver):
    name = "remote"
    supports_interaction = True

    def __init__(
        self,
        base_url: str,
        *,
        token: Optional[str] = None,
        timeout: int = DEFAULT_TIMEOUT,
        user_id: Optional[int] = None,
    ):
        self.base_url = str(base_url or "").rstrip("/")
        if not self.base_url:
            raise BrowserError("A browser worker URL is required.")
        self.token = token
        self.timeout = max(1, int(timeout))
        self.user_id = user_id
        self.session_id: Optional[str] = None

    @property
    def capabilities(self) -> BrowserCapabilities:
        return BrowserCapabilities(
            name=self.name,
            interactive=True,
            javascript=True,
            screenshots=True,
            downloads=True,
            channels=("remote_worker",),
        )

    def _headers(self) -> Dict[str, str]:
        return (
            {"Authorization": f"Bearer {self.token}"}
            if self.token
            else {}
        )

    def _ensure_session(self) -> str:
        if self.session_id:
            return self.session_id

        try:
            response = requests.post(
                f"{self.base_url}/sessions",
                json={"user_id": self.user_id},
                headers=self._headers(),
                timeout=self.timeout,
            )
        except requests.RequestException as error:
            raise BrowserError(
                "The browser worker is unavailable."
            ) from error

        if response.status_code >= 400:
            raise BrowserError("The browser worker is unavailable.")

        session_id = (response.json() or {}).get("session_id")
        if not session_id:
            raise BrowserError("The browser worker returned no session.")
        self.session_id = session_id
        return session_id

    def _action(
        self, action: str, arguments: Dict[str, Any]
    ) -> Dict[str, Any]:
        session_id = self._ensure_session()

        try:
            response = requests.post(
                f"{self.base_url}/sessions/{session_id}/actions",
                json={"action": action, "arguments": arguments},
                headers=self._headers(),
                timeout=self.timeout,
            )
        except requests.RequestException as error:
            raise BrowserError(
                "The browser worker is unavailable."
            ) from error

        try:
            body = response.json() or {}
        except ValueError:
            body = {}

        if response.status_code == 409:
            raise BrowserActionUnsupported(
                body.get("error") or "The worker cannot perform this action."
            )
        if response.status_code != 200:
            raise BrowserError(
                body.get("error") or "The browser worker failed."
            )

        return body.get("outcome") or {}

    # ------------------------------------------------------------------
    def open(self, url: str) -> PageSnapshot:
        return _snapshot_from(self._action("navigate", {"url": url}))

    def inspect(self) -> PageSnapshot:
        return _snapshot_from(self._action("inspect", {}))

    def click(self, selector: str) -> PageSnapshot:
        return _snapshot_from(
            self._action("click", {"selector": selector})
        )

    def type_text(
        self, selector: str, text: str, *, submit: bool = False
    ) -> PageSnapshot:
        return _snapshot_from(self._action(
            "type",
            {"selector": selector, "text": text, "submit": submit},
        ))

    def scroll(
        self, direction: str = "down", amount: int = 500
    ) -> Dict[str, Any]:
        return self._action(
            "scroll", {"direction": direction, "amount": amount}
        )

    def screenshot(self) -> Optional[str]:
        outcome = self._action("screenshot", {})
        return outcome.get("screenshot")

    def wait_for(self, selector: str, timeout_ms: int = 5000) -> None:
        self._action(
            "wait", {"selector": selector, "timeout_ms": timeout_ms}
        )

    def download(
        self,
        *,
        user_id: Optional[int] = None,
        selector: Optional[str] = None,
        url: Optional[str] = None,
    ) -> Dict[str, Any]:
        return self._action(
            "download",
            {
                "user_id": user_id,
                "selector": selector,
                "url": url,
            },
        )

    def close(self) -> None:
        if not self.session_id:
            return
        session_id, self.session_id = self.session_id, None
        try:
            requests.delete(
                f"{self.base_url}/sessions/{session_id}",
                headers=self._headers(),
                timeout=min(self.timeout, 15),
            )
        except requests.RequestException:  # pragma: no cover - defensive
            logger.debug("Could not close the worker session", exc_info=True)
