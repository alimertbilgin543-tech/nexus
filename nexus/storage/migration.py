"""One-time, restart-safe imports from Nexus JSON files into SQLite."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import uuid4

from nexus.storage.db import Database
from nexus.storage.repositories import Repository

Importer = Callable[[Repository, Any], None]


def _read_json(path: str) -> Any:
    with open(path, encoding="utf-8") as source:
        return json.load(source)


def _backup(path: str) -> None:
    if not os.path.isfile(path):
        return
    base = path + ".bak"
    candidate = base
    suffix = 1
    while os.path.exists(candidate):
        candidate = f"{base}.{suffix}"
        suffix += 1
    os.replace(path, candidate)


def _migration_done(database: Database, key: str) -> bool:
    row = database.connection().execute(
        "SELECT 1 FROM migration_state WHERE migration_key=?", (key,)
    ).fetchone()
    return row is not None


def _mark_done(database: Database, key: str) -> None:
    with database.transaction() as connection:
        connection.execute(
            "INSERT OR IGNORE INTO migration_state(migration_key,completed_at) "
            "VALUES(?,strftime('%Y-%m-%dT%H:%M:%S','now','localtime'))", (key,)
        )


def migrate_undo_log(database: Database) -> None:
    """Create the file undo log once and record the schema migration marker."""
    key = "schema:file-undo-log-v1"
    if _migration_done(database, key):
        return
    with database.transaction() as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS undo_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                tool_name TEXT NOT NULL,
                target_path TEXT NOT NULL,
                backup_path TEXT,
                previous_sha256 TEXT,
                new_sha256 TEXT NOT NULL,
                created INTEGER NOT NULL DEFAULT 0,
                backup_skipped INTEGER NOT NULL DEFAULT 0,
                backup_size INTEGER NOT NULL DEFAULT 0,
                undone INTEGER NOT NULL DEFAULT 0
            )"""
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS undo_log_latest ON undo_log(undone,id DESC)"
        )
        connection.execute(
            "INSERT OR IGNORE INTO migration_state(migration_key,completed_at) "
            "VALUES(?,strftime('%Y-%m-%dT%H:%M:%S','now','localtime'))",
            (key,),
        )


def _import_history(repository: Repository, value: Any) -> None:
    if isinstance(value, dict):
        conversations = value.get("conversations", [])
        messages = value.get("messages", [])
        active = value.get("active_conversation_id")
    elif isinstance(value, list):
        conversations = []
        messages = value
        active = None
    else:
        return
    known: set[str] = set()
    if isinstance(conversations, list):
        for item in conversations:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            identifier = str(item["id"])
            repository.create_conversation(
                title=str(item.get("title", "Yeni sohbet")),
                summary=str(item.get("summary", "")), conversation_id=identifier,
                created_at=str(item.get("created_at") or "") or None,
                pinned=bool(item.get("pinned", False)),
            )
            known.add(identifier)
    legacy_default: str | None = None
    if isinstance(messages, list):
        for message in messages:
            if not isinstance(message, dict):
                continue
            role = str(message.get("role", ""))
            content = str(message.get("content", ""))
            if role not in {"user", "assistant", "tool", "system"}:
                continue
            identifier = str(message.get("conversation_id") or "")
            if not identifier:
                if legacy_default is None:
                    legacy_default = uuid4().hex
                    repository.create_conversation("Önceki sohbet", conversation_id=legacy_default)
                    known.add(legacy_default)
                identifier = legacy_default
            if identifier not in known:
                repository.create_conversation("Önceki sohbet", conversation_id=identifier)
                known.add(identifier)
            repository.database.connection().execute(
                "INSERT INTO messages(conversation_id,role,content,timestamp,tool_name) VALUES(?,?,?,?,?)",
                (identifier, role, content, str(message.get("timestamp") or ""), message.get("tool_name")),
            )
    if active and repository.get_conversation(str(active)):
        repository.set_setting("active_conversation_id", str(active))


def _import_memory(repository: Repository, value: Any) -> None:
    if not isinstance(value, dict):
        return
    profile = value.get("profile", value)
    if isinstance(profile, dict):
        clean_profile = dict(profile)
        notes = clean_profile.pop("system_notes", [])
        if isinstance(notes, list):
            for note in notes:
                if isinstance(note, str) and note.strip():
                    repository.save_note(note.strip())
        repository.set_setting("profile", clean_profile)


def _import_settings(repository: Repository, value: Any) -> None:
    if isinstance(value, dict):
        repository.set_setting("app_settings", value)


def migrate_legacy_json(
    database: Database, history_path: str, memory_path: str, settings_path: str,
) -> None:
    """Import each legacy file once and rename it only after its transaction succeeds."""
    repository = Repository(database)
    imports: tuple[tuple[str, str, Importer], ...] = (
        ("history", history_path, _import_history),
        ("memory", memory_path, _import_memory),
        ("settings", settings_path, _import_settings),
    )
    for name, raw_path, importer in imports:
        path = str(Path(raw_path).expanduser().resolve())
        if not os.path.isfile(path):
            search_dirs = [os.getcwd(), str(Path(__file__).resolve().parents[2])]
            if getattr(sys, "frozen", False):
                search_dirs.append(os.path.dirname(os.path.abspath(sys.executable)))
            for directory in dict.fromkeys(search_dirs):
                candidate = os.path.join(directory, os.path.basename(path))
                if os.path.isfile(candidate):
                    path = os.path.realpath(candidate)
                    break
        key = f"legacy-json:{name}:{path}"
        if _migration_done(database, key):
            try:
                _backup(path)
            except OSError as exc:
                print(f"[TAŞIMA] Eski JSON yedeği oluşturulamadı ({path}): {exc}", file=sys.stderr)
            continue
        if not os.path.isfile(path):
            continue
        try:
            value = _read_json(path)
            with database.transaction():
                importer(repository, value)
                _mark_done(database, key)
        except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
            print(f"[TAŞIMA] Eski JSON içe aktarılamadı ({path}): {exc}", file=sys.stderr)
            continue
        try:
            _backup(path)
        except OSError as exc:
            print(f"[TAŞIMA] İçe aktarılan JSON yedeklenemedi ({path}): {exc}", file=sys.stderr)
