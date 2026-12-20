"""Browser & Computer Use Agent foundations (Phase 10.1)."""

from app.services.browser.action_policy import (
    BrowserActionError,
    BrowserActionPolicy,
)
from app.services.browser.agent_service import BrowserAgentService
from app.services.browser.driver import (
    BrowserActionUnsupported,
    BrowserDriver,
    HttpBrowserDriver,
    PageSnapshot,
    PlaywrightBrowserDriver,
    create_driver,
)
from app.services.browser.session_manager import (
    BrowserSession,
    BrowserSessionManager,
)

__all__ = [
    "BrowserActionError",
    "BrowserActionPolicy",
    "BrowserActionUnsupported",
    "BrowserAgentService",
    "BrowserDriver",
    "BrowserSession",
    "BrowserSessionManager",
    "HttpBrowserDriver",
    "PageSnapshot",
    "PlaywrightBrowserDriver",
    "create_driver",
]
