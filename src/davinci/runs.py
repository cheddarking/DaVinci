"""Session-local orchestration, with optional metadata-only terminal history.

Adapters must cooperate with cancellation and close promptly. A stream succeeds only
when it yields exactly one final complete event, then ends. Content is session-only:
no request, attachment, adapter status or response text is written to disk.
"""

import asyncio
import inspect
import json
import math
import os
import re
import tempfile
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from uuid import uuid4

from davinci.agent import AgentAdapter, AgentEvent, AgentRequest

MAX_TEXT_LENGTH = 100_000
MAX_HISTORY_ENTRIES = 100
MAX_HISTORY_BYTES = 256_000
MAX_EVENTS = 10_000
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")
_ERRORS = {
    "failed": "The run failed. Please try again.",
    "cancelled": "The run was cancelled.",
    "timed_out": "The run exceeded its time limit.",
}
_TERMINAL = {"completed", *_ERRORS}
EventCallback = Callable[[AgentEvent], Awaitable[None] | None]


@dataclass(frozen=True)
class RunRecord:
    id: str
    conversation_id: str
    state: str
    started_at: float
    finished_at: float | None = None
    status: str = ""
    error: str = ""
    text: str = ""
    progress: float | None = None
    attempt: int = 1
    retry_of: str | None = None


class _InvalidStream(Exception):
    pass


class RunController:
    """One active run; explicit retries only. Snapshots cannot mutate controller state.

    Concurrent sends and clearing history during a run raise RuntimeError. Retry
    targets must be retained terminal runs in the same conversation. Persistence
    failures do not change a run's outcome; persistence_error is safe to display.
    """

    def __init__(
        self,
        adapter: AgentAdapter,
        timeout_seconds: float = 30,
        history_path: Path | None = None,
    ):
        self.adapter = adapter
        self.set_timeout(timeout_seconds)
        self.history_path = Path(history_path) if history_path is not None else None
        self.persistence_error: str | None = None
        self._active: RunRecord | None = None
        self._history: list[RunRecord] = []
        self._task: asyncio.Task | None = None
        self._cancel_requested = False
        self._load()

    @property
    def active(self) -> RunRecord | None:
        return self._active

    @property
    def history(self) -> list[RunRecord]:
        return list(self._history)

    def set_timeout(self, seconds: float) -> None:
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
            raise ValueError("Timeout must be a finite positive number.")
        if not math.isfinite(seconds) or seconds <= 0:
            raise ValueError("Timeout must be a finite positive number.")
        self.timeout_seconds = float(seconds)

    def cancel(self) -> None:
        if self._task is not None and not self._task.done() and not self._cancel_requested:
            self._cancel_requested = True
            self._task.cancel()

    def clear_history(self) -> None:
        if self.active is not None:
            raise RuntimeError("Cannot clear history during an active run.")
        self._history.clear()
        self._persist()

    async def run(
        self,
        request: AgentRequest,
        on_event: EventCallback | None = None,
        *,
        retry_of: str | None = None,
    ) -> RunRecord:
        if self.active is not None:
            raise RuntimeError("A run is already active.")
        if not isinstance(request.conversation_id, str) or not _TOKEN.fullmatch(
            request.conversation_id
        ):
            raise ValueError("Conversation ID must be an opaque token.")
        previous = next((r for r in self._history if r.id == retry_of), None)
        if retry_of is not None and (
            previous is None or previous.conversation_id != request.conversation_id
        ):
            raise ValueError("Retry target must be a retained run in this conversation.")
        self._active = RunRecord(
            uuid4().hex,
            request.conversation_id,
            "running",
            time.time(),
            status="Running",
            attempt=previous.attempt + 1 if previous else 1,
            retry_of=retry_of,
        )
        self._cancel_requested = False
        self._task = asyncio.create_task(self._consume(request, on_event))
        state = "completed"
        deadline = asyncio.timeout(self.timeout_seconds)
        try:
            async with deadline:
                await self._task
            if deadline.expired():
                state = "timed_out"
            elif self._cancel_requested or self._task.cancelling():
                state = "cancelled"
        except asyncio.CancelledError:
            state = "timed_out" if deadline.expired() else "cancelled"
        except Exception:
            # Never expose exception strings, reprs, provider error payloads or keys.
            if deadline.expired():
                state = "timed_out"
            elif self._cancel_requested or self._task.cancelling():
                state = "cancelled"
            else:
                state = "failed"
        finally:
            record = replace(
                self._active,
                state=state,
                status=state.replace("_", " ").capitalize(),
                finished_at=time.time(),
                error=_ERRORS.get(state, ""),
            )
            self._history.append(record)
            self._history = self._history[-MAX_HISTORY_ENTRIES:]
            self._task = None
            self._active = None
            self._persist()
        return record

    async def _consume(self, request: AgentRequest, callback: EventCallback | None) -> None:
        stream = self.adapter.run(request)
        complete = False
        count = 0
        try:
            async for event in stream:
                count += 1
                if count > MAX_EVENTS or complete:
                    raise _InvalidStream()
                self._validate(event)
                record = self._active
                if event.kind == "error":
                    # Adapter error content is untrusted, including for callbacks.
                    if callback is not None:
                        result = callback(AgentEvent("error", _ERRORS["failed"]))
                        if inspect.isawaitable(result):
                            await result
                    raise _InvalidStream()
                if event.kind == "text":
                    remaining = MAX_TEXT_LENGTH - len(record.text)
                    self._active = replace(record, text=record.text + event.content[:remaining])
                    if len(event.content) > remaining:
                        raise _InvalidStream()
                elif event.kind == "status":
                    self._active = replace(record, status=event.content[:1000])
                elif event.kind == "progress":
                    if record.progress is not None and event.progress < record.progress:
                        raise _InvalidStream()
                    self._active = replace(record, progress=event.progress)
                elif event.kind == "complete":
                    complete = True
                if callback is not None:
                    result = callback(event)
                    if inspect.isawaitable(result):
                        await result
            if not complete:
                raise _InvalidStream()
        finally:
            close = getattr(stream, "aclose", None)
            if close is not None:
                try:
                    await close()
                except Exception:
                    # Cleanup failures must not overwrite cancellation/timeout.
                    if not asyncio.current_task().cancelling():
                        raise

    @staticmethod
    def _validate(event: AgentEvent) -> None:
        if not isinstance(event, AgentEvent) or event.kind not in {
            "status",
            "text",
            "complete",
            "progress",
            "artifact",
            "error",
        }:
            raise _InvalidStream()
        if not isinstance(event.content, str):
            raise _InvalidStream()
        if event.kind == "progress":
            value = event.progress
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not 0 <= value <= 1
            ):
                raise _InvalidStream()
        elif event.progress is not None:
            raise _InvalidStream()
        if event.kind == "artifact":
            if not isinstance(event.artifact_id, str) or not _TOKEN.fullmatch(event.artifact_id):
                raise _InvalidStream()
        elif event.artifact_id is not None:
            raise _InvalidStream()

    def _persist(self) -> None:
        if self.history_path is None:
            return
        temporary = None
        try:
            self.history_path.parent.mkdir(parents=True, exist_ok=True)
            # Deliberately exclude even adapter output: demos can echo full prompts.
            rows = [asdict(replace(r, text="", status="")) for r in self._history]
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.history_path.parent, delete=False
            ) as handle:
                temporary = handle.name
                json.dump(rows, handle, allow_nan=False)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.history_path)
            self.persistence_error = None
        except (OSError, ValueError, TypeError):
            self.persistence_error = "Run history could not be saved."
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass

    def _load(self) -> None:
        if self.history_path is None:
            return
        try:
            with self.history_path.open("rb") as handle:
                data = handle.read(MAX_HISTORY_BYTES + 1)
            if len(data) > MAX_HISTORY_BYTES:
                raise ValueError()
            rows = json.loads(data)
            if not isinstance(rows, list):
                raise ValueError()
            records = []
            for row in rows[-MAX_HISTORY_ENTRIES:]:
                record = RunRecord(**row)
                if (
                    record.state not in _TERMINAL
                    or any(
                        not isinstance(token, str) or not _TOKEN.fullmatch(token)
                        for token in (record.id, record.conversation_id)
                    )
                    or (
                        record.retry_of is not None
                        and (
                            not isinstance(record.retry_of, str)
                            or not _TOKEN.fullmatch(record.retry_of)
                        )
                    )
                    or type(record.attempt) is not int
                    or not 1 <= record.attempt <= 1_000_000
                    or any(
                        isinstance(value, bool)
                        or not isinstance(value, (int, float))
                        or not math.isfinite(value)
                        for value in (record.started_at, record.finished_at)
                    )
                    or record.finished_at < record.started_at
                ):
                    raise ValueError()
                if record.progress is not None:
                    self._validate(AgentEvent("progress", progress=record.progress))
                records.append(
                    replace(record, text="", status="", error=_ERRORS.get(record.state, ""))
                )
            self._history = records
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, _InvalidStream, RecursionError):
            self.persistence_error = "Run history could not be loaded."
            self._history = []
