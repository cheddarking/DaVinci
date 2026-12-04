"""Local-first NiceGUI studio. Clients own state; explicit workspaces own disk data."""

import asyncio
import sqlite3
import tempfile
from dataclasses import replace
from pathlib import Path

from nicegui import events, ui

from .agent import AgentAdapter, AgentEvent, AgentRequest, AttachmentReference, DemoAgent
from .art import ARTWORKS, ASSET_DIR, Artwork
from .files import download_name, image_preview, read_upload
from .paths import workspace_path
from .preferences import Preferences, PreferenceStore
from .presets import CreativeBrief, PresetStore
from .runs import RunController
from .state import StudioState
from .widgets import ImageViewport, confirm, edit_text, readable_size, temporary_dialog, timestamp
from .workspace import MediaRecord, WorkspaceStore

STARTERS = (
    ("landscape", "Imagine a surreal landscape"),
    ("category", "Create a product concept"),
    ("auto_awesome", "Explore an abstract composition"),
)


class Studio:
    def __init__(self, adapter: AgentAdapter | None = None, workspace: Path | None = None) -> None:
        self.adapter = adapter if adapter is not None else DemoAgent()
        self.client = ui.context.client
        self.state = StudioState()
        self.view = "Studio"
        self.closed = False
        self.current_task: asyncio.Task | None = None
        self.temporary: tempfile.TemporaryDirectory | None = None
        self.workspace_root: Path
        self.persistent = workspace is not None
        self.search = ""
        self.gallery_search = ""
        self.favorites_only = False
        self.media_kind = "All"
        self.dirty: set[str] = set()
        self.last_requests: dict[str, tuple[AgentRequest, str]] = {}
        self.previews: dict[tuple[str, bool], str] = {}
        self.configure_workspace(workspace)
        self.client.on_disconnect(self.stop)
        self.client.on_delete(self.close)
        ui.add_css((ASSET_DIR / "studio.css").read_text())
        self.dark = ui.dark_mode()
        with ui.row().classes("studio-shell no-wrap gap-0") as self.shell:
            self.shell.on("keydown.ctrl.alt.n.prevent", lambda: self.shortcut("new"))
            self.shell.on("keydown.ctrl.s.prevent", lambda: self.shortcut("save"))
            self.shell.on("keydown.escape", self.stop)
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
                    ui.label("DaVinci  /  Local workspace").classes("version")
            with ui.column().classes("workspace gap-0"):
                with ui.row().classes("topbar items-center justify-between"):
                    self.breadcrumb = ui.label("Workspace   /   Studio")
                    with ui.row().classes("items-center gap-3"):
                        self.saved_label = ui.label(self.storage_status()).classes("storage-label")
                        ui.button(icon="save", on_click=self.save_all).props(
                            'flat round dense aria-label="Save workspace"'
                        ).classes("quiet-button")
                        ui.label("Demo mode").classes("demo-badge")
                self.body()
        self.apply_preferences()

    def configure_workspace(self, location: Path | None) -> None:
        if location is None:
            self.temporary = tempfile.TemporaryDirectory(prefix="davinci-session-")
            location = Path(self.temporary.name)
        self.workspace_root = location
        self.store = WorkspaceStore(location)
        self.preference_store = PreferenceStore(location)
        self.preset_store = PresetStore(location)
        try:
            self.preferences = self.preference_store.load()
        except (ValueError, OSError):
            self.preferences = Preferences()
        self.runner = RunController(
            self.adapter,
            timeout_seconds=self.preferences.run_timeout,
            history_path=location / "runs.json",
        )
        self.reload_conversations()

    def reload_conversations(self, active_id: str | None = None) -> None:
        records = self.store.list_conversations()
        if not records:
            records = [self.store.create_conversation()]
        self.state.replace_conversations(records, active_id=active_id)

    def storage_status(self) -> str:
        if self.dirty:
            return "Unsaved messages"
        return "Saved locally" if self.persistent else "Private session"

    def update_storage_status(self) -> None:
        if hasattr(self, "saved_label"):
            self.saved_label.set_text(self.storage_status())

    def action(self, callback, success: str = "") -> bool:
        try:
            callback()
        except (ValueError, KeyError) as error:
            ui.notify(str(error).strip("'"), type="negative")
            return False
        except (OSError, sqlite3.Error):
            ui.notify(
                "The workspace operation failed. Check permissions and available disk space.",
                type="negative",
            )
            return False
        if success:
            ui.notify(
                success,
                type="positive",
                position="bottom-right",
                timeout=1800,
                group="workspace-feedback",
            )
        return True

    def save_current(self, *, force: bool = False) -> None:
        if self.preferences.autosave or force:
            current = self.state.active
            self.store.rename_conversation(current.id, current.title)
            self.store.save_messages(current.id, tuple(current.messages), self.state.settings)
            self.dirty.discard(current.id)
        self.update_storage_status()

    def save_all(self) -> None:
        def apply():
            for conversation in self.state.conversations:
                self.store.rename_conversation(conversation.id, conversation.title)
                self.store.save_messages(
                    conversation.id, tuple(conversation.messages), conversation.settings
                )
            self.dirty.clear()
            self.update_storage_status()

        self.action(apply, "Workspace saved locally.")

    @ui.refreshable
    def navigation(self) -> None:
        with ui.column().classes("navigation gap-1"):
            for name, icon in (
                ("Studio", "chat_bubble_outline"),
                ("Gallery", "collections"),
                ("Briefs", "edit_note"),
                ("Runs", "history"),
                ("Archive", "archive"),
                ("Settings", "settings"),
            ):
                ui.button(name, icon=icon, on_click=lambda n=name: self.navigate(n)).props(
                    "flat align=left"
                ).classes("nav-button" + (" nav-active" if self.view == name else ""))
            with ui.row().classes("history-heading justify-between"):
                ui.label("Explorations")
                ui.label("On this device" if self.persistent else "This session").classes("muted")
            ui.input(
                placeholder="Search conversations",
                value=self.search,
                on_change=lambda event: self.search_conversations(event.value or ""),
            ).props('dense borderless clearable aria-label="Search conversations"').classes(
                "sidebar-search"
            )
            self.conversation_list()

    @ui.refreshable
    def conversation_list(self) -> None:
        for index, conversation in enumerate(self.state.conversations):
            if (
                self.search.casefold()
                not in (
                    conversation.title
                    + " "
                    + " ".join(message.content for message in conversation.messages)
                ).casefold()
            ):
                continue
            ui.button(
                conversation.title,
                icon="chat_bubble_outline",
                on_click=lambda i=index: self.select_conversation(i),
            ).props("flat align=left").classes(
                "history-button" + (" history-active" if index == self.state.active_index else "")
            ).set_enabled(not self.state.busy)

    def search_conversations(self, text: str) -> None:
        self.search = text[:120]
        self.conversation_list.refresh()

    def navigate(self, name: str) -> None:
        self.view = name
        self.breadcrumb.set_text(f"Workspace   /   {name}")
        self.navigation.refresh()
        self.body.refresh()

    def shortcut(self, action: str) -> None:
        if self.preferences.shortcuts:
            self.new() if action == "new" else self.save_all()

    def new(self) -> None:
        if self.state.busy:
            ui.notify("Stop the current response before creating another exploration.")
            return

        def apply():
            record = self.store.create_conversation()
            self.reload_conversations(record.id)
            self.navigate("Studio")

        self.action(apply)

    def select_conversation(self, index: int) -> None:
        if self.state.select_conversation(index):
            self.navigate("Studio")

    def rename(self) -> None:
        identifier = self.state.active.id

        def apply(title: str):
            if self.state.busy:
                return False

            def save():
                self.store.rename_conversation(identifier, title)
                self.state.active.title = title
                self.navigation.refresh()
                self.body.refresh()

            return self.action(save, "Exploration renamed.")

        edit_text("Rename exploration", self.state.active.title, apply)

    def duplicate(self) -> None:
        if self.state.busy:
            return

        def apply():
            self.save_current(force=True)
            copied = self.store.duplicate_conversation(self.state.active.id)
            self.reload_conversations(copied.id)
            self.navigate("Studio")

        self.action(apply, "Exploration duplicated.")

    def archive_current(self) -> None:
        if self.state.busy:
            return

        def apply():
            self.save_current(force=True)
            self.store.archive_conversation(self.state.active.id)
            self.reload_conversations()
            self.navigate("Studio")

        self.action(apply, "Exploration archived.")

    def delete_conversation(self, identifier: str) -> None:
        if self.state.busy:
            return

        def apply():
            def remove():
                self.store.delete_conversation(identifier)
                self.dirty.discard(identifier)
                self.reload_conversations()
                self.navigate(self.view)

            return self.action(remove, "Exploration deleted. Library files were kept.")

        confirm(
            "Delete exploration?",
            "This removes its saved messages. Library files are kept.",
            apply,
            label="Delete exploration",
        )

    @ui.refreshable
    def body(self) -> None:
        if self.view == "Studio":
            self.studio_view()
        elif self.view == "Gallery":
            self.gallery_view()
        elif self.view == "Briefs":
            self.briefs_view()
        elif self.view == "Runs":
            self.runs_view()
        elif self.view == "Archive":
            self.archive_view()
        else:
            self.settings_view()

    def studio_view(self) -> None:
        with ui.row().classes("studio-layout gap-0 no-wrap"):
            with ui.column().classes("conversation gap-0"):
                with ui.column().classes("section-heading gap-2"):
                    ui.label("A little curiosity. A new direction.").classes("section-title")
                    ui.label(self.state.active.title).classes("muted")
                    with ui.row().classes("conversation-actions gap-1"):
                        for label, icon, callback in (
                            ("Rename", "edit", self.rename),
                            ("Duplicate", "content_copy", self.duplicate),
                            ("Archive", "archive", self.archive_current),
                            ("Export conversation", "download", self.export_conversation),
                        ):
                            ui.button(label, icon=icon, on_click=callback).props(
                                "flat dense"
                            ).classes("action-button").set_enabled(not self.state.busy)
                self.chat()
                self.composer()
            self.canvas()

    @ui.refreshable
    def chat(self) -> None:
        with ui.scroll_area().classes("chat-scroll") as self.scroll:
            if not self.state.active.messages:
                with ui.column().classes("welcome items-center"):
                    with ui.element("div").classes("welcome-mark"):
                        ui.icon("auto_awesome", size="30px")
                    ui.label("What do you have in mind?").classes("welcome-title")
                    ui.label(
                        "A passing thought, a detailed brief, or something you can’t quite "
                        "put into words yet."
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
                                ui.label(message.content).classes("message-text")
            if self.state.busy:
                ui.label(self.state.status or "Starting demo…").props('role="status"').classes(
                    "activity"
                )
                if self.state.progress is not None:
                    ui.linear_progress(value=self.state.progress).classes("run-progress")
            if self.state.error:
                ui.label(self.state.error).props('role="alert"').classes("error-message")
            if not self.state.busy and self.state.active.id in self.last_requests:
                ui.button("Retry last response", icon="refresh", on_click=self.retry).props(
                    "flat dense"
                ).classes("retry-button action-button")

    @ui.refreshable
    def composer(self) -> None:
        with ui.column().classes("composer-wrap gap-0"):
            attached = self.store.list_media(conversation_id=self.state.active.id)
            if attached:
                with ui.row().classes("attachment-chips gap-1"):
                    for record in attached:
                        with ui.row().classes("attachment-chip items-center no-wrap"):
                            ui.button(
                                record.name, on_click=lambda r=record: self.preview_media(r)
                            ).props("flat dense").classes("action-button")
                            ui.button(
                                icon="close", on_click=lambda r=record: self.remove_media(r)
                            ).props(
                                f'flat round dense aria-label="Remove attachment {record.id}"'
                            ).classes("quiet-button").set_enabled(not self.state.busy)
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
                    with ui.row().classes("items-center gap-1"):
                        ui.button(icon="attach_file", on_click=self.attach_dialog).props(
                            'flat round dense aria-label="Attach reference"'
                        ).classes("quiet-button").set_enabled(not self.state.busy)
                        ui.button("Use a preset", on_click=self.preset_picker).props(
                            "flat dense"
                        ).classes("action-button").set_enabled(not self.state.busy)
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
        if self.state.busy:
            return
        self.state.draft = prompt
        if self.view != "Studio":
            self.navigate("Studio")
            return  # The refresh constructs a new input from state; the old one is deleted.
        self.input.set_value(prompt)
        self.input.run_method("focus")

    async def send(self) -> None:
        request = self.state.begin()
        if request is None:
            self.chat.refresh()
            return
        references = tuple(
            AttachmentReference(r.id, r.name, r.mime_type, r.size)
            for r in self.store.list_media(conversation_id=request.conversation_id)
        )
        await self.execute(replace(request, attachments=references))

    async def retry(self) -> None:
        if self.state.busy:
            return
        previous = self.last_requests.get(self.state.active.id)
        if previous is None:
            return
        request, identifier = previous
        if tuple(self.state.active.messages[: len(request.messages)]) != request.messages:
            ui.notify("The conversation changed. Send a new brief instead.")
            return
        del self.state.active.messages[len(request.messages) :]
        self.state.busy = True
        self.state.error = ""
        await self.execute(request, retry_of=identifier)

    async def execute(self, request: AgentRequest, *, retry_of: str | None = None) -> None:
        self.current_task = asyncio.current_task()
        self.dirty.add(request.conversation_id)
        self.action(self.save_current)
        self.navigation.refresh()
        self.chat.refresh()
        self.composer.refresh()
        try:
            record = await self.runner.run(request, on_event=self.receive, retry_of=retry_of)
            self.last_requests[request.conversation_id] = (request, record.id)
            self.state.error = record.error or self.state.error
        except RuntimeError:
            self.state.error = "A response is already running. Stop it before retrying."
        finally:
            self.state.finish(self.state.error)
            self.current_task = None
            if not self.closed:
                self.action(self.save_current)
                if self.client.has_socket_connection:
                    self.navigation.refresh()
                    self.body.refresh()

    def receive(self, event: AgentEvent) -> None:
        if self.closed:
            return
        if event.kind == "status":
            self.state.status = event.content
        elif event.kind == "text":
            self.state.append_response(event.content)
        elif event.kind == "progress":
            self.state.progress = event.progress
        elif event.kind == "artifact" and event.artifact_id:
            try:
                record = self.store.get_media(event.artifact_id)
                if record.kind == "image":
                    self.state.selected_art = record.id
                    if self.view == "Studio":
                        self.canvas.refresh()
            except (ValueError, KeyError):
                self.state.error = "The agent referenced an unavailable workspace artifact."
        if self.view == "Studio" and self.client.has_socket_connection:
            self.chat.refresh()
            self.scroll.scroll_to(percent=1)

    def stop(self) -> None:
        self.runner.cancel()

    async def close(self) -> None:
        self.closed = True
        self.stop()
        if self.current_task and self.current_task is not asyncio.current_task():
            await asyncio.gather(self.current_task, return_exceptions=True)
        self.store.close()
        if self.temporary:
            self.temporary.cleanup()

    def attach_dialog(self) -> None:
        dialog, content = temporary_dialog("Attach a reference")
        with content:
            ui.label(
                "PNG, JPEG, WebP, TXT, Markdown, or JSON. References are stored locally; "
                "the demo does not analyse them."
            ).classes("settings-description")
            ui.upload(
                on_upload=lambda event: self.import_upload(event, attached=True, dialog=dialog),
                on_rejected=lambda: ui.notify(
                    "File exceeds the attachment limit.", type="negative"
                ),
                max_file_size=self.preferences.max_attachment_mb * 1024 * 1024,
                auto_upload=True,
            ).props('accept=".png,.jpg,.jpeg,.webp,.txt,.md,.json"').classes("w-full")
        dialog.open()

    async def import_upload(
        self, event: events.UploadEventArguments, *, attached: bool = False, dialog=None
    ) -> None:
        if self.state.busy:
            ui.notify("Wait for the current run before changing references.")
            return
        store = self.store
        target_id = self.state.active.id if attached else None
        try:
            data = await read_upload(event.file, self.preferences.max_attachment_mb * 1024 * 1024)
            if self.state.busy or self.store is not store:
                ui.notify("The workspace changed during upload. Select the file again.")
                return
            record = store.import_file(event.file.name, data, conversation_id=target_id)
        except (ValueError, OSError, sqlite3.Error) as error:
            ui.notify(
                str(error) if isinstance(error, ValueError) else "File import failed.",
                type="negative",
            )
            return
        if record.kind == "image":
            self.state.selected_art = record.id
        if dialog:
            dialog.close()
        self.body.refresh()
        ui.notify("Reference attached." if attached else "File imported locally.", type="positive")

    def preview_source(self, record: MediaRecord, *, thumbnail: bool = False) -> str:
        key = (record.id, thumbnail)
        if key not in self.previews:
            preview = image_preview(self.store.media_path(record.id), thumbnail=thumbnail)
            while self.previews and (
                len(self.previews) >= 64
                or sum(len(value) for value in self.previews.values()) + len(preview)
                > 32 * 1024 * 1024
            ):
                self.previews.pop(next(iter(self.previews)))
            self.previews[key] = preview
        return self.previews[key]

    def selected_image(self) -> tuple[str, str, str, str]:
        sample = next((art for art in ARTWORKS if art.id == self.state.selected_art), None)
        if sample:
            return sample.url, sample.title, sample.description, "Sample artwork"
        try:
            record = self.store.get_media(self.state.selected_art)
            if record.kind == "image":
                return self.preview_source(record), record.name, record.name, "Imported image"
        except (ValueError, KeyError, OSError):
            pass
        self.state.selected_art = "orbit"
        return self.selected_image()

    def open_art(self, art: Artwork) -> None:
        self.state.selected_art = art.id
        self.navigate("Studio")

    def choose_art(self, art: Artwork) -> None:
        self.state.selected_art = art.id
        self.canvas.refresh()

    def open_media(self, record: MediaRecord) -> None:
        if record.kind != "image":
            self.preview_media(record)
            return
        self.state.selected_art = record.id
        self.navigate("Studio")

    def preview_media(self, record: MediaRecord) -> None:
        dialog, content = temporary_dialog(record.name)
        with content:
            if record.kind == "image":
                ImageViewport(self.preview_source(record), record.name, expanded=True)
            else:
                ui.label(self.store.read_text(record.id)[:20000]).classes("text-preview")
            ui.label(f"{record.mime_type} · {readable_size(record.size)}").classes("muted")
            if record.notes:
                ui.label(record.notes).classes("settings-description")
        dialog.open()

    def expand(self, _art: Artwork | None = None) -> None:
        source, title, description, provenance = self.selected_image()
        dialog, content = temporary_dialog(title)
        dialog.classes("image-dialog")
        with content:
            ImageViewport(source, description, expanded=True)
            ui.label(provenance + " · Not generated").classes("muted")
        dialog.open()

    def compare(self) -> None:
        options = {art.id: art.title for art in ARTWORKS}
        options.update({record.id: record.name for record in self.store.list_media(kind="image")})
        options.pop(self.state.selected_art, None)
        dialog, content = temporary_dialog("Compare images")
        with content:
            selector = (
                ui.select(options, label="Compare with", value=next(iter(options), None))
                .props("outlined dense")
                .classes("w-full")
            )

            def show():
                if not selector.value:
                    return
                original = self.state.selected_art
                first = self.selected_image()
                self.state.selected_art = selector.value
                second = self.selected_image()
                self.state.selected_art = original
                dialog.close()
                comparison, body = temporary_dialog("Image comparison")
                comparison.classes("comparison-dialog")
                with body, ui.row().classes("comparison-grid no-wrap w-full"):
                    for source, title, description, provenance in (first, second):
                        with ui.column().classes("comparison-image"):
                            ui.label(title).classes("gallery-title")
                            ImageViewport(source, description)
                            ui.label(provenance).classes("muted")
                comparison.open()

            ui.button("Compare side by side", on_click=show).classes("action-button")
        dialog.open()

    def download_selected(self) -> None:
        sample = next((art for art in ARTWORKS if art.id == self.state.selected_art), None)
        if sample:
            ui.download.file(sample.path)
        else:
            self.download_media(self.store.get_media(self.state.selected_art))

    def download_media(self, record: MediaRecord) -> None:
        extension = {
            "image/png": "png",
            "image/jpeg": "jpg",
            "image/webp": "webp",
            "text/plain": "txt",
            "text/markdown": "md",
            "application/json": "json",
        }.get(record.mime_type, "txt")
        ui.download.content(
            self.store.media_path(record.id).read_bytes(),
            download_name(record.name, extension),
            record.mime_type,
        )

    def change_direction(self, **values) -> None:
        self.state.update_settings(replace(self.state.settings, **values))
        self.dirty.add(self.state.active.id)
        self.action(self.save_current)

    @ui.refreshable
    def canvas(self) -> None:
        source, title, description, provenance = self.selected_image()
        with ui.column().classes("canvas-panel gap-0"):
            with ui.row().classes("canvas-heading items-center justify-between"):
                with ui.row().classes("items-center gap-2"):
                    ui.icon("image", size="17px")
                    ui.label("Canvas")
                with ui.row().classes("gap-1"):
                    ui.button(icon="compare", on_click=self.compare).props(
                        'flat round dense aria-label="Compare images"'
                    ).classes("quiet-button")
                    ui.button(icon="open_in_full", on_click=self.expand).props(
                        'flat round dense aria-label="Expand artwork"'
                    ).classes("quiet-button")
            with ui.column().classes("canvas-stage"):
                with ui.element("div").classes("art-frame"):
                    ImageViewport(source, description)
                    ui.label(provenance).classes("sample-label")
            with ui.row().classes("art-caption justify-between items-center no-wrap"):
                with ui.column().classes("gap-1"):
                    ui.label(title).classes("art-title")
                    ui.label(
                        "Bundled illustration · Not generated"
                        if provenance == "Sample artwork"
                        else "Imported locally · Not generated"
                    ).classes("art-description")
                download_label = (
                    "Download sample artwork"
                    if provenance == "Sample artwork"
                    else "Download imported image"
                )
                ui.button(icon="download", on_click=self.download_selected).props(
                    f'flat round dense aria-label="{download_label}"'
                ).classes("quiet-button")
            with ui.row().classes("canvas-options no-wrap"):
                ui.select(
                    ["1:1", "4:3", "16:9"],
                    label="Format",
                    value=self.state.settings.aspect_ratio,
                    on_change=lambda event: self.change_direction(aspect_ratio=event.value),
                ).props("outlined dense options-dense").classes("format-select")
                ui.select(
                    ["Editorial", "Photography", "Illustration"],
                    label="Direction",
                    value=self.state.settings.style,
                    on_change=lambda event: self.change_direction(style=event.value),
                ).props("outlined dense options-dense").classes("direction-select")
            with ui.column().classes("sample-strip gap-3"):
                ui.label("Explore a direction").classes("sample-strip-title")
                with ui.row().classes("gap-3 no-wrap"):
                    for sample in ARTWORKS:
                        is_selected = str(sample.id == self.state.selected_art).lower()
                        with (
                            ui.button(on_click=lambda a=sample: self.choose_art(a))
                            .props(
                                f'flat padding=0 aria-label="Preview {sample.title}" '
                                f'aria-pressed="{is_selected}"'
                            )
                            .classes(
                                "sample-thumb"
                                + (
                                    " sample-selected"
                                    if sample.id == self.state.selected_art
                                    else ""
                                )
                            )
                        ):
                            ui.image(sample.url).props('alt="" no-spinner no-transition')
            ui.label("Direction controls apply to the next brief, not the sample image.").classes(
                "canvas-note"
            )

    def gallery_view(self) -> None:
        with ui.column().classes("page gallery-page"):
            ui.label("Your reference library.").classes("page-title")
            ui.label("Local imports and original samples. Nothing here is AI-generated.").classes(
                "page-description"
            )
            with ui.row().classes("gallery-filters items-center w-full"):
                ui.input(
                    "Search library",
                    value=self.gallery_search,
                    on_change=lambda event: self.filter_gallery(search=event.value or ""),
                ).props("outlined dense clearable").classes("gallery-search")
                ui.select(
                    ["All", "Images", "Text"],
                    value=self.media_kind,
                    label="File type",
                    on_change=lambda event: self.filter_gallery(kind=event.value),
                ).props("outlined dense").classes("gallery-kind")
                ui.checkbox(
                    "Favourites only",
                    value=self.favorites_only,
                    on_change=lambda event: self.filter_gallery(favorites=event.value),
                )
            ui.upload(
                label="Import reference files",
                multiple=True,
                auto_upload=True,
                max_files=10,
                max_file_size=self.preferences.max_attachment_mb * 1024 * 1024,
                on_upload=self.import_upload,
                on_rejected=lambda: ui.notify(
                    "File exceeds the configured limit.", type="negative"
                ),
            ).props('accept=".png,.jpg,.jpeg,.webp,.txt,.md,.json"').classes("library-upload")
            self.library()

    def filter_gallery(self, *, search=None, kind=None, favorites=None) -> None:
        if search is not None:
            self.gallery_search = search[:120]
        if kind is not None:
            self.media_kind = kind
        if favorites is not None:
            self.favorites_only = bool(favorites)
        self.library.refresh()

    @ui.refreshable
    def library(self) -> None:
        kind = {"Images": "image", "Text": "text"}.get(self.media_kind)
        records = self.store.list_media(
            kind=kind, search=self.gallery_search, favorites_only=self.favorites_only
        )
        samples = [
            art
            for art in ARTWORKS
            if self.gallery_search.casefold() in art.title.casefold()
            and not self.favorites_only
            and kind != "text"
        ]
        if not records and not samples:
            ui.label("No matching files. Import a reference or clear your filters.").classes(
                "empty-state"
            )
        with ui.row().classes("gallery-grid"):
            for art in samples:
                with ui.card().classes("gallery-card gap-2"):
                    ui.image(art.url).props(f'alt="{art.description}"').classes("gallery-image")
                    ui.label(art.title).classes("gallery-title")
                    ui.label("Sample artwork · Not generated").classes("muted")
                    ui.button("Open in studio", on_click=lambda a=art: self.open_art(a)).props(
                        "flat"
                    ).classes("gallery-open")
            for record in records:
                with ui.card().classes("gallery-card imported-card gap-2"):
                    if record.kind == "image":
                        image = ui.image(self.preview_source(record, thumbnail=True)).classes(
                            "gallery-image"
                        )
                        image._props["alt"] = record.name
                    else:
                        ui.icon("description", size="64px").classes("text-file-icon")
                    ui.label(record.name).classes("gallery-title")
                    ui.label(f"Imported · {readable_size(record.size)}").classes("muted")
                    with ui.row().classes("library-actions items-center"):
                        ui.button(
                            "Open in studio" if record.kind == "image" else "Preview text",
                            on_click=lambda r=record: self.open_media(r),
                        ).props("flat dense").classes("action-button")
                        ui.button(
                            icon="favorite" if record.favorite else "favorite_border",
                            on_click=lambda r=record: self.favorite(r),
                        ).props(
                            f'flat round dense aria-label="Toggle favourite {record.id}"'
                        ).classes("quiet-button")
                        ui.button(
                            icon="edit", on_click=lambda r=record: self.media_editor(r)
                        ).props(
                            f'flat round dense aria-label="Edit reference {record.id}"'
                        ).classes("quiet-button")

    def favorite(self, record: MediaRecord) -> None:
        self.action(lambda: self.store.set_favorite(record.id, not record.favorite))
        self.library.refresh()

    def media_editor(self, record: MediaRecord) -> None:
        dialog, content = temporary_dialog("Reference details")
        with content:
            name = (
                ui.input("Reference name", value=record.name)
                .props("outlined maxlength=120")
                .classes("w-full")
            )
            notes = (
                ui.textarea("Notes", value=record.notes)
                .props("outlined maxlength=4000")
                .classes("w-full")
            )
            dimensions = f" · {record.width} × {record.height}" if record.kind == "image" else ""
            ui.label(f"{record.mime_type}{dimensions} · {readable_size(record.size)}").classes(
                "muted"
            )
            ui.label(f"Imported {timestamp(record.created_at)}").classes("muted")
            ui.label("SHA-256: " + record.sha256).classes("file-checksum")

            def save():
                if self.action(
                    lambda: self.store.update_media(record.id, name=name.value, notes=notes.value),
                    "Details saved.",
                ):
                    dialog.close()
                    self.body.refresh()

            with ui.row().classes("w-full justify-between"):
                ui.button("Download file", on_click=lambda: self.download_media(record)).props(
                    "flat"
                )
                ui.button(
                    "Delete reference", on_click=lambda: self.remove_media(record, dialog)
                ).props("flat").classes("danger-button")
                ui.button("Save details", on_click=save).classes("action-button")
        dialog.open()

    def remove_media(self, record: MediaRecord, parent=None) -> None:
        if self.state.busy:
            return

        def apply():
            def remove():
                self.store.remove_media(record.id)
                self.previews.clear()
                if self.state.selected_art == record.id:
                    self.state.selected_art = "orbit"
                if parent:
                    parent.close()
                self.body.refresh()

            return self.action(remove, "Reference removed. The original file was not changed.")

        confirm(
            "Remove reference?",
            "Remove its managed workspace copy. Your original file is untouched.",
            apply,
            label="Remove reference",
        )

    def briefs_view(self) -> None:
        with ui.column().classes("page briefs-page"):
            ui.label("Turn a thought into a brief.").classes("page-title")
            ui.label(
                "Build a prompt locally, then edit it in the composer. No model is involved."
            ).classes("page-description")
            fields = {}
            with ui.element("div").classes("brief-grid"):
                for key, label in (
                    ("subject", "Subject"),
                    ("medium", "Medium"),
                    ("composition", "Composition"),
                    ("lighting", "Lighting"),
                    ("palette", "Palette"),
                    ("constraints", "Constraints"),
                ):
                    fields[key] = ui.input(label).props("outlined maxlength=2000")

            def use_brief():
                self.action(
                    lambda: self.prefill(
                        CreativeBrief(
                            **{key: field.value or "" for key, field in fields.items()}
                        ).to_prompt()
                    )
                )

            ui.button("Use brief in studio", icon="edit_note", on_click=use_brief).classes(
                "action-button"
            )
            with ui.row().classes("items-center justify-between w-full preset-heading"):
                ui.label("Reusable presets").classes("settings-title")
                ui.button("New preset", icon="add", on_click=self.preset_editor).props(
                    "flat"
                ).classes("action-button")
            self.presets_list()

    def presets(self):
        try:
            return self.preset_store.list()
        except (ValueError, OSError):
            ui.notify(
                "Saved presets could not be read. Check the workspace preset file.", type="negative"
            )
            return []

    @ui.refreshable
    def presets_list(self) -> None:
        with ui.column().classes("preset-list w-full"):
            for preset in self.presets():
                with ui.card().classes("preset-card w-full"):
                    ui.label(preset.title).classes("settings-title")
                    ui.label(preset.description or "Reusable prompt template").classes("muted")
                    ui.label(preset.template).classes("preset-preview")
                    with ui.row():
                        ui.button(
                            "Fill preset", on_click=lambda p=preset: self.fill_preset(p.id)
                        ).props("flat").classes("action-button")
                        ui.button(
                            "Copy preset" if preset.builtin else "Edit preset",
                            on_click=lambda p=preset: self.preset_editor(p.id, copy=p.builtin),
                        ).props("flat").classes("action-button")
                        if not preset.builtin:
                            ui.button(
                                "Delete preset", on_click=lambda p=preset: self.delete_preset(p.id)
                            ).props("flat").classes("danger-button")

    def preset_picker(self) -> None:
        dialog, content = temporary_dialog("Choose a prompt preset")
        with content:
            for preset in self.presets():

                def choose(identifier=preset.id):
                    dialog.close()
                    self.fill_preset(identifier)

                ui.button(preset.title, on_click=choose).props("flat align=left").classes(
                    "action-button w-full"
                )
        dialog.open()

    def fill_preset(self, identifier: str) -> None:
        preset = self.preset_store.get(identifier)
        dialog, content = temporary_dialog(preset.title)
        with content:
            inputs = {
                field: ui.input(field.replace("_", " ").capitalize())
                .props("outlined maxlength=2000")
                .classes("w-full")
                for field in preset.fields
            }

            def apply():
                def render():
                    text = self.preset_store.render(
                        identifier, {key: value.value or "" for key, value in inputs.items()}
                    )
                    self.prefill(text)
                    dialog.close()

                self.action(render)

            ui.button("Use preset in studio", on_click=apply).classes("action-button")
        dialog.open()

    def preset_editor(self, identifier: str | None = None, *, copy: bool = False) -> None:
        preset = self.preset_store.get(identifier) if identifier else None
        dialog, content = temporary_dialog(
            "New prompt preset" if not identifier or copy else "Edit preset"
        )
        with content:
            title = (
                ui.input(
                    "Preset title",
                    value=(preset.title + " copy" if copy else preset.title) if preset else "",
                )
                .props("outlined maxlength=120")
                .classes("w-full")
            )
            description = (
                ui.input("Description", value=preset.description if preset else "")
                .props("outlined maxlength=1000")
                .classes("w-full")
            )
            template = (
                ui.textarea("Prompt template", value=preset.template if preset else "")
                .props("outlined maxlength=10000")
                .classes("w-full")
            )
            ui.label(
                "Use plain placeholders such as {subject} and {lighting}. "
                "Attribute access and executable templates are not supported."
            ).classes("settings-description")

            def save():
                if self.action(
                    lambda: self.preset_store.save(
                        title.value,
                        template.value,
                        description.value or "",
                        preset_id=None if copy else identifier,
                    ),
                    "Preset saved.",
                ):
                    dialog.close()
                    if self.view == "Briefs":
                        self.presets_list.refresh()

            ui.button("Save preset", on_click=save).classes("action-button")
        dialog.open()

    def delete_preset(self, identifier: str) -> None:
        def apply():
            result = self.action(lambda: self.preset_store.delete(identifier), "Preset deleted.")
            self.presets_list.refresh()
            return result

        confirm(
            "Delete preset?",
            "Built-in presets are protected. This removes only your custom preset.",
            apply,
            label="Delete preset",
        )

    def runs_view(self) -> None:
        with ui.column().classes("page runs-page"):
            ui.label("Response history.").classes("page-title")
            ui.label(
                "Local run records. Current runs use the demo adapter, not an AI model."
            ).classes("page-description")
            ui.button("Clear run history", icon="delete_sweep", on_click=self.clear_runs).props(
                "flat"
            ).classes("danger-button").set_enabled(not self.state.busy)
            history = list(self.runner.history)
            if not history:
                ui.label("No runs yet. Send a brief from the studio to start a demo run.").classes(
                    "empty-state"
                )
            for record in reversed(history):
                with ui.card().classes("run-card w-full"):
                    with ui.row().classes("w-full justify-between items-center"):
                        ui.label(record.state.replace("_", " ").capitalize()).classes("run-state")
                        ui.label(timestamp(record.started_at)).classes("muted")
                    ui.label(f"Attempt {record.attempt} · Demo adapter").classes("muted")
                    if record.finished_at:
                        ui.label(
                            f"Duration: {record.finished_at - record.started_at:.2f} seconds"
                        ).classes("muted")
                    if record.error:
                        ui.label(record.error).classes("error-message")
                    if record.text:
                        with ui.expansion("Response from this session").classes("w-full"):
                            ui.label(record.text).classes("message-text")
                    if record.retry_of:
                        ui.label("Explicit retry of an earlier run").classes("muted")

    def clear_runs(self) -> None:
        def apply():
            result = self.action(self.runner.clear_history, "Run history cleared.")
            self.body.refresh()
            return result

        confirm(
            "Clear run history?",
            "Conversation messages and library files will not be removed.",
            apply,
            label="Clear history",
        )

    def archive_view(self) -> None:
        with ui.column().classes("page archive-page"):
            ui.label("Archived explorations.").classes("page-title")
            records = [
                record
                for record in self.store.list_conversations(include_archived=True)
                if record.archived
            ]
            if not records:
                ui.label(
                    "Nothing archived. Archive an exploration from its studio toolbar."
                ).classes("empty-state")
            for record in records:
                with ui.card().classes("archive-card w-full"):
                    ui.label(record.title).classes("settings-title")
                    ui.label(f"Updated {timestamp(record.updated_at)}").classes("muted")
                    with ui.row():
                        ui.button(
                            "Restore exploration", on_click=lambda r=record: self.restore(r.id)
                        ).props("flat").classes("action-button").set_enabled(not self.state.busy)
                        ui.button(
                            "Delete exploration",
                            on_click=lambda r=record: self.delete_conversation(r.id),
                        ).props("flat").classes("danger-button").set_enabled(not self.state.busy)

    def restore(self, identifier: str) -> None:
        if self.state.busy:
            return

        def apply():
            self.store.archive_conversation(identifier, False)
            self.reload_conversations(identifier)
            self.navigate("Studio")

        self.action(apply, "Exploration restored.")

    def export_conversation(self) -> None:
        def apply():
            self.save_current(force=True)
            ui.download.content(
                self.store.export_conversation(self.state.active.id),
                download_name(self.state.active.title, "json"),
                "application/json",
            )

        self.action(apply)

    def export_workspace(self) -> None:
        if self.state.busy:
            return

        def apply():
            self.save_all()
            ui.download.content(
                self.store.export_archive(), "davinci-workspace.zip", "application/zip"
            )

        self.action(apply)

    def import_workspace_dialog(self) -> None:
        dialog, content = temporary_dialog("Import a workspace archive")
        with content:
            ui.label(
                "Conversations and files are appended with fresh identifiers. "
                "Existing data is not overwritten."
            ).classes("settings-description")

            async def upload(event):
                store = self.store
                if self.state.busy:
                    ui.notify("Stop the active response before importing a workspace.")
                    return
                try:
                    data = await read_upload(event.file, 100 * 1024 * 1024)
                    if self.state.busy or self.store is not store:
                        ui.notify("The workspace changed during upload. Select the archive again.")
                        return
                    counts = store.import_archive(data)
                    self.reload_conversations()
                    self.previews.clear()
                    dialog.close()
                    self.navigate("Studio")
                    ui.notify(f"Workspace imported: {counts}", type="positive")
                except (ValueError, OSError, KeyError, sqlite3.Error):
                    ui.notify(
                        "Archive could not be imported. Check its format and size.", type="negative"
                    )

            ui.upload(on_upload=upload, auto_upload=True, max_file_size=100 * 1024 * 1024).props(
                'accept=".zip"'
            ).classes("w-full")
        dialog.open()

    def settings_view(self) -> None:
        with ui.column().classes("page settings-page"):
            ui.label("Make room for your workflow.").classes("page-title")
            ui.label("Settings stay on this device. No credentials or telemetry.").classes(
                "page-description"
            )
            with ui.column().classes("settings-block w-full"):
                ui.label("Workspace").classes("settings-title")
                ui.label(
                    "Persistent local workspace" if self.persistent else "Private temporary session"
                ).classes("settings-description")
                ui.label(
                    "Browser sessions are isolated unless a workspace is explicitly opened. "
                    "Desktop launch uses a persistent user-data folder by default."
                ).classes("settings-description")
                with ui.row():
                    ui.button(
                        "Open workspace", icon="folder_open", on_click=self.workspace_dialog
                    ).props("flat").classes("action-button").set_enabled(not self.state.busy)
                    ui.button(
                        "Export workspace", icon="download", on_click=self.export_workspace
                    ).props("flat").classes("action-button").set_enabled(not self.state.busy)
                    ui.button(
                        "Import workspace", icon="upload", on_click=self.import_workspace_dialog
                    ).props("flat").classes("action-button").set_enabled(not self.state.busy)
            with ui.column().classes("settings-block w-full"):
                ui.label("Appearance and behaviour").classes("settings-title")
                ui.select(
                    ["light", "dark", "system"],
                    label="Theme",
                    value=self.preferences.theme,
                    on_change=lambda event: self.set_preference(theme=event.value),
                ).props("outlined dense").classes("settings-control")
                ui.number(
                    "Text scale",
                    value=self.preferences.text_scale,
                    min=0.75,
                    max=2,
                    step=0.1,
                    on_change=lambda event: self.set_preference(text_scale=event.value),
                ).props("outlined dense").classes("settings-control")
                ui.number(
                    "Response timeout (seconds)",
                    value=self.preferences.run_timeout,
                    min=1,
                    max=600,
                    on_change=lambda event: self.set_preference(run_timeout=event.value),
                ).props("outlined dense").classes("settings-control")
                ui.number(
                    "Attachment limit (MB)",
                    value=self.preferences.max_attachment_mb,
                    min=1,
                    max=20,
                    step=1,
                    on_change=lambda event: self.set_preference(
                        max_attachment_mb=int(event.value or 1)
                    ),
                ).props("outlined dense").classes("settings-control")
                for label, key in (
                    ("Autosave conversation messages", "autosave"),
                    ("Reduce motion", "reduced_motion"),
                    ("Enable keyboard shortcuts", "shortcuts"),
                ):
                    ui.switch(
                        label,
                        value=getattr(self.preferences, key),
                        on_change=lambda event, k=key: self.set_preference(**{k: event.value}),
                    )
                ui.label(
                    "With autosave off, use Save workspace to persist messages. "
                    "Explicit library, archive, rename, and preset actions still save immediately."
                ).classes("settings-description")
                ui.label(
                    "Shortcuts: Ctrl+Alt+N creates an exploration; Ctrl+S saves; "
                    "Escape stops an active response."
                ).classes("settings-description")
                ui.button("Reset preferences", on_click=self.reset_preferences).props(
                    "flat"
                ).classes("action-button")
            for title, text in (
                (
                    "Agent connection",
                    "Not connected. The demo adapter does not call an AI service.",
                ),
                (
                    "Privacy",
                    "Imports stay in managed local storage. Uploaded raster images are "
                    "validated and reencoded without EXIF metadata. Workspace exports contain your "
                    "messages and references: share them only deliberately.",
                ),
            ):
                with ui.column().classes("settings-block gap-2"):
                    ui.label(title).classes("settings-title")
                    ui.label(text).classes("settings-description")

    def set_preference(self, **values) -> None:
        def apply():
            updated = replace(self.preferences, **values)
            self.preference_store.save(updated)
            self.preferences = updated
            self.runner.set_timeout(updated.run_timeout)
            self.apply_preferences()

        self.action(apply)

    def apply_preferences(self) -> None:
        self.shell.style(f"--text-scale:{self.preferences.text_scale}")
        self.shell.classes(
            add="reduce-motion" if self.preferences.reduced_motion else "",
            remove="" if self.preferences.reduced_motion else "reduce-motion",
        )
        if self.preferences.theme == "dark":
            self.dark.enable()
        elif self.preferences.theme == "light":
            self.dark.disable()
        else:
            self.dark.auto()

    def reset_preferences(self) -> None:
        def apply():
            self.preferences = self.preference_store.reset()
            self.runner.set_timeout(self.preferences.run_timeout)
            self.apply_preferences()
            self.body.refresh()

        confirm(
            "Reset preferences?",
            "Conversation messages, references, and presets will remain.",
            lambda: self.action(apply),
            label="Reset preferences",
        )

    def workspace_dialog(self) -> None:
        dialog, content = temporary_dialog("Open a local workspace")
        with content:
            ui.label(
                "Choose a dedicated directory. Opening an existing workspace loads its local "
                "conversations and references; no files are uploaded to an external service."
            ).classes("settings-description")
            location = ui.input("Workspace directory").props("outlined").classes("w-full")

            def open_location():
                def change():
                    new_root = workspace_path(location.value)
                    if self.dirty:
                        raise ValueError("Save your pending messages before switching workspaces.")
                    # Validate the new workspace before releasing the current one.
                    candidate = WorkspaceStore(new_root)
                    candidate.close()
                    self.store.close()
                    old_temporary = self.temporary
                    self.temporary = None
                    self.configure_workspace(new_root)
                    self.persistent = True
                    self.dirty.clear()
                    self.last_requests.clear()
                    self.previews.clear()
                    if old_temporary:
                        old_temporary.cleanup()
                    self.apply_preferences()
                    self.update_storage_status()
                    dialog.close()
                    self.navigate("Studio")

                self.action(change, "Workspace opened.")

            ui.button("Open workspace directory", on_click=open_location).classes("action-button")
        dialog.open()
