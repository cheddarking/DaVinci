import asyncio
import json
from dataclasses import FrozenInstanceError

import pytest

from davinci.agent import (
    AgentEvent,
    AgentRequest,
    AttachmentReference,
    GenerationSettings,
    Message,
)
from davinci.runs import MAX_HISTORY_ENTRIES, MAX_TEXT_LENGTH, RunController


def request():
    return AgentRequest(
        "conversation-1", (Message("user", "private prompt"),), GenerationSettings()
    )


class ScriptedAgent:
    def __init__(self, events):
        self.events = events
        self.closed = False

    async def run(self, request):
        try:
            for event in self.events:
                if isinstance(event, Exception):
                    raise event
                yield event
        finally:
            self.closed = True


class BlockingAgent:
    def __init__(self):
        self.started = asyncio.Event()
        self.cancelled = False
        self.closed = False

    async def run(self, request):
        try:
            yield AgentEvent("text", "partial")
            self.started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                self.cancelled = True
                raise
        finally:
            await asyncio.sleep(0)
            self.closed = True


def test_old_constructors_and_immutable_attachment():
    assert request().attachments == ()
    assert AgentEvent("text", "delta").progress is None
    attachment = AttachmentReference("attachment-1", "drawing.png", "image/png", 50)
    attached = AgentRequest("test", (), GenerationSettings(), (attachment,))
    assert attached.attachments == (attachment,)
    assert not hasattr(attachment, "path")
    with pytest.raises(FrozenInstanceError):
        attachment.size = 100


@pytest.mark.parametrize("asynchronous", [False, True])
def test_success_multiple_deltas_and_callbacks(asynchronous):
    async def scenario():
        events = [
            AgentEvent("status", "Working"),
            AgentEvent("progress", progress=0.2),
            AgentEvent("text", "first "),
            AgentEvent("artifact", artifact_id="art_123-abc"),
            AgentEvent("text", "second"),
            AgentEvent("progress", progress=1),
            AgentEvent("complete"),
        ]
        adapter = ScriptedAgent(events)
        controller = RunController(adapter)
        seen = []

        def callback(event):
            assert controller.active.state == "running"
            seen.append(event)

        async def async_callback(event):
            await asyncio.sleep(0)
            callback(event)

        record = await controller.run(request(), async_callback if asynchronous else callback)
        assert seen == events
        assert record.state == "completed"
        assert record.text == "first second"
        assert record.progress == 1
        assert record.error == ""
        assert record.finished_at >= record.started_at
        assert controller.active is None
        assert controller.history == [record]
        assert adapter.closed
        controller.history.clear()
        assert controller.history == [record]

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "events",
    [
        [],
        [AgentEvent("text", "partial")],
        [AgentEvent("complete"), AgentEvent("text", "late")],
        [AgentEvent("complete"), AgentEvent("complete")],
        [AgentEvent("unknown")],
        [object()],
        [AgentEvent("text", None)],
        [AgentEvent("progress")],
        [AgentEvent("progress", progress=-0.1)],
        [AgentEvent("progress", progress=1.1)],
        [AgentEvent("progress", progress=float("nan"))],
        [AgentEvent("progress", progress=float("inf"))],
        [AgentEvent("progress", progress=True)],
        [AgentEvent("progress", progress="0.5")],
        [AgentEvent("progress", progress=0.5), AgentEvent("progress", progress=0.4)],
        [AgentEvent("text", "wrong payload", progress=0.1)],
        [AgentEvent("text", artifact_id="art")],
        [AgentEvent("artifact")],
        [AgentEvent("artifact", artifact_id="../../secret")],
        [AgentEvent("artifact", artifact_id="/tmp/file")],
        [AgentEvent("artifact", artifact_id="https://example.com")],
        [AgentEvent("artifact", artifact_id="x" * 129)],
    ],
)
def test_invalid_streams_fail_and_close(events):
    async def scenario():
        adapter = ScriptedAgent(events)
        controller = RunController(adapter)
        record = await controller.run(request())
        assert record.state == "failed"
        assert controller.active is None
        assert adapter.closed

    asyncio.run(scenario())


@pytest.mark.parametrize("event_error", [False, True])
def test_unsafe_errors_are_sanitized_and_partial_text_retained(tmp_path, event_error):
    async def scenario():
        secret = "sk-very-secret Authorization: Bearer stolen private prompt"
        failure = AgentEvent("error", secret) if event_error else RuntimeError(secret)
        controller = RunController(
            ScriptedAgent([AgentEvent("text", "partial"), failure]),
            history_path=tmp_path / "history.json",
        )
        seen = []
        record = await controller.run(request(), seen.append)
        assert record.state == "failed"
        assert record.text == "partial"
        assert record.error == "The run failed. Please try again."
        assert secret not in repr(seen)
        persisted = controller.history_path.read_text()
        assert secret not in persisted
        assert "private prompt" not in persisted
        assert "partial" not in persisted
        assert controller.active is None

    asyncio.run(scenario())


def test_callback_exception_is_safe_and_closes():
    async def scenario():
        adapter = ScriptedAgent([AgentEvent("text", "partial"), AgentEvent("complete")])
        controller = RunController(adapter)

        def callback(event):
            raise RuntimeError("secret key")

        result = await controller.run(request(), callback)
        assert result.state == "failed"
        assert "secret" not in result.error
        assert adapter.closed

    asyncio.run(scenario())


def test_timeout_cancels_inflight_work_and_closes():
    async def scenario():
        adapter = BlockingAgent()
        controller = RunController(adapter, timeout_seconds=0.02)
        result = await controller.run(request())
        assert result.state == "timed_out"
        assert result.text == "partial"
        assert adapter.cancelled and adapter.closed
        assert controller.active is None
        controller.adapter = ScriptedAgent([AgentEvent("complete")])
        assert (await controller.run(request())).state == "completed"

    asyncio.run(scenario())


@pytest.mark.parametrize("external", [False, True])
def test_user_or_caller_cancellation(external):
    async def scenario():
        adapter = BlockingAgent()
        controller = RunController(adapter)
        task = asyncio.create_task(controller.run(request()))
        await adapter.started.wait()
        if external:
            task.cancel()
        else:
            controller.cancel()
            controller.cancel()  # repeated cancel must not interrupt cleanup
        result = await task
        assert result.state == "cancelled"
        assert result.text == "partial"
        assert adapter.cancelled and adapter.closed
        assert controller.active is None
        controller.cancel()  # harmless when idle

    asyncio.run(scenario())


def test_double_send_and_clear_during_run_are_rejected():
    async def scenario():
        adapter = BlockingAgent()
        controller = RunController(adapter)
        task = asyncio.create_task(controller.run(request()))
        await adapter.started.wait()
        active = controller.active
        with pytest.raises(RuntimeError, match="already active"):
            await controller.run(request())
        with pytest.raises(RuntimeError, match="active run"):
            controller.clear_history()
        assert controller.active is active
        controller.cancel()
        await task
        assert len(controller.history) == 1

    asyncio.run(scenario())


def test_explicit_retries_link_records_and_do_not_mutate_request():
    async def scenario():
        controller = RunController(ScriptedAgent([AgentEvent("complete")]))
        original_request = request()
        first = await controller.run(original_request)
        second = await controller.run(original_request, retry_of=first.id)
        third = await controller.run(original_request, retry_of=second.id)
        assert [r.attempt for r in controller.history] == [1, 2, 3]
        assert first.retry_of is None
        assert second.retry_of == first.id
        assert third.retry_of == second.id
        assert original_request == request()
        with pytest.raises(ValueError):
            await controller.run(request(), retry_of="missing")
        with pytest.raises(ValueError):
            await controller.run(
                AgentRequest("different", (), GenerationSettings()), retry_of=first.id
            )
        assert controller.active is None

    asyncio.run(scenario())


def test_persistence_is_metadata_only_capped_and_clearable(tmp_path):
    async def scenario():
        path = tmp_path / "nested" / "history.json"
        controller = RunController(
            ScriptedAgent(
                [
                    AgentEvent("status", "secret status"),
                    AgentEvent("text", "secret response"),
                    AgentEvent("complete"),
                ]
            ),
            history_path=path,
        )
        for _ in range(MAX_HISTORY_ENTRIES + 2):
            await controller.run(request())
        assert len(controller.history) == MAX_HISTORY_ENTRIES
        assert "secret" not in path.read_text()
        assert "private prompt" not in path.read_text()
        restored = RunController(controller.adapter, history_path=path)
        assert len(restored.history) == MAX_HISTORY_ENTRIES
        assert restored.history[-1].text == ""
        assert restored.history[-1].id == controller.history[-1].id
        retry = await restored.run(request(), retry_of=restored.history[-1].id)
        assert retry.attempt == 2
        restored.clear_history()
        assert restored.history == []
        assert json.loads(path.read_text()) == []
        assert list(path.parent.iterdir()) == [path]

    asyncio.run(scenario())


@pytest.mark.parametrize("data", ["not json", "{}", "[{}]", "[null]", "x" * 256001])
def test_corrupt_history_is_safe(tmp_path, data):
    path = tmp_path / "history.json"
    path.write_text(data)
    controller = RunController(ScriptedAgent([]), history_path=path)
    assert controller.history == []
    assert controller.persistence_error == "Run history could not be loaded."


@pytest.mark.parametrize(
    "field,value",
    [
        ("state", "running"),
        ("started_at", "secret"),
        ("progress", 2),
        ("attempt", True),
        ("id", "../bad"),
    ],
)
def test_invalid_persisted_record_is_rejected(tmp_path, field, value):
    async def scenario():
        path = tmp_path / "history.json"
        controller = RunController(ScriptedAgent([AgentEvent("complete")]), history_path=path)
        await controller.run(request())
        data = json.loads(path.read_text())
        data[0][field] = value
        path.write_text(json.dumps(data))
        restored = RunController(controller.adapter, history_path=path)
        assert restored.history == []
        assert restored.persistence_error is not None

    asyncio.run(scenario())


def test_persistence_failure_does_not_leave_busy(tmp_path):
    async def scenario():
        controller = RunController(ScriptedAgent([AgentEvent("complete")]), history_path=tmp_path)
        result = await controller.run(request())
        assert result.state == "completed"
        assert controller.active is None
        assert controller.persistence_error == "Run history could not be saved."

    asyncio.run(scenario())


def test_response_is_bounded():
    async def scenario():
        controller = RunController(ScriptedAgent([AgentEvent("text", "x" * (MAX_TEXT_LENGTH + 1))]))
        result = await controller.run(request())
        assert result.state == "failed"
        assert len(result.text) == MAX_TEXT_LENGTH

    asyncio.run(scenario())


@pytest.mark.parametrize("seconds", [0, -1, float("inf"), float("nan"), True, "1"])
def test_invalid_timeout(seconds):
    with pytest.raises(ValueError):
        RunController(ScriptedAgent([]), timeout_seconds=seconds)


@pytest.mark.parametrize("timeout", [False, True])
@pytest.mark.parametrize("cleanup_behavior", ["raise", "suppress"])
def test_cancellation_remains_terminal_if_adapter_mishandles_cleanup(timeout, cleanup_behavior):
    async def scenario():
        started = asyncio.Event()

        class Adapter:
            async def run(self, request):
                yield AgentEvent("text", "partial")
                started.set()
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    if cleanup_behavior == "raise":
                        raise RuntimeError("secret cleanup error") from None
                yield AgentEvent("complete")

        controller = RunController(Adapter(), timeout_seconds=0.02 if timeout else 30)
        task = asyncio.create_task(controller.run(request()))
        await started.wait()
        if not timeout:
            controller.cancel()
        result = await task
        assert result.state == ("timed_out" if timeout else "cancelled")
        assert result.text == "partial"
        assert "secret" not in result.error
        assert controller.active is None

    asyncio.run(scenario())


def test_slow_async_callback_is_cancellable_and_closes_stream():
    async def scenario():
        adapter = ScriptedAgent([AgentEvent("text", "partial"), AgentEvent("complete")])
        controller = RunController(adapter, timeout_seconds=0.02)
        interrupted = False

        async def callback(event):
            nonlocal interrupted
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                interrupted = True
                raise

        result = await controller.run(request(), callback)
        assert result.state == "timed_out"
        assert interrupted
        assert adapter.closed
        assert controller.active is None

    asyncio.run(scenario())


def test_provider_timeout_exception_is_failure_not_deadline():
    async def scenario():
        controller = RunController(ScriptedAgent([TimeoutError("secret")]))
        assert (await controller.run(request())).state == "failed"
        controller.set_timeout(5)
        assert controller.timeout_seconds == 5

    asyncio.run(scenario())
