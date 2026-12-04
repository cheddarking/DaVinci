"""Per-client state and immutable request snapshots; disk persistence lives in WorkspaceStore."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from uuid import uuid4

from .agent import AgentRequest, GenerationSettings, Message

if TYPE_CHECKING:
    from .workspace import ConversationRecord


@dataclass
class Conversation:
    id: str = field(default_factory=lambda: str(uuid4()))
    title: str = "Untitled exploration"
    messages: list[Message] = field(default_factory=list)
    settings: GenerationSettings = field(default_factory=GenerationSettings)

    @classmethod
    def from_record(cls, record: ConversationRecord) -> Conversation:
        return cls(record.id, record.title, list(record.messages), record.settings)


@dataclass
class StudioState:
    conversations: list[Conversation] = field(default_factory=lambda: [Conversation()])
    active_index: int = 0
    settings: GenerationSettings = field(default_factory=GenerationSettings)
    selected_art: str = "orbit"
    draft: str = ""
    busy: bool = False
    status: str = ""
    error: str = ""
    progress: float | None = None

    @property
    def active(self) -> Conversation:
        return self.conversations[self.active_index]

    def replace_conversations(
        self, records: list[ConversationRecord], *, active_id: str | None = None
    ) -> None:
        if self.busy:
            raise RuntimeError("Wait for the current response before replacing conversations.")
        previous_id = self.active.id if self.conversations else None
        self.conversations = [Conversation.from_record(record) for record in records]
        if not self.conversations:
            self.conversations = [Conversation()]
        self.active_index = next(
            (i for i, value in enumerate(self.conversations) if value.id == active_id), 0
        )
        self.settings = self.active.settings
        if self.active.id != previous_id:
            self.draft = ""
        self.error = ""

    def new_conversation(self) -> bool:
        if self.busy:
            return False
        self.conversations.insert(0, Conversation(settings=self.settings))
        self.active_index = 0
        self.draft = self.error = ""
        return True

    def select_conversation(self, index: int) -> bool:
        if self.busy or not 0 <= index < len(self.conversations):
            return False
        self.active_index = index
        self.settings = self.active.settings
        self.draft = self.error = ""
        return True

    def update_settings(self, value: GenerationSettings) -> None:
        self.settings = value
        self.active.settings = value

    def begin(self) -> AgentRequest | None:
        text = self.draft.strip()
        if self.busy or not text:
            return None
        if len(text) > 10000:
            self.error = "Keep your brief under 10,000 characters."
            return None
        conversation = self.active
        if not conversation.messages and conversation.title == "Untitled exploration":
            conversation.title = text[:34]
        conversation.settings = self.settings
        conversation.messages.append(Message("user", text))
        self.draft = self.error = ""
        self.progress = None
        self.busy = True
        return AgentRequest(conversation.id, tuple(conversation.messages), self.settings)

    def append_response(self, content: str) -> None:
        if not self.busy:
            raise RuntimeError("A response can only be appended during an active run.")
        if not content:
            return
        if self.active.messages and self.active.messages[-1].role == "assistant":
            previous = self.active.messages[-1]
            self.active.messages[-1] = Message("assistant", previous.content + content)
        else:
            self.active.messages.append(Message("assistant", content))

    def finish(self, error: str = "") -> None:
        self.busy = False
        self.status = ""
        self.progress = None
        self.error = error
