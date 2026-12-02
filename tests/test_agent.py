import asyncio

import pytest

from davinci.agent import AgentRequest, DemoAgent, GenerationSettings, Message


def request():
    return AgentRequest("test", (Message("user", "A glass tower"),), GenerationSettings("4:3"))


def test_demo_contract_and_honest_output():
    async def collect():
        return [event async for event in DemoAgent().run(request())]

    events = asyncio.run(collect())
    assert [e.kind for e in events] == ["status", "text", "complete"]
    text = events[1].content
    assert "A glass tower" in text
    assert "4:3" in text
    assert "not an AI result" in text
    assert "does not generate" in text


def test_cancellation_propagates_without_output():
    async def scenario():
        stream = DemoAgent().run(request())
        assert (await anext(stream)).kind == "status"
        pending = asyncio.create_task(anext(stream))
        await asyncio.sleep(0)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        await stream.aclose()

    asyncio.run(scenario())
