"""Small NiceGUI widgets shared by the studio's locally rendered views."""

import inspect
import math
from collections.abc import Callable
from datetime import UTC, datetime

from nicegui import ui


def timestamp(value: float | None) -> str:
    if value is None:
        return "In progress"
    return datetime.fromtimestamp(value, UTC).strftime("%d-%m-%Y %H:%M UTC")


def readable_size(value: int) -> str:
    if value < 1024:
        return f"{value} bytes"
    if value < 1024 * 1024:
        return f"{value / 1024:.1f} KB"
    return f"{value / (1024 * 1024):.1f} MB"


def temporary_dialog(title: str):
    """Create an accessible dialog that releases its nodes when closed."""
    with ui.context.client:
        dialog = ui.dialog()
    with dialog:
        with ui.card().classes("editor-dialog gap-4"):
            with ui.row().classes("items-center justify-between w-full no-wrap"):
                ui.label(title).classes("dialog-title").props('role="heading" aria-level="2"')
                ui.button(icon="close", on_click=dialog.close).props(
                    'flat round dense aria-label="Close dialog"'
                ).classes("quiet-button")
            container = ui.column().classes("w-full gap-4")
    dialog.on("hide", dialog.delete)
    return dialog, container


def confirm(title: str, description: str, callback: Callable, *, label: str = "Confirm"):
    dialog, content = temporary_dialog(title)
    with content:
        ui.label(description).classes("settings-description")

        async def apply():
            result = callback()
            if inspect.isawaitable(result):
                result = await result
            if result is not False:
                dialog.close()

        with ui.row().classes("justify-end w-full"):
            ui.button("Cancel", on_click=dialog.close).props("flat").classes("action-button")
            ui.button(label, on_click=apply).classes("danger-button")
    dialog.open()
    return dialog


def edit_text(title: str, value: str, callback: Callable, *, label: str = "Save"):
    dialog, content = temporary_dialog(title)
    with content:
        field = ui.input("Name", value=value).props("outlined maxlength=120").classes("w-full")

        async def apply():
            result = callback(field.value.strip())
            if inspect.isawaitable(result):
                result = await result
            if result is not False:
                dialog.close()

        with ui.row().classes("justify-end w-full"):
            ui.button("Cancel", on_click=dialog.close).props("flat").classes("action-button")
            ui.button(label, on_click=apply).classes("action-button")
    dialog.open()
    return dialog


class ImageViewport:
    """Zoom plus pointer/touch/scrollbar panning with no user-authored JavaScript."""

    def __init__(self, source: str, description: str, *, expanded: bool = False) -> None:
        self.zoom = 1.0
        with ui.column().classes("image-viewer gap-2 w-full"):
            with (
                ui.element("div")
                .classes("pan-viewport" + (" pan-expanded" if expanded else ""))
                .props('tabindex=0 aria-label="Image viewport"') as self.viewport
            ):
                with ui.element("div").classes("pan-surface") as self.surface:
                    image = (
                        ui.image(source)
                        .props("no-spinner no-transition fit=contain")
                        .classes("viewport-image")
                    )
                    image._props["alt"] = description
            self.viewport.on(
                "pointerdown",
                js_handler="""e => {
                if (e.button !== 0) return;
                const el = e.currentTarget;
                el._drag = {x:e.clientX,y:e.clientY,left:el.scrollLeft,top:el.scrollTop};
                el.setPointerCapture(e.pointerId);
                e.preventDefault();
            }""",
            )
            self.viewport.on(
                "pointermove",
                js_handler="""e => {
                const el=e.currentTarget;
                if (!el._drag) return;
                el.scrollLeft=el._drag.left + el._drag.x - e.clientX;
                el.scrollTop=el._drag.top + el._drag.y - e.clientY;
            }""",
            )
            self.viewport.on(
                "pointerup",
                js_handler="""e => {
                e.currentTarget._drag=null;
                if (e.currentTarget.hasPointerCapture(e.pointerId))
                    e.currentTarget.releasePointerCapture(e.pointerId);
            }""",
            )
            self.viewport.on("pointercancel", js_handler="e => {e.currentTarget._drag=null;}")
            with ui.row().classes("zoom-toolbar items-center justify-center w-full"):
                ui.button(icon="remove", on_click=lambda: self.set_zoom(self.zoom - 0.25)).props(
                    'flat round dense aria-label="Zoom out"'
                ).classes("quiet-button")
                self.label = ui.label("100%").classes("zoom-label")
                ui.button(icon="add", on_click=lambda: self.set_zoom(self.zoom + 0.25)).props(
                    'flat round dense aria-label="Zoom in"'
                ).classes("quiet-button")
                ui.button("Fit", on_click=lambda: self.set_zoom(1)).props("flat dense").classes(
                    "action-button"
                )

    def set_zoom(self, value: float) -> None:
        if not math.isfinite(value):
            return
        self.zoom = min(4.0, max(1.0, value))
        percent = round(self.zoom * 100)
        self.surface.style(f"width:{percent}%;height:{percent}%")
        self.label.set_text(f"{percent}%")
        if self.zoom == 1:
            element_id = self.viewport.html_id
            ui.run_javascript(
                f"document.getElementById({element_id!r})?.scrollTo({{left:0,top:0}})"
            )
