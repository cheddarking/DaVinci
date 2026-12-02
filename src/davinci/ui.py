"""NiceGUI view layer. Each client gets its own Studio and in-memory state."""

import asyncio
from dataclasses import replace

from nicegui import ui

from .agent import AgentAdapter, DemoAgent, Message
from .art import ARTWORKS, ASSET_DIR, Artwork
from .state import StudioState

STARTERS = (
    ("landscape", "Imagine a surreal landscape"),
    ("category", "Create a product concept"),
    ("auto_awesome", "Explore an abstract composition"),
)


class Studio:
    def __init__(self, adapter: AgentAdapter | None = None) -> None:
        self.state = StudioState()
        self.adapter = adapter if adapter is not None else DemoAgent()
        self.view = "Studio"
        self.task: asyncio.Task | None = None
        self.client = ui.context.client
        self.client.on_disconnect(self.stop)
        ui.add_css((ASSET_DIR / "studio.css").read_text())
        with ui.row().classes("studio-shell no-wrap gap-0"):
            with ui.column().classes("sidebar gap-0"):
                with ui.row().classes("brand items-center no-wrap"):
                    ui.label("dv").classes("brand-mark")
                    with ui.column().classes("gap-0"):
                        ui.label("DaVinci").classes("brand-name")
                        ui.label("A space for ideas").classes("brand-caption")
                ui.button("New exploration", icon="add", on_click=self.new).classes("new-button")
                self.navigation()
                with ui.column().classes("sidebar-footer gap-0"):
                    with ui.row().classes("connection no-wrap items-center"):
                        ui.element("span").classes("status-dot")
                        with ui.column().classes("gap-0"):
                            ui.label("Interface preview")
                            ui.label("No agent connected").classes("muted")
                    ui.button(
                        "Settings", icon="settings", on_click=lambda: self.navigate("Settings")
                    ).props("flat align=left").classes("nav-button")
                    ui.label("DaVinci  /  v0.1").classes("version")
            with ui.column().classes("workspace gap-0"):
                with ui.row().classes("topbar items-center justify-between"):
                    self.breadcrumb = ui.label("Workspace   /   Studio")
                    ui.label("Demo mode").classes("demo-badge")
                self.body()

    @ui.refreshable
    def navigation(self) -> None:
        with ui.column().classes("navigation gap-1"):
            for name, icon in (("Studio", "chat_bubble_outline"), ("Gallery", "collections")):
                ui.button(name, icon=icon, on_click=lambda n=name: self.navigate(n)).props(
                    "flat align=left"
                ).classes("nav-button" + (" nav-active" if self.view == name else ""))
            with ui.row().classes("history-heading justify-between"):
                ui.label("Explorations")
                ui.label("This session").classes("muted")
            for index, conversation in enumerate(self.state.conversations):
                ui.button(
                    conversation.title,
                    icon="chat_bubble_outline",
                    on_click=lambda i=index: self.select_conversation(i),
                ).props("flat align=left").classes(
                    "history-button"
                    + (" history-active" if index == self.state.active_index else "")
                ).set_enabled(not self.state.busy)

    def navigate(self, name: str) -> None:
        self.view = name
        self.breadcrumb.set_text(f"Workspace   /   {name}")
        self.navigation.refresh()
        self.body.refresh()

    def new(self) -> None:
        if self.state.new_conversation():
            self.navigate("Studio")

    def select_conversation(self, index: int) -> None:
        if self.state.select_conversation(index):
            self.navigate("Studio")

    @ui.refreshable
    def body(self) -> None:
        if self.view == "Studio":
            with ui.row().classes("studio-layout gap-0 no-wrap"):
                with ui.column().classes("conversation gap-0"):
                    with ui.row().classes("section-heading justify-between no-wrap"):
                        with ui.column().classes("gap-1"):
                            ui.label("A little curiosity. A new direction.").classes(
                                "section-title"
                            )
                            ui.label("Start with an idea. Give it room to take shape.").classes(
                                "muted"
                            )
                        ui.icon("auto_awesome", size="22px").classes("heading-icon")
                    self.chat()
                    self.composer()
                self.canvas()
        elif self.view == "Gallery":
            with ui.column().classes("page gallery-page"):
                ui.label("A few starting points.").classes("page-title")
                ui.label(
                    "Original sample illustrations bundled with DaVinci. "
                    "Generated images can live here once the agent is connected."
                ).classes("page-description")
                with ui.row().classes("gallery-grid"):
                    for art in ARTWORKS:
                        with ui.card().classes("gallery-card gap-2"):
                            ui.image(art.url).props(f'alt="{art.description}"').classes(
                                "gallery-image"
                            )
                            ui.label(art.title).classes("gallery-title")
                            ui.label("Sample artwork · Not generated").classes("muted")
                            ui.button(
                                "Open in studio", on_click=lambda a=art: self.open_art(a)
                            ).props("flat").classes("gallery-open")
        else:
            with ui.column().classes("page settings-page"):
                ui.label("Keep it simple.").classes("page-title")
                ui.label("A lightweight desktop studio, ready for its next chapter.").classes(
                    "page-description"
                )
                for title, text in (
                    (
                        "Agent connection",
                        "Not connected. Responses come from a deterministic demo, "
                        "not a language model. No prompts are sent to an AI service.",
                    ),
                    (
                        "Your workspace",
                        "Conversations and canvas choices stay in memory for this "
                        "session. Closing or refreshing clears them. No accounts or telemetry.",
                    ),
                    (
                        "Desktop mode",
                        "NiceGUI renders this Python interface inside a pywebview "
                        "desktop window. The local server binds only to this computer.",
                    ),
                    (
                        "Next task: Pydantic AI",
                        "Give the next coding AI docs/NEXT_TASK.md. "
                        "Replace the demo adapter without rebuilding this interface.",
                    ),
                ):
                    with ui.column().classes("settings-block gap-2"):
                        ui.label(title).classes("settings-title")
                        ui.label(text).classes("settings-description")

    @ui.refreshable
    def chat(self) -> None:
        with ui.scroll_area().classes("chat-scroll") as self.scroll:
            if not self.state.active.messages:
                with ui.column().classes("welcome items-center"):
                    with ui.element("div").classes("welcome-mark"):
                        ui.icon("auto_awesome", size="30px")
                    ui.label("What do you have in mind?").classes("welcome-title")
                    ui.label(
                        "A passing thought, a detailed brief, or something "
                        "you can’t quite put into words yet."
                    ).classes("welcome-description")
                    with ui.column().classes("starter-list gap-2"):
                        for icon, prompt in STARTERS:
                            ui.button(
                                prompt, icon=icon, on_click=lambda p=prompt: self.prefill(p)
                            ).props("flat align=left").classes("starter-button")
            else:
                with ui.column().classes("messages gap-6"):
                    for message in self.state.active.messages:
                        with ui.row().classes(f"message {message.role} no-wrap"):
                            with ui.element("div").classes("message-avatar"):
                                ui.icon(
                                    "person_outline" if message.role == "user" else "auto_awesome"
                                )
                            with ui.column().classes("message-content gap-2"):
                                ui.label(
                                    "You" if message.role == "user" else "DaVinci demo"
                                ).classes("message-author")
                                # Plain text: user prompts must never be interpreted as HTML.
                                ui.label(message.content).classes("message-text")
            if self.state.busy:
                ui.label(self.state.status or "Starting demo…").props('role="status"').classes(
                    "activity"
                )
            if self.state.error:
                ui.label(self.state.error).props('role="alert"').classes("error-message")

    @ui.refreshable
    def composer(self) -> None:
        with ui.column().classes("composer-wrap gap-0"):
            with ui.column().classes("composer gap-0"):
                self.input = (
                    ui.textarea(
                        value=self.state.draft,
                        placeholder="Describe your idea…",
                        on_change=lambda event: setattr(self.state, "draft", event.value or ""),
                    )
                    .props('borderless autogrow maxlength=10000 aria-label="Describe your idea"')
                    .classes("brief-input")
                    .set_enabled(not self.state.busy)
                )
                self.input.on("keydown.enter.exact.prevent", self.send)
                with ui.row().classes("composer-toolbar items-center justify-between"):
                    with ui.row().classes("items-center gap-2"):
                        ui.icon("auto_awesome", size="14px")
                        ui.label("Creative assistant")
                    if self.state.busy:
                        ui.button(icon="stop", on_click=self.stop).props(
                            'flat round aria-label="Stop response"'
                        ).classes("send-button")
                    else:
                        ui.button(icon="arrow_upward", on_click=self.send).props(
                            'flat round aria-label="Send message"'
                        ).classes("send-button")
            ui.label("Enter to send · Shift + Enter for a new line").classes("composer-note")

    def prefill(self, prompt: str) -> None:
        self.state.draft = prompt
        self.input.set_value(prompt)
        self.input.run_method("focus")

    async def send(self) -> None:
        request = self.state.begin()
        if request is None:
            self.chat.refresh()
            return
        conversation = self.state.active
        self.task = asyncio.current_task()
        self.navigation.refresh()
        self.chat.refresh()
        self.composer.refresh()
        try:
            async for event in self.adapter.run(request):
                if event.kind == "status":
                    self.state.status = event.content
                elif event.kind == "text":
                    if conversation.messages[-1].role == "assistant":
                        previous = conversation.messages[-1]
                        conversation.messages[-1] = Message(
                            "assistant", previous.content + event.content
                        )
                    else:
                        conversation.messages.append(Message("assistant", event.content))
                elif event.kind == "complete":
                    break
                self.chat.refresh()
        except asyncio.CancelledError:
            self.state.status = ""
        except Exception:
            self.state.error = "The response failed. Check the agent connection and try again."
        finally:
            self.state.busy = False
            self.state.status = ""
            self.task = None
            # Never update a client that has already disconnected.
            if self.client.has_socket_connection:
                self.navigation.refresh()
                self.chat.refresh()
                self.composer.refresh()

    def stop(self) -> None:
        if self.task is not None and not self.task.done():
            self.task.cancel()

    def open_art(self, art: Artwork) -> None:
        self.state.selected_art = art.id
        self.navigate("Studio")

    def choose_art(self, art: Artwork) -> None:
        self.state.selected_art = art.id
        self.canvas.refresh()

    def expand(self, art: Artwork) -> None:
        with ui.dialog() as dialog, ui.card().classes("art-dialog"):
            ui.button(icon="close", on_click=dialog.close).props(
                'flat round aria-label="Close expanded artwork"'
            ).classes("dialog-close")
            ui.image(art.url).props(f'alt="{art.description}"')
            ui.label(f"{art.title} — sample artwork")
        # Remove the temporary dialog after closing; repeated opens must not accumulate nodes.
        dialog.on("hide", dialog.delete)
        dialog.open()

    @ui.refreshable
    def canvas(self) -> None:
        art = next(a for a in ARTWORKS if a.id == self.state.selected_art)
        with ui.column().classes("canvas-panel gap-0"):
            with ui.row().classes("canvas-heading items-center justify-between"):
                with ui.row().classes("items-center gap-2"):
                    ui.icon("image", size="17px")
                    ui.label("Canvas")
                ui.button(icon="open_in_full", on_click=lambda: self.expand(art)).props(
                    'flat round dense aria-label="Expand artwork"'
                ).classes("quiet-button")
            with ui.column().classes("canvas-stage"):
                with ui.element("div").classes("art-frame"):
                    ui.image(art.url).props(f'alt="{art.description}" no-spinner')
                    ui.label("Sample artwork").classes("sample-label")
            with ui.row().classes("art-caption justify-between items-center no-wrap"):
                with ui.column().classes("gap-1"):
                    ui.label(art.title).classes("art-title")
                    ui.label("Bundled illustration · Not generated").classes("art-description")
                ui.button(icon="download", on_click=lambda: ui.download.file(art.path)).props(
                    'flat round dense aria-label="Download sample artwork"'
                ).classes("quiet-button")
            with ui.row().classes("canvas-options no-wrap"):
                ui.select(
                    ["1:1", "4:3", "16:9"],
                    label="Format",
                    value=self.state.settings.aspect_ratio,
                    on_change=lambda event: setattr(
                        self.state,
                        "settings",
                        replace(self.state.settings, aspect_ratio=event.value),
                    ),
                ).props("outlined dense options-dense").classes("format-select")
                ui.select(
                    ["Editorial", "Photography", "Illustration"],
                    label="Direction",
                    value=self.state.settings.style,
                    on_change=lambda event: setattr(
                        self.state, "settings", replace(self.state.settings, style=event.value)
                    ),
                ).props("outlined dense options-dense").classes("direction-select")
            with ui.column().classes("sample-strip gap-3"):
                ui.label("Explore a direction").classes("sample-strip-title")
                with ui.row().classes("gap-3 no-wrap"):
                    for sample in ARTWORKS:
                        with (
                            ui.button(on_click=lambda a=sample: self.choose_art(a))
                            .props(
                                f'flat padding=0 aria-label="Preview {sample.title}" '
                                f'aria-pressed="{str(sample.id == art.id).lower()}"'
                            )
                            .classes(
                                "sample-thumb" + (" sample-selected" if sample.id == art.id else "")
                            )
                        ):
                            ui.image(sample.url).props('alt="" no-spinner')
            ui.label("Preview controls apply to the next brief, not the sample artwork.").classes(
                "canvas-note"
            )
