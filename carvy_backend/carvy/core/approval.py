"""Interactive approval for tool calls that can change user data.

Approval is fail-closed: if no client is connected, the request times out, or
the client sends no decision, the tool call is denied and the model is told the
action was not performed.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from . import events
from .emotion import emotion_metadata

logger = logging.getLogger("carvy.approval")

DEFAULT_TIMEOUT_SECONDS = 60.0
MAX_PREVIEW_CHARS = 280
MAX_PREVIEW_ITEMS = 12
REDACTED = "[redacted]"

_SENSITIVE_KEY_PARTS = (
    "token",
    "password",
    "secret",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "session",
)

SendCallback = Callable[[dict[str, Any]], Awaitable[None]]
RequestHook = Callable[[str, dict[str, Any]], None]
ResultHook = Callable[[str, "ApprovalDecision"], None]


@dataclass(frozen=True)
class ApprovalDecision:
    approved: bool
    request_id: str = ""
    reason: str = ""


class ApprovalManager:
    """Ask the connected client to approve or deny one tool call at a time."""

    def __init__(
        self,
        send: SendCallback | None = None,
        *,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        id_factory: Callable[[], str] | None = None,
        on_request: RequestHook | None = None,
        on_result: ResultHook | None = None,
    ) -> None:
        self._send = send
        self._timeout = max(0.05, float(timeout_seconds))
        self._id_factory = id_factory or (lambda: uuid.uuid4().hex)
        self._pending: dict[str, asyncio.Future[bool]] = {}
        self._on_request = on_request
        self._on_result = on_result

    @property
    def available(self) -> bool:
        return self._send is not None

    @property
    def pending_count(self) -> int:
        return len(self._pending)

    async def request(
        self,
        tool: str,
        arguments: dict[str, Any],
        *,
        source: str = "local",
        summary: str | None = None,
    ) -> ApprovalDecision:
        if self._send is None:
            logger.warning("approval_unavailable tool=%s", tool)
            return ApprovalDecision(False, reason="no approval channel")

        request_id = self._id_factory()
        description = summary or describe_tool(tool, source, arguments)
        payload = {
            "id": request_id,
            "tool": str(tool),
            "source": str(source),
            "summary": description,
            "arguments": preview_arguments(arguments),
            "expiresInSeconds": self._timeout,
            **emotion_metadata(
                waiting_approval=True,
                message=description,
                speech_text="",
            ),
        }

        future: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        decision = ApprovalDecision(False, request_id, "approval timed out")

        try:
            logger.info(
                "approval_requested tool=%s source=%s id=%s", tool, source, request_id
            )
            self._notify(self._on_request, request_id, payload)
            await self._send(events.approval_request(payload))
            try:
                approved = await asyncio.wait_for(future, timeout=self._timeout)
                decision = ApprovalDecision(
                    bool(approved),
                    request_id,
                    "approved" if approved else "user denied",
                )
            except asyncio.TimeoutError:
                decision = ApprovalDecision(False, request_id, "approval timed out")
        finally:
            self._pending.pop(request_id, None)
            if not future.done():
                future.cancel()
            logger.info(
                "approval_resolved tool=%s id=%s approved=%s reason=%s",
                tool,
                request_id,
                decision.approved,
                decision.reason,
            )
            self._notify(self._on_result, request_id, decision)
            await self._safe_send(
                events.approval_result(
                    request_id, decision.approved, decision.reason
                )
            )

        return decision

    def resolve(self, request_id: str, approved: bool) -> bool:
        """Resolve a pending request; returns False if it is already gone."""
        future = self._pending.get(request_id)
        if future is None or future.done():
            return False
        future.set_result(bool(approved))
        return True

    def cancel_all(self, reason: str = "approval cancelled") -> None:
        """Deny every pending request (disconnect/shutdown path)."""
        pending = list(self._pending.items())
        self._pending.clear()
        for _, future in pending:
            if not future.done():
                future.set_result(False)
        if pending:
            logger.info("approval_cancelled count=%d reason=%s", len(pending), reason)

    async def as_callback(self, tool: Any, arguments: dict[str, Any]) -> ApprovalDecision:
        """Adapter for ``ToolRegistry(approval_callback=...)``."""
        return await self.request(
            getattr(tool, "name", str(tool)),
            arguments,
            source=getattr(tool, "source", "local"),
        )

    async def _safe_send(self, payload: dict[str, Any]) -> None:
        if self._send is None:
            return
        try:
            await self._send(payload)
        except Exception:
            logger.debug("approval send failed", exc_info=True)

    @staticmethod
    def _notify(hook: Callable[..., None] | None, *args: Any) -> None:
        if hook is None:
            return
        try:
            hook(*args)
        except Exception:
            logger.debug("approval hook failed", exc_info=True)


def describe_tool(tool: str, source: str, arguments: dict[str, Any]) -> str:
    """Build a short, user-facing explanation of what approval will allow."""
    name = str(tool)
    lower = name.lower()

    if source == "notion" or lower.startswith("api_"):
        if "delete" in lower or "archive" in lower or "trash" in lower:
            return "Notion will delete or archive content in your workspace."
        return "Notion will create or update content in your workspace."

    if name == "chrome_click":
        return "The browser will click an element in your Chrome tab."
    if name == "chrome_type":
        base = "The browser will type into a field in your Chrome tab."
        return base + (" It will submit the form." if arguments.get("submit") else "")
    if name == "chrome_press_key":
        key = arguments.get("key") or "the selected"
        return f"The browser will press the {key} key in your Chrome tab."
    if name == "chrome_close_tab":
        return "The browser will close a Chrome tab."
    if name == "computer_run_routine":
        routine_name = arguments.get("name") or "the selected routine"
        return f"Carvy will run the saved routine '{routine_name}', including its sensitive steps."
    if name == "computer_file_write":
        return "Carvy will write, move, copy, or delete files inside your approved folders."
    if name == "computer_power":
        action = arguments.get("action") or "power"
        return f"Carvy will ask Windows to {action} this computer."
    if name == "computer_lock":
        return "Carvy will lock your Windows workstation."
    if name == "computer_clipboard":
        return "Carvy will read or replace your Windows clipboard text."

    if source == "github":
        return "GitHub will create, update, or delete content in your account."
    if "click" in lower:
        return "The browser will click an element on the page."
    if "type" in lower or "fill" in lower:
        return "The browser will type or fill a field on the page."
    if "press" in lower:
        return "The browser will press a key on the page."
    if "delete" in lower or "remove" in lower:
        return "The tool will delete data."
    if any(word in lower for word in ("create", "update", "patch", "send", "post")):
        return "The tool will create, update, or send data."
    return f"The tool '{name}' can change data."


def preview_arguments(arguments: Any) -> dict[str, Any]:
    """Return a size-bounded, secret-redacted view for the approval prompt."""
    if not isinstance(arguments, dict):
        return {}
    return {
        str(key): _preview_value(str(key), value)
        for key, value in list(arguments.items())[:MAX_PREVIEW_ITEMS]
    }


def _preview_value(key: str, value: Any, depth: int = 0) -> Any:
    if _is_sensitive(key):
        return REDACTED
    if depth >= 4:
        return "[...]"
    if isinstance(value, dict):
        return {
            str(k): _preview_value(str(k), v, depth + 1)
            for k, v in list(value.items())[:MAX_PREVIEW_ITEMS]
        }
    if isinstance(value, (list, tuple)):
        return [
            _preview_value("", item, depth + 1)
            for item in list(value)[:MAX_PREVIEW_ITEMS]
        ]
    if isinstance(value, str):
        if len(value) <= MAX_PREVIEW_CHARS:
            return value
        return value[:MAX_PREVIEW_CHARS] + "..."
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)[:MAX_PREVIEW_CHARS]


def _is_sensitive(key: str) -> bool:
    lowered = key.lower().replace("-", "_")
    return any(part in lowered for part in _SENSITIVE_KEY_PARTS)
