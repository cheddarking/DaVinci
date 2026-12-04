"""Explicit, local SQLite workspace with bounded, managed media storage.

Not a static-file server: callers must resolve an individual media ID. Instances
may share a root; UI/session state remains outside this module.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import sqlite3
import stat
import threading
import time
import uuid
import warnings
import zipfile
import zlib
from dataclasses import asdict, dataclass
from itertools import islice
from pathlib import Path, PurePosixPath
from typing import Literal

from PIL import Image, UnidentifiedImageError

from .agent import GenerationSettings, Message

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 24_000_000
MAX_ARCHIVE_BYTES = 100 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 1000
MAX_ARCHIVE_RATIO = 200
MAX_MESSAGES = 10_000
MAX_TEXT_CHARS = 2_000_000
_ID = re.compile(r"[0-9a-f]{32}\Z")


@dataclass(frozen=True)
class ConversationRecord:
    id: str
    title: str
    created_at: float
    updated_at: float
    archived: bool
    messages: tuple[Message, ...]
    settings: GenerationSettings


@dataclass(frozen=True)
class MediaRecord:
    id: str
    name: str
    kind: Literal["image", "text"]
    mime_type: str
    size: int
    sha256: str
    created_at: float
    conversation_id: str | None
    favorite: bool
    notes: str
    width: int | None
    height: int | None


def _label(value: str, *, filename: bool = False) -> str:
    if not isinstance(value, str):
        raise ValueError("Expected a name or title")
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("Name/title cannot contain control characters")
    value = value.strip()
    if not value or len(value) > 255:
        raise ValueError("Name/title must contain 1–255 printable characters")
    if filename and ("/" in value or "\\" in value or value in {".", ".."}):
        raise ValueError("File names cannot contain paths")
    value.encode("utf-8")
    return value


def _text(value: str) -> str:
    if not isinstance(value, str) or len(value) > MAX_TEXT_CHARS or "\x00" in value:
        raise ValueError("Invalid or oversized text")
    value.encode("utf-8")
    return value


def _payload(messages, settings) -> tuple[str, str]:
    messages = tuple(islice(messages, MAX_MESSAGES + 1))
    if len(messages) > MAX_MESSAGES:
        raise ValueError("Too many messages")
    fragments = []
    total = 2
    for message in messages:
        if not isinstance(message, Message) or message.role not in {"user", "assistant"}:
            raise ValueError("Invalid message")
        _text(message.content)
        fragment = json.dumps(asdict(message), ensure_ascii=False)
        total += len(fragment.encode("utf-8")) + (2 if fragments else 0)
        if total > MAX_FILE_BYTES:
            raise ValueError("Conversation is too large")
        fragments.append(fragment)
    if not isinstance(settings, GenerationSettings):
        raise ValueError("Invalid generation settings")
    if settings.aspect_ratio not in {"1:1", "4:3", "16:9"} or settings.style not in {
        "Editorial",
        "Photography",
        "Illustration",
    }:
        raise ValueError("Unsupported generation settings")
    encoded = "[" + ", ".join(fragments) + "]"
    return encoded, json.dumps(asdict(settings))


def _sanitize(name: str, data: bytes) -> tuple[bytes, str, str, int | None, int | None]:
    _label(name, filename=True)
    if not isinstance(data, bytes) or not data or len(data) > MAX_FILE_BYTES:
        raise ValueError("Empty or oversized file")
    suffix = Path(name).suffix.lower()
    if suffix in {".txt", ".md", ".json"}:
        try:
            _text(data.decode("utf-8"))
        except UnicodeError as exc:
            raise ValueError("Text files must be UTF-8") from exc
        mime = {".txt": "text/plain", ".md": "text/markdown", ".json": "application/json"}[suffix]
        return data, "text", mime, None, None
    formats = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
    if suffix not in formats:
        raise ValueError("Only PNG, JPEG, WebP, TXT, MD and JSON are supported")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                if image.format != formats[suffix]:
                    raise ValueError("Image format does not match its extension")
                width, height = image.size
                if width * height > MAX_PIXELS or width < 1 or height < 1:
                    raise ValueError("Image exceeds pixel limit")
                if getattr(image, "n_frames", 1) != 1:
                    raise ValueError("Animated images are not supported")
                image.load()
                # A new image has no EXIF, comments, ICC profiles or other metadata.
                mode = "RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB"
                clean = Image.new(mode, image.size)
                clean.paste(image.convert(mode))
                if formats[suffix] == "JPEG":
                    clean = clean.convert("RGB")
                output = io.BytesIO()
                clean.save(output, format=formats[suffix])
                result = output.getvalue()
                if len(result) > MAX_FILE_BYTES:
                    raise ValueError("Sanitized image exceeds file limit")
                return result, "image", Image.MIME[formats[suffix]], width, height
    except (
        UnidentifiedImageError,
        OSError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as exc:
        raise ValueError("Invalid or unsafe raster image") from exc


class WorkspaceStore:
    """A caller-selected root containing workspace.sqlite3 and media/<opaque ID>."""

    def __init__(self, root: Path):
        self.root = Path(os.path.abspath(root))
        self._lock = threading.RLock()
        self._closed = False
        self._check_ancestors(self.root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._media_dir = self.root / "media"
        self._check_ancestors(self._media_dir)
        self._media_dir.mkdir(exist_ok=True)
        db = self.root / "workspace.sqlite3"
        for suffix in ("", "-wal", "-shm", "-journal"):
            self._check_ancestors(Path(str(db) + suffix))
        self._db = sqlite3.connect(db, timeout=10, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        try:
            with self._db:
                self._db.execute("BEGIN IMMEDIATE")
                version = self._db.execute("PRAGMA user_version").fetchone()[0]
                if version > 1:
                    raise ValueError("Workspace schema is newer than this application")
                if version == 0:
                    self._db.execute("""CREATE TABLE conversations (
                        id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at REAL NOT NULL,
                        updated_at REAL NOT NULL, archived INTEGER NOT NULL DEFAULT 0,
                        messages TEXT NOT NULL, settings TEXT NOT NULL)""")
                    self._db.execute("""CREATE TABLE media (
                        id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL,
                        mime_type TEXT NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL,
                        created_at REAL NOT NULL, conversation_id TEXT REFERENCES conversations(id)
                        ON DELETE SET NULL, favorite INTEGER NOT NULL DEFAULT 0,
                        notes TEXT NOT NULL DEFAULT '', width INTEGER, height INTEGER)""")
                    self._db.execute("PRAGMA user_version = 1")
        except Exception:
            self._db.close()
            raise

    @staticmethod
    def _check_ancestors(path: Path):
        for item in (path, *path.parents):
            if item.is_symlink():
                raise ValueError("Workspace paths cannot contain symlinks")

    def _ready(self):
        if self._closed:
            raise ValueError("Workspace is closed")
        self._check_ancestors(self._media_dir)

    def _path(self, ident: str) -> Path:
        if not isinstance(ident, str) or not _ID.fullmatch(ident):
            raise ValueError("Invalid managed ID")
        self._ready()
        path = self._media_dir / ident
        self._check_ancestors(path)
        return path

    def _read(self, ident: str) -> bytes:
        path = self._path(ident)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE_BYTES:
                raise ValueError("Invalid managed file")
            data = stream.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise ValueError("Managed file exceeds limit")
        return data

    def _write(self, ident: str, data: bytes):
        fd = os.open(self._path(ident), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
        except BaseException:
            self._path(ident).unlink(missing_ok=True)
            raise

    @staticmethod
    def _conversation(row) -> ConversationRecord:
        return ConversationRecord(
            row["id"],
            row["title"],
            row["created_at"],
            row["updated_at"],
            bool(row["archived"]),
            tuple(Message(**m) for m in json.loads(row["messages"])),
            GenerationSettings(**json.loads(row["settings"])),
        )

    @staticmethod
    def _media(row) -> MediaRecord:
        values = dict(row)
        values["favorite"] = bool(values["favorite"])
        return MediaRecord(**values)

    def _row(self, table: str, ident: str):
        self._ready()
        # Table names only originate from fixed internal literals, never user input.
        row = self._db.execute(f"SELECT * FROM {table} WHERE id = ?", (ident,)).fetchone()
        if row is None:
            raise KeyError(ident)
        return row

    def create_conversation(self, title="Untitled exploration") -> ConversationRecord:
        title = _label(title)
        ident, now = uuid.uuid4().hex, time.time()
        messages, settings = _payload((), GenerationSettings())
        with self._lock, self._db:
            self._ready()
            self._db.execute(
                "INSERT INTO conversations VALUES (?, ?, ?, ?, ?, ?, ?)",
                (ident, title, now, now, 0, messages, settings),
            )
        return self.get_conversation(ident)

    def list_conversations(self, include_archived=False, search="") -> list[ConversationRecord]:
        search = _text(search).casefold()
        with self._lock:
            self._ready()
            rows = self._db.execute(
                "SELECT * FROM conversations WHERE (? OR archived = 0) "
                "ORDER BY updated_at DESC, id",
                (bool(include_archived),),
            ).fetchall()
            return [
                self._conversation(r)
                for r in rows
                if search in r["title"].casefold()
                or search in "".join(m["content"] for m in json.loads(r["messages"])).casefold()
            ]

    def get_conversation(self, id: str) -> ConversationRecord:
        with self._lock:
            return self._conversation(self._row("conversations", id))

    def rename_conversation(self, id: str, title: str):
        title = _label(title)
        with self._lock, self._db:
            self._row("conversations", id)
            self._db.execute(
                "UPDATE conversations SET title=?, updated_at=? WHERE id=?",
                (title, time.time(), id),
            )

    def duplicate_conversation(self, id: str) -> ConversationRecord:
        with self._lock, self._db:
            original = self.get_conversation(id)
            ident, now = uuid.uuid4().hex, time.time()
            messages, settings = _payload(original.messages, original.settings)
            self._db.execute(
                "INSERT INTO conversations VALUES (?, ?, ?, ?, ?, ?, ?)",
                (ident, original.title[:248] + " (copy)", now, now, 0, messages, settings),
            )
            return self.get_conversation(ident)

    def archive_conversation(self, id: str, archived=True):
        with self._lock, self._db:
            self._row("conversations", id)
            self._db.execute(
                "UPDATE conversations SET archived=?, updated_at=? WHERE id=?",
                (bool(archived), time.time(), id),
            )

    def delete_conversation(self, id: str):
        with self._lock, self._db:
            self._row("conversations", id)
            self._db.execute("DELETE FROM conversations WHERE id=?", (id,))

    def save_messages(self, id: str, messages, settings=None):
        with self._lock, self._db:
            current = self.get_conversation(id)
            encoded, configuration = _payload(
                messages, settings if settings is not None else current.settings
            )
            self._db.execute(
                "UPDATE conversations SET messages=?, settings=?, updated_at=? WHERE id=?",
                (encoded, configuration, time.time(), id),
            )

    def _insert_media(self, record: MediaRecord):
        self._db.execute(
            "INSERT INTO media VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            tuple(asdict(record).values()),
        )

    def import_file(self, name: str, data: bytes, conversation_id=None) -> MediaRecord:
        name = _label(name, filename=True)
        data, kind, mime, width, height = _sanitize(name, data)
        record = MediaRecord(
            uuid.uuid4().hex,
            name,
            kind,
            mime,
            len(data),
            hashlib.sha256(data).hexdigest(),
            time.time(),
            conversation_id,
            False,
            "",
            width,
            height,
        )
        with self._lock:
            self._ready()
            if conversation_id is not None:
                self._row("conversations", conversation_id)
            self._write(record.id, data)
            try:
                with self._db:
                    self._insert_media(record)
            except BaseException:
                self._path(record.id).unlink(missing_ok=True)
                raise
        return record

    def list_media(
        self, conversation_id=None, kind=None, search="", favorites_only=False
    ) -> list[MediaRecord]:
        if kind not in {None, "image", "text"}:
            raise ValueError("Invalid media kind")
        search = _text(search).casefold()
        with self._lock:
            self._ready()
            rows = self._db.execute(
                """SELECT * FROM media
                WHERE (? IS NULL OR conversation_id=?) AND (? IS NULL OR kind=?)
                AND (NOT ? OR favorite=1) ORDER BY created_at DESC, id""",
                (conversation_id, conversation_id, kind, kind, bool(favorites_only)),
            ).fetchall()
            return [
                self._media(r)
                for r in rows
                if search in r["name"].casefold() or search in r["notes"].casefold()
            ]

    def get_media(self, id: str) -> MediaRecord:
        with self._lock:
            return self._media(self._row("media", id))

    def media_path(self, id: str) -> Path:
        with self._lock:
            record = self.get_media(id)
            data = self._read(id)
            if len(data) != record.size or hashlib.sha256(data).hexdigest() != record.sha256:
                raise ValueError("Managed file integrity check failed")
            return self._path(id)

    def read_text(self, id: str) -> str:
        with self._lock:
            if self.get_media(id).kind != "text":
                raise ValueError("Media is not text")
            self.media_path(id)
            return self._read(id).decode("utf-8")

    def set_favorite(self, id: str, value):
        with self._lock, self._db:
            self._row("media", id)
            self._db.execute("UPDATE media SET favorite=? WHERE id=?", (bool(value), id))

    def update_media(self, id: str, *, name=None, notes=None):
        with self._lock, self._db:
            current = self.get_media(id)
            new_name = current.name if name is None else _label(name, filename=True)
            # Keep extensions consistent with the managed content type.
            if (
                name is not None
                and Path(new_name).suffix.lower() != Path(current.name).suffix.lower()
            ):
                raise ValueError("Renaming cannot change the file extension")
            self._db.execute(
                "UPDATE media SET name=?, notes=? WHERE id=?",
                (new_name, current.notes if notes is None else _text(notes), id),
            )

    def remove_media(self, id: str):
        with self._lock:
            self._row("media", id)
            path = self._path(id)  # Reject symlinks before changing the database.
            with self._db:
                self._db.execute("DELETE FROM media WHERE id=?", (id,))
            path.unlink(missing_ok=True)

    def export_conversation(self, id: str) -> str:
        return json.dumps(asdict(self.get_conversation(id)), ensure_ascii=False, indent=2)

    def export_archive(self) -> bytes:
        with self._lock:
            self._ready()
            with self._db:
                conversations = [
                    asdict(self._conversation(r))
                    for r in self._db.execute("SELECT * FROM conversations ORDER BY id").fetchall()
                ]
                media = [asdict(m) for m in self.list_media()]
                if len(media) + 1 > MAX_ARCHIVE_ENTRIES:
                    raise ValueError("Workspace exceeds archive entry limit")
                output = io.BytesIO()
                # Stored entries cannot trigger our own compression-ratio protection.
                with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
                    manifest = json.dumps(
                        {"version": 1, "conversations": conversations, "media": media},
                        ensure_ascii=False,
                    ).encode("utf-8")
                    total = len(manifest)
                    if total > MAX_FILE_BYTES:
                        raise ValueError("Archive manifest is too large")
                    archive.writestr("workspace.json", manifest)
                    for item in media:
                        self.media_path(item["id"])
                        data = self._read(item["id"])
                        total += len(data)
                        if total > MAX_ARCHIVE_BYTES:
                            raise ValueError("Workspace exceeds archive size limit")
                        archive.writestr("media/" + item["id"], data)
                result = output.getvalue()
                if len(result) > MAX_ARCHIVE_BYTES:
                    raise ValueError("Archive is too large")
                return result

    def import_archive(self, data: bytes) -> dict[str, int]:
        """Validate the entire ZIP before writing; append with remapped IDs."""
        if not isinstance(data, bytes) or len(data) > MAX_ARCHIVE_BYTES:
            raise ValueError("Archive is too large")
        try:
            conversations, media = self._validate_archive(data)
        except (
            KeyError,
            TypeError,
            AttributeError,
            UnicodeError,
            zipfile.BadZipFile,
            zlib.error,
            RuntimeError,
            NotImplementedError,
            OSError,
            OverflowError,
            RecursionError,
        ) as exc:
            raise ValueError("Invalid workspace archive") from exc
        written = []
        with self._lock:
            self._ready()
            try:
                with self._db:
                    for record in conversations:
                        messages, settings = _payload(record.messages, record.settings)
                        self._db.execute(
                            "INSERT INTO conversations VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (
                                record.id,
                                record.title,
                                record.created_at,
                                record.updated_at,
                                record.archived,
                                messages,
                                settings,
                            ),
                        )
                    for record, content in media:
                        self._write(record.id, content)
                        written.append(record.id)
                        self._insert_media(record)
            except BaseException:
                for ident in written:
                    self._path(ident).unlink(missing_ok=True)
                raise
        return {"conversations": len(conversations), "media": len(media)}

    def _validate_archive(self, data):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if not entries or len(entries) > MAX_ARCHIVE_ENTRIES:
                raise ValueError("Invalid archive entry count")
            names = set()
            total = 0
            for item in entries:
                name = item.filename
                path = PurePosixPath(name)
                mode = item.external_attr >> 16
                if (
                    name in names
                    or "\\" in name
                    or path.is_absolute()
                    or any(p in {".", ".."} for p in name.split("/"))
                    or item.is_dir()
                    or stat.S_ISLNK(mode)
                    or (stat.S_IFMT(mode) not in {0, stat.S_IFREG})
                    or item.flag_bits & 1
                    or item.file_size > MAX_FILE_BYTES
                    or item.file_size > max(1, item.compress_size) * MAX_ARCHIVE_RATIO
                ):
                    raise ValueError("Unsafe archive entry")
                names.add(name)
                total += item.file_size
                if total > MAX_ARCHIVE_BYTES:
                    raise ValueError("Archive expands beyond size limit")
            manifest = json.loads(archive.read("workspace.json"))
            if not isinstance(manifest, dict) or manifest.get("version") != 1:
                raise ValueError("Unsupported archive version")
            raw_conversations, raw_media = manifest["conversations"], manifest["media"]
            if not isinstance(raw_conversations, list) or not isinstance(raw_media, list):
                raise ValueError("Invalid archive records")
            if len(raw_conversations) + len(raw_media) > MAX_ARCHIVE_ENTRIES:
                raise ValueError("Too many archive records")
            mapping, conversations, media = {}, [], []
            for raw in raw_conversations:
                old = raw["id"]
                if not isinstance(old, str) or not _ID.fullmatch(old) or old in mapping:
                    raise ValueError("Invalid conversation ID")
                record = ConversationRecord(
                    uuid.uuid4().hex,
                    _label(raw["title"]),
                    self._timestamp(raw["created_at"]),
                    self._timestamp(raw["updated_at"]),
                    self._boolean(raw["archived"]),
                    tuple(Message(**m) for m in raw["messages"]),
                    GenerationSettings(**raw["settings"]),
                )
                _payload(record.messages, record.settings)
                mapping[old] = record.id
                conversations.append(record)
            expected = {"workspace.json"}
            for raw in raw_media:
                old = raw["id"]
                if not isinstance(old, str) or not _ID.fullmatch(old) or "media/" + old in expected:
                    raise ValueError("Invalid media ID")
                entry = "media/" + old
                expected.add(entry)
                original = archive.read(entry)
                if (
                    type(raw["size"]) is not int
                    or len(original) != raw["size"]
                    or hashlib.sha256(original).hexdigest() != raw["sha256"]
                ):
                    raise ValueError("Media checksum mismatch")
                name = _label(raw["name"], filename=True)
                content, kind, mime, width, height = _sanitize(name, original)
                if (raw["kind"], raw["mime_type"], raw["width"], raw["height"]) != (
                    kind,
                    mime,
                    width,
                    height,
                ):
                    raise ValueError("Media metadata mismatch")
                conversation = raw["conversation_id"]
                if conversation is not None and conversation not in mapping:
                    raise ValueError("Media references an unknown conversation")
                record = MediaRecord(
                    uuid.uuid4().hex,
                    name,
                    kind,
                    mime,
                    len(content),
                    hashlib.sha256(content).hexdigest(),
                    self._timestamp(raw["created_at"]),
                    mapping.get(conversation),
                    self._boolean(raw["favorite"]),
                    _text(raw["notes"]),
                    width,
                    height,
                )
                media.append((record, content))
            if names != expected:
                raise ValueError("Archive contains unexpected entries")
            return conversations, media

    @staticmethod
    def _timestamp(value):
        if type(value) not in {float, int} or not math.isfinite(value) or value < 0:
            raise ValueError("Invalid timestamp")
        return float(value)

    @staticmethod
    def _boolean(value):
        if type(value) is not bool:
            raise ValueError("Invalid boolean")
        return value

    def close(self):
        with self._lock:
            if not self._closed:
                self._db.close()
                self._closed = True
