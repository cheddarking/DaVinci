from davinci.agent import GenerationSettings, Message
from davinci.art import ARTWORKS
from davinci.state import StudioState


def test_blank_prompt_is_ignored():
    state = StudioState(draft="  \n ")
    assert state.begin() is None
    assert not state.busy
    assert state.active.messages == []


def test_request_is_a_snapshot_with_settings():
    state = StudioState(draft="  A blue sculpture  ")
    state.settings = GenerationSettings("16:9", "Illustration")
    request = state.begin()
    assert request is not None
    assert request.messages == (Message("user", "A blue sculpture"),)
    assert request.settings == GenerationSettings("16:9", "Illustration")
    assert state.active.title == "A blue sculpture"
    assert state.draft == ""
    assert state.busy
    state.active.messages.append(Message("assistant", "Demo"))
    assert len(request.messages) == 1


def test_busy_state_blocks_duplicate_send_and_conversation_changes():
    state = StudioState(draft="An idea")
    assert state.begin() is not None
    state.draft = "Duplicate"
    assert state.begin() is None
    assert not state.new_conversation()
    assert not state.select_conversation(0)
    assert len(state.active.messages) == 1


def test_conversations_are_independent_and_title_is_stable():
    state = StudioState(draft="First idea")
    state.begin()
    state.busy = False
    first_id = state.active.id
    assert state.new_conversation()
    assert state.active.id != first_id
    assert not state.active.messages
    assert state.select_conversation(1)
    state.draft = "Follow-up"
    state.begin()
    assert state.active.id == first_id
    assert state.active.title == "First idea"
    assert len(state.active.messages) == 2


def test_invalid_selection_and_overlong_input_are_rejected():
    state = StudioState(draft="x" * 10001)
    assert state.begin() is None
    assert "10,000" in state.error
    assert not state.select_conversation(-1)
    assert not state.select_conversation(100)
    assert not state.busy


def test_state_is_per_window():
    left, right = StudioState(), StudioState()
    left.draft = "Private idea"
    left.begin()
    assert right.active.messages == []
    assert left.active.id != right.active.id


def test_bundled_artwork_exists():
    assert len(ARTWORKS) == 3
    for art in ARTWORKS:
        assert art.path.is_file()
        assert art.path.read_text().startswith("<svg")
