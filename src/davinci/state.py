"""Per-window, in-memory state. Refreshing or closing the app clears this session."""

from dataclasses import dataclass, field
from uuid import uuid4

from .agent import AgentRequest, GenerationSettings, Message


@dataclass
class Conversation:
    id: str = field(default_factory=lambda: str(uuid4()))
    title: str = "Untitled exploration"
    messages: list[Message] = field(default_factory=list)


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

    @property
    def active(self) -> Conversation:
        return self.conversations[self.active_index]

    def new_conversation(self) -> bool:
        if self.busy:
            return False
        self.conversations.insert(0, Conversation())
        self.active_index = 0
        self.draft = self.error = ""
        return True

    def select_conversation(self, index: int) -> bool:
        if self.busy or not 0 <= index < len(self.conversations):
            return False
        self.active_index = index
        self.draft = self.error = ""
        return True

    def begin(self) -> AgentRequest | None:
        text = self.draft.strip()
        if self.busy or not text:
            return None
        if len(text) > 10000:
            self.error = "Keep your brief under 10,000 characters."
            return None
        conversation = self.active
        if not conversation.messages:
            conversation.title = text[:34]
        conversation.messages.append(Message("user", text))
        self.draft = self.error = ""
        self.busy = True
        return AgentRequest(conversation.id, tuple(conversation.messages), self.settings)
