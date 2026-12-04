"""Workspace persistence, managed uploads, and hostile-archive boundaries."""

import io
import json
import sqlite3
import stat
import zipfile

import pytest
from PIL import Image

from davinci import workspace
from davinci.agent import GenerationSettings, Message
from davinci.workspace import WorkspaceStore


@pytest.fixture
def store(tmp_path):
    instance = WorkspaceStore(tmp_path / "workspace")
    yield instance
    instance.close()


def raster(format="PNG", metadata=False):
    output = io.BytesIO()
    image = Image.new("RGB", (12, 8), "#102030")
    kwargs = {}
    if metadata:
        exif = Image.Exif()
        exif[0x010E] = "private metadata"
        kwargs["exif"] = exif
    image.save(output, format=format, **kwargs)
    return output.getvalue()


def zip_bytes(entries, compression=zipfile.ZIP_STORED):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=compression) as archive:
        for name, content in entries:
            archive.writestr(name, content)
    return output.getvalue()


def rewrite_archive(data, mutate):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    manifest = json.loads(entries["workspace.json"])
    mutate(manifest, entries)
    entries["workspace.json"] = json.dumps(manifest).encode()
    return zip_bytes(entries.items())


def test_restart_and_typed_records(tmp_path):
    root = tmp_path / "saved"
    store = WorkspaceStore(root)
    conversation = store.create_conversation("Exploration")
    messages = (Message("user", "A question"), Message("assistant", "An answer"))
    settings = GenerationSettings("16:9", "Illustration")
    store.save_messages(conversation.id, messages, settings)
    media = store.import_file("notes.md", "Hello café".encode(), conversation.id)
    store.set_favorite(media.id, True)
    store.close()
    store.close()
    reopened = WorkspaceStore(root)
    try:
        record = reopened.get_conversation(conversation.id)
        assert record.messages == messages
        assert isinstance(record.messages, tuple)
        assert record.settings == settings
        assert isinstance(record.messages[0], Message)
        assert reopened.read_text(media.id) == "Hello café"
        assert reopened.get_media(media.id).favorite
        assert (root / "workspace.sqlite3").is_file()
        with sqlite3.connect(root / "workspace.sqlite3") as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == 1
    finally:
        reopened.close()


def test_conversation_crud_search_archive_duplicate(store):
    record = store.create_conversation()
    store.rename_conversation(record.id, "Topic ' OR 1=1 --")
    store.save_messages(record.id, [Message("user", "Hidden needle")])
    assert store.list_conversations(search="NEEDLE")[0].id == record.id
    assert store.list_conversations(search="' OR 1=1 --")[0].id == record.id
    duplicate = store.duplicate_conversation(record.id)
    assert duplicate.id != record.id
    assert duplicate.messages == store.get_conversation(record.id).messages
    assert duplicate.settings == record.settings
    store.archive_conversation(record.id)
    assert [r.id for r in store.list_conversations()] == [duplicate.id]
    assert len(store.list_conversations(include_archived=True)) == 2
    store.archive_conversation(record.id, False)
    assert len(store.list_conversations()) == 2
    exported = json.loads(store.export_conversation(record.id))
    assert exported["messages"] == [{"role": "user", "content": "Hidden needle"}]
    store.delete_conversation(record.id)
    with pytest.raises(KeyError):
        store.get_conversation(record.id)


@pytest.mark.parametrize("name", ["", "  ", "x\n", "x" * 256, 12])
def test_bad_titles(store, name):
    with pytest.raises(ValueError):
        store.create_conversation(name)
    assert store.list_conversations() == []


def test_invalid_messages_do_not_replace_history(store):
    record = store.create_conversation()
    store.save_messages(record.id, [Message("user", "keep")])
    for messages, settings in [
        ([Message("system", "bad")], None),
        ([Message("user", "\x00")], None),
        ([{"role": "user", "content": "bad"}], None),
        ([], GenerationSettings("wrong", "Editorial")),
    ]:
        with pytest.raises(ValueError):
            store.save_messages(record.id, messages, settings)
        assert store.get_conversation(record.id).messages == (Message("user", "keep"),)


@pytest.mark.parametrize("extension,format", [("png", "PNG"), ("jpg", "JPEG"), ("webp", "WEBP")])
def test_raster_metadata_sanitization(store, extension, format):
    record = store.import_file("photo." + extension, raster(format, metadata=True))
    assert record.kind == "image"
    assert (record.width, record.height) == (12, 8)
    with Image.open(store.media_path(record.id)) as image:
        assert not image.getexif()
        assert "exif" not in image.info
    with pytest.raises(ValueError):
        store.read_text(record.id)


@pytest.mark.parametrize(
    "name,data",
    [
        ("../a.txt", b"hi"),
        ("/a.txt", b"hi"),
        ("a\\b.txt", b"hi"),
        ("a.svg", b"<svg/>"),
        ("a.html", b"<script/>"),
        ("a.png", b"broken"),
        ("a.jpg", raster()),
        ("a.txt", b"\xff"),
        ("a.txt", b"a\x00b"),
        ("empty.txt", b""),
    ],
)
def test_rejected_uploads(store, name, data):
    with pytest.raises(ValueError):
        store.import_file(name, data)
    assert store.list_media() == []
    assert list((store.root / "media").iterdir()) == []


def test_upload_limits(store, monkeypatch):
    monkeypatch.setattr(workspace, "MAX_FILE_BYTES", 10)
    with pytest.raises(ValueError):
        store.import_file("a.txt", b"x" * 11)
    monkeypatch.setattr(workspace, "MAX_FILE_BYTES", 10000)
    monkeypatch.setattr(workspace, "MAX_PIXELS", 20)
    with pytest.raises(ValueError):
        store.import_file("a.png", raster())


def test_media_crud_filters_and_detach(store):
    conversation = store.create_conversation()
    text = store.import_file("data.json", b'{"answer":42}', conversation.id)
    image = store.import_file("pic.png", raster())
    store.set_favorite(text.id, True)
    store.update_media(text.id, name="renamed.json", notes="a searchable note")
    assert store.list_media(favorites_only=True)[0].id == text.id
    assert store.list_media(kind="image")[0].id == image.id
    assert store.list_media(conversation_id=conversation.id)[0].id == text.id
    assert store.list_media(search="SEARCHABLE")[0].id == text.id
    assert store.list_media(search="renamed")[0].id == text.id
    assert store.read_text(text.id) == '{"answer":42}'
    with pytest.raises(ValueError):
        store.update_media(text.id, name="not.svg")
    store.delete_conversation(conversation.id)
    assert store.get_media(text.id).conversation_id is None
    path = store.media_path(text.id)
    store.remove_media(text.id)
    assert not path.exists()
    assert store.get_media(image.id)
    with pytest.raises(KeyError):
        store.media_path(text.id)
    with pytest.raises(KeyError):
        store.import_file("missing.txt", b"hi", "unknown")


def test_managed_paths_and_symlinks(store, tmp_path):
    outside = tmp_path / "private.txt"
    outside.write_text("private")
    record = store.import_file("a.txt", b"hello")
    path = store.media_path(record.id)
    path.unlink()
    path.symlink_to(outside)
    for operation in (store.media_path, store.read_text, store.remove_media):
        with pytest.raises(ValueError):
            operation(record.id)
    assert outside.read_text() == "private"
    assert store.get_media(record.id)
    with pytest.raises(KeyError):
        store.media_path("../private.txt")
    with pytest.raises(ValueError):
        WorkspaceStore(path)


def test_symlink_directory_and_database_rejected(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    (root / "media").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        WorkspaceStore(root)
    (root / "media").unlink()
    (root / "workspace.sqlite3").symlink_to(outside / "db")
    with pytest.raises(ValueError):
        WorkspaceStore(root)
    assert list(outside.iterdir()) == []


def test_integrity_check(store):
    record = store.import_file("a.txt", b"original")
    store.media_path(record.id).write_bytes(b"changed")
    with pytest.raises(ValueError):
        store.media_path(record.id)
    with pytest.raises(ValueError):
        store.export_archive()


def test_archive_roundtrip_append(store, tmp_path):
    conversation = store.create_conversation("Original")
    store.save_messages(
        conversation.id, [Message("assistant", "Saved")], GenerationSettings("4:3", "Photography")
    )
    store.archive_conversation(conversation.id)
    text = store.import_file("text.md", b"hello", conversation.id)
    store.set_favorite(text.id, True)
    store.update_media(text.id, notes="Remember me")
    store.import_file("image.jpg", raster("JPEG"))
    data = store.export_archive()
    destination = WorkspaceStore(tmp_path / "destination")
    try:
        assert destination.import_archive(data) == {"conversations": 1, "media": 2}
        first = destination.list_conversations(include_archived=True)[0]
        assert first.id != conversation.id
        assert first.archived
        assert first.messages == (Message("assistant", "Saved"),)
        assert first.settings == GenerationSettings("4:3", "Photography")
        imported = destination.list_media(kind="text")[0]
        assert imported.conversation_id == first.id
        assert imported.notes == "Remember me" and imported.favorite
        assert destination.read_text(imported.id) == "hello"
        assert destination.import_archive(data) == {"conversations": 1, "media": 2}
        assert len(destination.list_media()) == 4
        assert len(destination.list_conversations(include_archived=True)) == 2
    finally:
        destination.close()


@pytest.mark.parametrize(
    "bad_name",
    ["../escape", "/absolute", "media/../../escape", "media\\escape", "./relative", "unexpected"],
)
def test_archive_unsafe_names_no_mutation(store, bad_name):
    before = store.create_conversation("keep")
    data = store.export_archive()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = [(name, archive.read(name)) for name in archive.namelist()]
    entries.append((bad_name, b"bad"))
    with pytest.raises(ValueError):
        store.import_archive(zip_bytes(entries))
    assert [r.id for r in store.list_conversations()] == [before.id]


def test_zip_symlink_duplicate_count_ratio_limits(store, monkeypatch):
    manifest = b'{"version": 1, "conversations": [], "media": []}'
    link = zipfile.ZipInfo("media/link")
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(ValueError):
        store.import_archive(zip_bytes([("workspace.json", manifest), (link, b"/etc/passwd")]))
    with pytest.warns(UserWarning):
        duplicate = zip_bytes([("workspace.json", manifest), ("workspace.json", manifest)])
    with pytest.raises(ValueError):
        store.import_archive(duplicate)
    bomb = zip_bytes([("workspace.json", b"x" * 100000)], zipfile.ZIP_DEFLATED)
    with pytest.raises(ValueError):
        store.import_archive(bomb)
    monkeypatch.setattr(workspace, "MAX_ARCHIVE_ENTRIES", 1)
    with pytest.raises(ValueError):
        store.import_archive(zip_bytes([("workspace.json", manifest), ("other", b"x")]))
    monkeypatch.setattr(workspace, "MAX_ARCHIVE_BYTES", 4)
    with pytest.raises(ValueError):
        store.import_archive(b"12345")


@pytest.mark.parametrize(
    "mutation",
    [
        lambda m, e: m.update(version=99),
        lambda m, e: m["media"][0].update(sha256="wrong"),
        lambda m, e: m["media"][0].update(conversation_id="unknown"),
        lambda m, e: m["media"][0].update(name="../escape.txt"),
        lambda m, e: m["conversations"][0].update(archived="false"),
        lambda m, e: m["conversations"][0].update(created_at=float("nan")),
        lambda m, e: m["conversations"][0].update(
            settings={"aspect_ratio": "bad", "style": "Editorial"}
        ),
        lambda m, e: e.update({"media/" + m["media"][0]["id"]: b"changed"}),
    ],
)
def test_archive_corruption_is_atomic(store, mutation):
    conversation = store.create_conversation("Keep")
    store.import_file("a.txt", b"original", conversation.id)
    original = store.export_archive()
    before = sorted(p.name for p in (store.root / "media").iterdir())
    with pytest.raises(ValueError):
        store.import_archive(rewrite_archive(original, mutation))
    assert len(store.list_conversations()) == 1
    assert len(store.list_media()) == 1
    assert sorted(p.name for p in (store.root / "media").iterdir()) == before


def test_transaction_failure_cleans_new_files(store, monkeypatch):
    conversation = store.create_conversation("Keep")
    store.import_file("a.txt", b"original", conversation.id)
    archive = store.export_archive()
    before = sorted(p.name for p in (store.root / "media").iterdir())

    def fail(record):
        raise sqlite3.IntegrityError("injected failure")

    monkeypatch.setattr(store, "_insert_media", fail)
    with pytest.raises(sqlite3.IntegrityError):
        store.import_archive(archive)
    assert len(store.list_conversations()) == 1
    assert len(store.list_media()) == 1
    assert sorted(p.name for p in (store.root / "media").iterdir()) == before
    with pytest.raises(sqlite3.IntegrityError):
        store.import_file("b.txt", b"new")
    assert sorted(p.name for p in (store.root / "media").iterdir()) == before


def test_bad_zip_and_oversized_entries(store, monkeypatch):
    with pytest.raises(ValueError):
        store.import_archive(b"not a zip")
    data = store.export_archive()
    monkeypatch.setattr(workspace, "MAX_FILE_BYTES", 2)
    with pytest.raises(ValueError):
        store.import_archive(data)


def test_conversation_payload_and_iterator_bounds(store, monkeypatch):
    record = store.create_conversation()
    monkeypatch.setattr(workspace, "MAX_MESSAGES", 2)

    def endless():
        while True:
            yield Message("user", "x")

    with pytest.raises(ValueError, match="Too many messages"):
        store.save_messages(record.id, endless())
    monkeypatch.setattr(workspace, "MAX_FILE_BYTES", 50)
    with pytest.raises(ValueError, match="too large"):
        store.save_messages(record.id, [Message("user", "x" * 40)])
    assert store.get_conversation(record.id).messages == ()


def test_closed_store(store):
    store.close()
    with pytest.raises(ValueError):
        store.list_media()


def test_two_instances_observe_committed_changes(tmp_path):
    first = WorkspaceStore(tmp_path / "shared")
    second = WorkspaceStore(tmp_path / "shared")
    try:
        record = first.create_conversation("Shared")
        assert second.get_conversation(record.id).title == "Shared"
        second.rename_conversation(record.id, "Updated")
        assert first.get_conversation(record.id).title == "Updated"
    finally:
        first.close()
        second.close()
