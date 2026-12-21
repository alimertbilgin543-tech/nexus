"""Thread-local SQLite connections and the Nexus database schema."""

from __future__ import annotations

import os
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager


class Database:
    """Owns one SQLite connection per thread and initializes WAL-backed tables."""

    def __init__(self, path: str) -> None:
        self.path = os.path.abspath(os.path.expanduser(path))
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self._local = threading.local()
        self._initialization_lock = threading.RLock()
        self._initialize()

    def connection(self) -> sqlite3.Connection:
        connection = getattr(self._local, "connection", None)
        if connection is None:
            connection = sqlite3.connect(self.path, timeout=30.0)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 30000")
            connection.execute("PRAGMA journal_mode = WAL")
            self._local.connection = connection
        return connection

    @contextmanager
    def transaction(self, immediate: bool = True) -> Iterator[sqlite3.Connection]:
        connection = self.connection()
        owns_transaction = not connection.in_transaction
        if owns_transaction:
            connection.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
        try:
            yield connection
            if owns_transaction:
                connection.commit()
        except Exception:
            if owns_transaction:
                connection.rollback()
            raise

    def close_thread_connection(self) -> None:
        connection = getattr(self._local, "connection", None)
        if connection is not None:
            connection.close()
            del self._local.connection

    def backup_to(self, destination_path: str) -> str:
        """Write a consistent SQLite backup, including committed WAL data."""
        requested = str(destination_path).strip()
        if not requested:
            raise ValueError("Yedek dosyası yolu boş olamaz.")
        destination = os.path.abspath(os.path.expanduser(requested))
        if os.path.normcase(os.path.realpath(destination)) == os.path.normcase(os.path.realpath(self.path)):
            raise ValueError("Yedek dosyası veritabanının kendisi olamaz.")
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        target = sqlite3.connect(destination, timeout=30.0)
        try:
            self.connection().backup(target)
            target.commit()
        finally:
            target.close()
        return destination

    def _initialize(self) -> None:
        with self._initialization_lock:
            connection = self.connection()
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    pinned INTEGER NOT NULL DEFAULT 0,
                    active_branch INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS conversation_branches (
                    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    branch_number INTEGER NOT NULL,
                    messages_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(conversation_id, branch_number)
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    tool_name TEXT,
                    context_archived INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS messages_conversation_order
                    ON messages(conversation_id, id);
                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS prompt_templates (
                    name TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    arguments_json TEXT NOT NULL,
                    approval_result TEXT NOT NULL,
                    result_summary TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS audit_log_timestamp_order
                    ON audit_log(timestamp, id DESC);
                CREATE TABLE IF NOT EXISTS knowledge_documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    content_sha256 TEXT NOT NULL,
                    indexed_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS knowledge_chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    document_id INTEGER NOT NULL REFERENCES knowledge_documents(id) ON DELETE CASCADE,
                    chunk_index INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    UNIQUE(document_id, chunk_index)
                );
                CREATE INDEX IF NOT EXISTS knowledge_chunks_document
                    ON knowledge_chunks(document_id, chunk_index);
                CREATE TABLE IF NOT EXISTS chunk_embeddings (
                    chunk_id INTEGER NOT NULL REFERENCES knowledge_chunks(id) ON DELETE CASCADE,
                    model TEXT NOT NULL,
                    dim INTEGER NOT NULL CHECK(dim > 0),
                    vector BLOB NOT NULL,
                    PRIMARY KEY(chunk_id, model)
                );
                CREATE INDEX IF NOT EXISTS chunk_embeddings_model
                    ON chunk_embeddings(model, chunk_id);
                CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(
                    content, document_id UNINDEXED, chunk_index UNINDEXED,
                    content='knowledge_chunks', content_rowid='id'
                );
                CREATE TRIGGER IF NOT EXISTS knowledge_fts_insert AFTER INSERT ON knowledge_chunks BEGIN
                    INSERT INTO knowledge_fts(rowid, content, document_id, chunk_index)
                    VALUES (new.id, new.content, new.document_id, new.chunk_index);
                END;
                CREATE TRIGGER IF NOT EXISTS knowledge_fts_delete AFTER DELETE ON knowledge_chunks BEGIN
                    INSERT INTO knowledge_fts(knowledge_fts, rowid, content, document_id, chunk_index)
                    VALUES ('delete', old.id, old.content, old.document_id, old.chunk_index);
                END;
                CREATE TRIGGER IF NOT EXISTS knowledge_fts_update AFTER UPDATE OF content, document_id, chunk_index ON knowledge_chunks BEGIN
                    INSERT INTO knowledge_fts(knowledge_fts, rowid, content, document_id, chunk_index)
                    VALUES ('delete', old.id, old.content, old.document_id, old.chunk_index);
                    INSERT INTO knowledge_fts(rowid, content, document_id, chunk_index)
                    VALUES (new.id, new.content, new.document_id, new.chunk_index);
                END;
                CREATE TABLE IF NOT EXISTS scheduled_tasks (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    scheduled_at TEXT NOT NULL,
                    recurrence TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'scheduled',
                    result_summary TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS scheduled_tasks_due
                    ON scheduled_tasks(status, scheduled_at);
                CREATE TABLE IF NOT EXISTS migration_state (
                    migration_key TEXT PRIMARY KEY,
                    completed_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS undo_log (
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
                );
                CREATE INDEX IF NOT EXISTS undo_log_latest
                    ON undo_log(undone, id DESC);
                CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
                    content, conversation_id UNINDEXED, content='messages', content_rowid='id'
                );
                CREATE TRIGGER IF NOT EXISTS messages_fts_insert AFTER INSERT ON messages BEGIN
                    INSERT INTO messages_fts(rowid, content, conversation_id)
                    VALUES (new.id, new.content, new.conversation_id);
                END;
                CREATE TRIGGER IF NOT EXISTS messages_fts_delete AFTER DELETE ON messages BEGIN
                    INSERT INTO messages_fts(messages_fts, rowid, content, conversation_id)
                    VALUES ('delete', old.id, old.content, old.conversation_id);
                END;
                CREATE TRIGGER IF NOT EXISTS messages_fts_update AFTER UPDATE OF content, conversation_id ON messages BEGIN
                    INSERT INTO messages_fts(messages_fts, rowid, content, conversation_id)
                    VALUES ('delete', old.id, old.content, old.conversation_id);
                    INSERT INTO messages_fts(rowid, content, conversation_id)
                    VALUES (new.id, new.content, new.conversation_id);
                END;
                """
            )
            undo_columns = {row["name"] for row in connection.execute("PRAGMA table_info(undo_log)")}
            if "batch_id" not in undo_columns:
                connection.execute("ALTER TABLE undo_log ADD COLUMN batch_id TEXT")
            task_columns = {
                str(row["name"])
                for row in connection.execute("PRAGMA table_info(scheduled_tasks)").fetchall()
            }
            if "recurrence" not in task_columns:
                connection.execute(
                    "ALTER TABLE scheduled_tasks ADD COLUMN recurrence TEXT NOT NULL DEFAULT ''"
                )
            conversation_columns = {
                str(row["name"])
                for row in connection.execute("PRAGMA table_info(conversations)").fetchall()
            }
            if "active_branch" not in conversation_columns:
                connection.execute(
                    "ALTER TABLE conversations ADD COLUMN active_branch INTEGER NOT NULL DEFAULT 1"
                )
            connection.commit()
