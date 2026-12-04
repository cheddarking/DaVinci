"""Provider-neutral assistant interface and deterministic demonstration implementation."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True)
class Message:
    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True)
class GenerationSettings:
    aspect_ratio: Literal["1:1", "4:3", "16:9"] = "1:1"
    style: Literal["Editorial", "Photography", "Illustration"] = "Editorial"


@dataclass(frozen=True)
class AttachmentReference:
    """Opaque attachment metadata; never a filesystem capability."""

    id: str
    name: str
    mime_type: str
    size: int


@dataclass(frozen=True)
class AgentRequest:
    conversation_id: str
    messages: tuple[Message, ...]
    settings: GenerationSettings
    attachments: tuple[AttachmentReference, ...] = ()


@dataclass(frozen=True)
class AgentEvent:
    kind: Literal["status", "text", "complete", "progress", "artifact", "error"]
    content: str = ""
    progress: float | None = None
    artifact_id: str | None = None


class AgentAdapter(Protocol):
    def run(self, request: AgentRequest) -> AsyncIterator[AgentEvent]:
        """Yield events asynchronously; propagate asyncio cancellation to underlying work."""
        ...


class DemoAgent:
    """Deterministic interface demo, not an AI agent."""

    async def run(self, request: AgentRequest) -> AsyncIterator[AgentEvent]:
        yield AgentEvent("status", "Preparing a demo response…")
        await asyncio.sleep(0.6)
        prompt = next((m.content for m in reversed(request.messages) if m.role == "user"), "")
        yield AgentEvent(
            "text",
            f"Your brief has been captured:\n\n“{prompt}”\n\n"
            f"Direction: {request.settings.style.lower()}, "
            f"{request.settings.aspect_ratio} format.\n\n"
            "This is a demo response, not an AI result. "
            "The canvas displays bundled sample artwork; "
            "it does not generate an image from your brief.",
        )
        yield AgentEvent("complete")
