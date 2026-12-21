"""SQLite repositories for conversations, messages, settings, notes, and audits."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import sqlite3
from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import uuid4

from nexus.storage.db import Database


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Repository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.database.connection().execute(
            "SELECT value_json FROM settings WHERE key = ?", (key,)
        ).fetchone()
        if row is None:
            return default
        try:
            return json.loads(str(row["value_json"]))
        except (json.JSONDecodeError, TypeError):
            return default

    def set_setting(self, key: str, value: Any) -> None:
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        with self.database.transaction() as connection:
            connection.execute(
                "INSERT INTO settings(key, value_json, updated_at) VALUES(?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
                (key, encoded, _now()),
            )

    def create_conversation(
        self, title: str = "Yeni sohbet", summary: str = "", conversation_id: str | None = None,
        created_at: str | None = None, pinned: bool = False,
    ) -> dict[str, Any]:
        identifier = conversation_id or uuid4().hex
        created = created_at or _now()
        with self.database.transaction() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO conversations(id,title,created_at,summary,pinned,updated_at) VALUES(?,?,?,?,?,?)",
                (identifier, title, created, summary, int(pinned), created),
            )
        result = self.get_conversation(identifier)
        if result is None:
            raise RuntimeError("Sohbet kaydı oluşturulamadı.")
        return result

    def get_conversation(self, conversation_id: str) -> dict[str, Any] | None:
        row = self.database.connection().execute(
            "SELECT id,title,created_at,summary,pinned,active_branch,updated_at FROM conversations WHERE id=?",
            (conversation_id,),
        ).fetchone()
        return self._conversation_dict(row) if row is not None else None

    @staticmethod
    def _conversation_dict(row: sqlite3.Row) -> dict[str, Any]:
        result: dict[str, Any] = {
            "id": str(row["id"]), "title": str(row["title"]),
            "created_at": str(row["created_at"]), "summary": str(row["summary"]),
            "pinned": bool(row["pinned"]), "updated_at": str(row["updated_at"]),
            "active_branch": int(row["active_branch"]),
        }
        if "message_count" in row.keys():
            result["message_count"] = int(row["message_count"])
        return result

    def list_conversations(self) -> list[dict[str, Any]]:
        rows = self.database.connection().execute(
            "SELECT c.id,c.title,c.created_at,c.summary,c.pinned,c.active_branch,c.updated_at, "
            "(SELECT COUNT(*) FROM messages m WHERE m.conversation_id=c.id AND m.role='user') AS message_count "
            "FROM conversations c "
            "ORDER BY c.pinned DESC, c.updated_at DESC, c.rowid DESC"
        ).fetchall()
        return [self._conversation_dict(row) for row in rows]

    def set_conversation_fields(self, conversation_id: str, **fields: Any) -> bool:
        allowed = {"title", "summary", "pinned"}
        updates = {key: value for key, value in fields.items() if key in allowed}
        if not updates:
            return self.get_conversation(conversation_id) is not None
        assignments: list[str] = []
        values: list[Any] = []
        for key, value in updates.items():
            assignments.append(f"{key} = ?")
            values.append(int(value) if key == "pinned" else value)
        assignments.append("updated_at = ?")
        values.extend((_now(), conversation_id))
        with self.database.transaction() as connection:
            cursor = connection.execute(
                f"UPDATE conversations SET {', '.join(assignments)} WHERE id = ?", values
            )
        return cursor.rowcount > 0

    def add_message(
        self, conversation_id: str, role: str, content: str, timestamp: str | None = None,
        tool_name: str | None = None,
    ) -> int:
        stamp = timestamp or _now()
        with self.database.transaction() as connection:
            cursor = connection.execute(
                "INSERT INTO messages(conversation_id,role,content,timestamp,tool_name) VALUES(?,?,?,?,?)",
                (conversation_id, role, content, stamp, tool_name),
            )
            connection.execute(
                "UPDATE conversations SET updated_at=? WHERE id=?", (stamp, conversation_id)
            )
            if role == "user":
                row = connection.execute(
                    "SELECT title FROM conversations WHERE id=?", (conversation_id,)
                ).fetchone()
                if row is not None and row["title"] == "Yeni sohbet":
                    title = content.strip().replace("\n", " ")[:64] or "Yeni sohbet"
                    connection.execute(
                        "UPDATE conversations SET title=? WHERE id=?", (title, conversation_id)
                    )
        return int(cursor.lastrowid)

    def update_message(self, message_id: int, content: str, timestamp: str | None = None) -> None:
        with self.database.transaction() as connection:
            connection.execute(
                "UPDATE messages SET content=?, timestamp=? WHERE id=?",
                (content, timestamp or _now(), message_id),
            )

    def last_dialogue_message(self, conversation_id: str) -> dict[str, Any] | None:
        """Araç ve düşünce kayıtlarını atlayarak son konuşma satırını getir."""
        row = self.database.connection().execute(
            "SELECT id, role, content FROM messages WHERE conversation_id=? "
            "AND role IN ('user','assistant') ORDER BY id DESC LIMIT 1",
            (conversation_id,),
        ).fetchone()
        return dict(row) if row is not None else None

    def list_messages(self, conversation_id: str, include_archived: bool = True) -> list[dict[str, Any]]:
        sql = "SELECT id,conversation_id,role,content,timestamp,tool_name,context_archived FROM messages WHERE conversation_id=?"
        if not include_archived:
            sql += " AND context_archived=0"
        sql += " ORDER BY id"
        rows = self.database.connection().execute(sql, (conversation_id,)).fetchall()
        return [dict(row) for row in rows]

    def context_counts(self, conversation_id: str) -> tuple[int, int]:
        """Bağlam göstergesi için mesaj gövdelerini Python'a taşımadan say."""
        row = self.database.connection().execute(
            "SELECT SUM(CASE WHEN context_archived=0 AND role IN ('user','assistant') "
            "AND trim(content, char(9,10,13,32))<>'' THEN length(content) ELSE 0 END), "
            "SUM(context_archived) FROM messages WHERE conversation_id=?",
            (conversation_id,),
        ).fetchone()
        return int(row[0] or 0), int(row[1] or 0)

    def count_archived_messages(self, conversation_id: str) -> int:
        row = self.database.connection().execute(
            "SELECT COUNT(*) AS count FROM messages WHERE conversation_id=? AND context_archived=1",
            (conversation_id,),
        ).fetchone()
        return int(row["count"] if row is not None else 0)

    def create_conversation_branch(self, conversation_id: str) -> int:
        """Preserve the current transcript as a numbered branch and advance the active branch."""
        with self.database.transaction() as connection:
            conversation = connection.execute(
                "SELECT active_branch,title,summary FROM conversations WHERE id=?", (conversation_id,),
            ).fetchone()
            if conversation is None:
                raise ValueError("Sohbet bulunamadı; dal oluşturulamadı.")
            current = int(conversation["active_branch"])
            rows = connection.execute(
                "SELECT role,content,timestamp,tool_name,context_archived FROM messages "
                "WHERE conversation_id=? ORDER BY id", (conversation_id,),
            ).fetchall()
            snapshot = json.dumps({
                "title": conversation["title"], "summary": conversation["summary"],
                "messages": [dict(row) for row in rows],
            }, ensure_ascii=False)
            now = _now()
            connection.execute(
                "INSERT INTO conversation_branches(conversation_id,branch_number,messages_json,updated_at) "
                "VALUES(?,?,?,?) ON CONFLICT(conversation_id,branch_number) DO UPDATE SET "
                "messages_json=excluded.messages_json,updated_at=excluded.updated_at",
                (conversation_id, current, snapshot, now),
            )
            maximum = connection.execute(
                "SELECT COALESCE(MAX(branch_number),?) AS maximum FROM conversation_branches WHERE conversation_id=?",
                (current, conversation_id),
            ).fetchone()
            next_branch = int(maximum["maximum"]) + 1
            connection.execute(
                "UPDATE conversations SET active_branch=?,updated_at=? WHERE id=?",
                (next_branch, now, conversation_id),
            )
        return next_branch

    def list_conversation_branches(self, conversation_id: str) -> list[dict[str, Any]]:
        conversation = self.get_conversation(conversation_id)
        if conversation is None:
            return []
        active = int(conversation["active_branch"])
        rows = self.database.connection().execute(
            "SELECT branch_number,updated_at FROM conversation_branches WHERE conversation_id=?",
            (conversation_id,),
        ).fetchall()
        branches = [
            {"branch_number": int(row["branch_number"]), "updated_at": str(row["updated_at"]), "active": False}
            for row in rows
        ]
        branches.append({"branch_number": active, "updated_at": _now(), "active": True})
        return sorted(branches, key=lambda item: int(item["branch_number"]))

    def switch_conversation_branch(self, conversation_id: str, branch_number: int) -> bool:
        with self.database.transaction() as connection:
            conversation = connection.execute(
                "SELECT active_branch,title,summary FROM conversations WHERE id=?", (conversation_id,),
            ).fetchone()
            if conversation is None:
                return False
            current = int(conversation["active_branch"])
            if branch_number == current:
                return True
            target = connection.execute(
                "SELECT messages_json FROM conversation_branches WHERE conversation_id=? AND branch_number=?",
                (conversation_id, int(branch_number)),
            ).fetchone()
            if target is None:
                return False
            current_messages = connection.execute(
                "SELECT role,content,timestamp,tool_name,context_archived FROM messages "
                "WHERE conversation_id=? ORDER BY id", (conversation_id,),
            ).fetchall()
            current_json = json.dumps({
                "title": conversation["title"], "summary": conversation["summary"],
                "messages": [dict(row) for row in current_messages],
            }, ensure_ascii=False)
            now = _now()
            connection.execute(
                "INSERT INTO conversation_branches(conversation_id,branch_number,messages_json,updated_at) "
                "VALUES(?,?,?,?) ON CONFLICT(conversation_id,branch_number) DO UPDATE SET "
                "messages_json=excluded.messages_json,updated_at=excluded.updated_at",
                (conversation_id, current, current_json, now),
            )
            try:
                target_messages = json.loads(str(target["messages_json"]))
            except json.JSONDecodeError:
                return False
            title, summary = conversation["title"], ""
            if isinstance(target_messages, dict):
                title = str(target_messages.get("title") or title)
                summary = str(target_messages.get("summary") or "")
                target_messages = target_messages.get("messages")
            elif isinstance(target_messages, list):
                title = next((str(row["content"]).strip().replace("\n", " ")[:64]
                              for row in target_messages if isinstance(row, dict)
                              and row.get("role") == "user" and row.get("content")), title)
            if not isinstance(target_messages, list) or any(
                not isinstance(row, dict) or not isinstance(row.get("content"), str)
                or row.get("role") not in ("user", "assistant", "tool", "system", "thinking")
                for row in target_messages
            ):
                return False
            connection.execute("DELETE FROM messages WHERE conversation_id=?", (conversation_id,))
            for message in target_messages:
                if not isinstance(message, dict):
                    continue
                connection.execute(
                    "INSERT INTO messages(conversation_id,role,content,timestamp,tool_name,context_archived) "
                    "VALUES(?,?,?,?,?,?)",
                    (conversation_id, str(message.get("role", "user")), str(message.get("content", "")),
                     str(message.get("timestamp", now)), message.get("tool_name"),
                     int(bool(message.get("context_archived", False)))),
                )
            connection.execute(
                "UPDATE conversations SET active_branch=?,updated_at=?,title=?,summary=? WHERE id=?",
                (int(branch_number), now, title, summary, conversation_id),
            )
        return True

    def list_all_messages(self) -> list[dict[str, Any]]:
        rows = self.database.connection().execute(
            "SELECT id,conversation_id,role,content,timestamp,tool_name,context_archived FROM messages ORDER BY id"
        ).fetchall()
        return [dict(row) for row in rows]

    def delete_conversation(self, conversation_id: str) -> bool:
        with self.database.transaction() as connection:
            cursor = connection.execute("DELETE FROM conversations WHERE id=?", (conversation_id,))
        return cursor.rowcount > 0

    def delete_messages_from(self, conversation_id: str, first_message_id: int) -> None:
        with self.database.transaction() as connection:
            connection.execute(
                "DELETE FROM messages WHERE conversation_id=? AND id>=?",
                (conversation_id, first_message_id),
            )
            connection.execute(
                "UPDATE conversations SET title='Yeni sohbet' WHERE id=? AND NOT EXISTS "
                "(SELECT 1 FROM messages WHERE conversation_id=? AND role='user')",
                (conversation_id, conversation_id),
            )

    def clear_conversations(self) -> None:
        with self.database.transaction() as connection:
            connection.execute("DELETE FROM conversations")

    def search_conversations(self, query: str, limit: int = 100) -> list[dict[str, Any]]:
        terms = [part.replace('"', '""') for part in re.findall(r"[\w-]+", query, flags=re.UNICODE)]
        if not terms:
            return self.list_conversations() if not query.strip() else []
        match_query = " AND ".join(f'"{term}"*' for term in terms)
        rows = self.database.connection().execute(
            "SELECT DISTINCT c.id,c.title,c.created_at,c.summary,c.pinned,c.active_branch,c.updated_at, "
            "(SELECT COUNT(*) FROM messages m WHERE m.conversation_id=c.id AND m.role='user') AS message_count "
            "FROM conversations c "
            "WHERE c.id IN (SELECT conversation_id FROM messages_fts WHERE messages_fts MATCH ?) "
            "OR c.title LIKE ? "
            "ORDER BY c.pinned DESC,c.updated_at DESC LIMIT ?",
            (match_query, f"%{query}%", limit),
        ).fetchall()
        return [self._conversation_dict(row) for row in rows]

    def save_note(self, content: str) -> bool:
        with self.database.transaction() as connection:
            cursor = connection.execute(
                "INSERT OR IGNORE INTO notes(content,created_at) VALUES(?,?)", (content, _now())
            )
        return cursor.rowcount > 0

    def list_notes(self) -> list[str]:
        rows = self.database.connection().execute(
            "SELECT content FROM notes ORDER BY id"
        ).fetchall()
        return [str(row["content"]) for row in rows]

    def clear_notes(self) -> None:
        with self.database.transaction() as connection:
            connection.execute("DELETE FROM notes")

    def list_prompt_templates(self) -> list[dict[str, str]]:
        rows = self.database.connection().execute(
            "SELECT name,title,content FROM prompt_templates ORDER BY title COLLATE NOCASE"
        ).fetchall()
        return [{"name": str(row["name"]), "title": str(row["title"]), "content": str(row["content"])} for row in rows]

    def save_prompt_template(self, name: str, title: str, content: str) -> None:
        with self.database.transaction() as connection:
            connection.execute(
                "INSERT INTO prompt_templates(name,title,content,updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET title=excluded.title,content=excluded.content,updated_at=excluded.updated_at",
                (name, title, content, _now()),
            )

    def delete_prompt_template(self, name: str) -> bool:
        with self.database.transaction() as connection:
            cursor = connection.execute("DELETE FROM prompt_templates WHERE name=?", (name,))
        return cursor.rowcount > 0

    def save_knowledge_document(
        self, source: str, title: str, content_sha256: str, chunks: list[str],
    ) -> int:
        now = _now()
        with self.database.transaction() as connection:
            row = connection.execute(
                "SELECT id FROM knowledge_documents WHERE source = ?", (source,),
            ).fetchone()
            if row is None:
                cursor = connection.execute(
                    "INSERT INTO knowledge_documents(source,title,content_sha256,indexed_at) "
                    "VALUES(?,?,?,?)",
                    (source, title, content_sha256, now),
                )
                document_id = int(cursor.lastrowid)
            else:
                document_id = int(row["id"])
                connection.execute(
                    "UPDATE knowledge_documents SET title=?,content_sha256=?,indexed_at=? WHERE id=?",
                    (title, content_sha256, now, document_id),
                )
                connection.execute("DELETE FROM knowledge_chunks WHERE document_id=?", (document_id,))
            connection.executemany(
                "INSERT INTO knowledge_chunks(document_id,chunk_index,content) VALUES(?,?,?)",
                [(document_id, index, chunk) for index, chunk in enumerate(chunks)],
            )
        return document_id

    def search_knowledge(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        terms = re.findall(r"[\w-]+", query, flags=re.UNICODE)
        if not terms:
            return []
        escaped_terms = [f'"{term}"*' for term in terms[:12]]
        base_query = (
            "SELECT d.id AS document_id,d.title,d.source,c.chunk_index,c.content,"
            "bm25(knowledge_fts) AS relevance "
            "FROM knowledge_fts JOIN knowledge_chunks c ON c.id=knowledge_fts.rowid "
            "JOIN knowledge_documents d ON d.id=c.document_id "
            "WHERE knowledge_fts MATCH ? ORDER BY relevance LIMIT ?"
        )
        row_limit = max(1, min(int(limit), 20))
        connection = self.database.connection()
        rows = connection.execute(
            base_query, (" AND ".join(escaped_terms), row_limit),
        ).fetchall()
        if not rows and len(escaped_terms) > 1:
            rows = connection.execute(
                base_query, (" OR ".join(escaped_terms), row_limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_knowledge_chunks(self) -> list[dict[str, Any]]:
        rows = self.database.connection().execute(
            "SELECT id,content FROM knowledge_chunks ORDER BY id"
        ).fetchall()
        return [{"chunk_id": int(row["id"]), "content": str(row["content"])} for row in rows]

    def count_knowledge_chunks(self) -> int:
        row = self.database.connection().execute(
            "SELECT COUNT(*) AS total FROM knowledge_chunks"
        ).fetchone()
        return int(row["total"])

    def list_knowledge_embedding_ids(self, model: str) -> set[int]:
        rows = self.database.connection().execute(
            "SELECT chunk_id FROM chunk_embeddings WHERE model=?", (model,),
        ).fetchall()
        return {int(row["chunk_id"]) for row in rows}

    def count_knowledge_embeddings(self, model: str) -> int:
        row = self.database.connection().execute(
            "SELECT COUNT(*) AS total FROM chunk_embeddings WHERE model=?", (model,),
        ).fetchone()
        return int(row["total"])

    def list_knowledge_embeddings(self, model: str) -> list[dict[str, Any]]:
        rows = self.database.connection().execute(
            "SELECT e.chunk_id,e.dim,e.vector,d.id AS document_id,d.title,d.source,"
            "c.chunk_index,c.content FROM chunk_embeddings e "
            "JOIN knowledge_chunks c ON c.id=e.chunk_id "
            "JOIN knowledge_documents d ON d.id=c.document_id "
            "WHERE e.model=? ORDER BY e.chunk_id",
            (model,),
        ).fetchall()
        return [dict(row) for row in rows]

    def save_knowledge_embeddings(
        self, model: str, embeddings: list[tuple[int, int, bytes]],
    ) -> int:
        if not embeddings:
            return 0
        chunk_ids = [int(item[0]) for item in embeddings]
        placeholders = ",".join("?" for _ in chunk_ids)
        with self.database.transaction() as connection:
            existing = {
                int(row["id"]) for row in connection.execute(
                    f"SELECT id FROM knowledge_chunks WHERE id IN ({placeholders})",
                    chunk_ids,
                ).fetchall()
            }
            valid = [item for item in embeddings if int(item[0]) in existing]
            connection.executemany(
                "INSERT INTO chunk_embeddings(chunk_id,model,dim,vector) VALUES(?,?,?,?) "
                "ON CONFLICT(chunk_id,model) DO UPDATE SET dim=excluded.dim,vector=excluded.vector",
                [(int(chunk_id), model, int(dim), vector) for chunk_id, dim, vector in valid],
            )
        return len(valid)

    def clear_knowledge_embeddings(self) -> int:
        with self.database.transaction() as connection:
            cursor = connection.execute("DELETE FROM chunk_embeddings")
        return max(0, int(cursor.rowcount))

    def list_knowledge_documents(self) -> list[dict[str, Any]]:
        rows = self.database.connection().execute(
            "SELECT d.id,d.source,d.title,d.content_sha256,d.indexed_at,COUNT(c.id) AS chunk_count "
            "FROM knowledge_documents d LEFT JOIN knowledge_chunks c ON c.document_id=d.id "
            "GROUP BY d.id ORDER BY d.title COLLATE NOCASE,d.id"
        ).fetchall()
        return [dict(row) for row in rows]

    def delete_knowledge_document(self, document_id: int) -> bool:
        with self.database.transaction() as connection:
            cursor = connection.execute("DELETE FROM knowledge_documents WHERE id=?", (document_id,))
        return cursor.rowcount > 0

    def clear_knowledge_documents(self) -> None:
        with self.database.transaction() as connection:
            connection.execute("DELETE FROM knowledge_documents")

    def create_scheduled_task(
        self, task_id: str, conversation_id: str, title: str, prompt: str, scheduled_at: str,
        recurrence: str = "",
    ) -> dict[str, Any]:
        now = _now()
        with self.database.transaction() as connection:
            connection.execute(
                "INSERT INTO scheduled_tasks(id,conversation_id,title,prompt,scheduled_at,recurrence,status,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,'scheduled',?,?)",
                (task_id, conversation_id, title, prompt, scheduled_at, recurrence, now, now),
            )
        row = self.database.connection().execute(
            "SELECT * FROM scheduled_tasks WHERE id=?", (task_id,),
        ).fetchone()
        if row is None:
            raise RuntimeError("Planlı görev kaydı oluşturulamadı.")
        return dict(row)

    def list_scheduled_tasks(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.database.connection().execute(
            "SELECT * FROM scheduled_tasks ORDER BY "
            "CASE status WHEN 'scheduled' THEN 0 WHEN 'awaiting_approval' THEN 1 "
            "WHEN 'running' THEN 2 ELSE 3 END, scheduled_at, created_at DESC LIMIT ?",
            (max(1, min(int(limit), 500)),),
        ).fetchall()
        return [dict(row) for row in rows]

    def get_scheduled_task(self, task_id: str) -> dict[str, Any] | None:
        row = self.database.connection().execute(
            "SELECT * FROM scheduled_tasks WHERE id=?", (task_id,),
        ).fetchone()
        return dict(row) if row is not None else None

    def due_scheduled_tasks(self, as_of: str, limit: int = 10) -> list[dict[str, Any]]:
        rows = self.database.connection().execute(
            "SELECT * FROM scheduled_tasks WHERE status='scheduled' AND scheduled_at<=? "
            "ORDER BY scheduled_at LIMIT ?",
            (as_of, max(1, min(int(limit), 50))),
        ).fetchall()
        return [dict(row) for row in rows]

    def transition_scheduled_task(
        self, task_id: str, expected_statuses: tuple[str, ...], new_status: str,
        result_summary: str = "",
    ) -> bool:
        valid_statuses = {
            "scheduled", "awaiting_approval", "running", "completed", "cancelled", "failed",
        }
        if new_status not in valid_statuses or not expected_statuses:
            return False
        if any(status not in valid_statuses for status in expected_statuses):
            return False
        placeholders = ",".join("?" for _ in expected_statuses)
        with self.database.transaction() as connection:
            cursor = connection.execute(
                f"UPDATE scheduled_tasks SET status=?,result_summary=?,updated_at=? "
                f"WHERE id=? AND status IN ({placeholders})",
                (new_status, result_summary[:500], _now(), task_id, *expected_statuses),
            )
        return cursor.rowcount > 0

    def reschedule_recurring_task(
        self, task_id: str, expected_status: str, scheduled_at: str, result_summary: str = "",
    ) -> bool:
        with self.database.transaction() as connection:
            cursor = connection.execute(
                "UPDATE scheduled_tasks SET status='scheduled',scheduled_at=?,result_summary=?,updated_at=? "
                "WHERE id=? AND status=? AND recurrence<>''",
                (scheduled_at, result_summary[:500], _now(), task_id, expected_status),
            )
        return cursor.rowcount > 0

    def add_undo_record(
        self,
        tool_name: str,
        target_path: str,
        backup_path: str | None,
        previous_sha256: str | None,
        new_sha256: str,
        *,
        created: bool,
        backup_skipped: bool = False,
        backup_size: int = 0,
        batch_id: str | None = None,
    ) -> int:
        with self.database.transaction() as connection:
            cursor = connection.execute(
                """INSERT INTO undo_log(
                    timestamp,tool_name,target_path,backup_path,previous_sha256,new_sha256,
                    created,backup_skipped,backup_size,undone,batch_id
                ) VALUES(?,?,?,?,?,?,?,?,?,0,?)""",
                (
                    _now(), tool_name, target_path, backup_path, previous_sha256,
                    new_sha256, int(created), int(backup_skipped), max(0, int(backup_size)), batch_id,
                ),
            )
        return int(cursor.lastrowid)

    @staticmethod
    def _undo_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "timestamp": str(row["timestamp"]),
            "tool_name": str(row["tool_name"]),
            "target_path": str(row["target_path"]),
            "backup_path": str(row["backup_path"]) if row["backup_path"] else None,
            "previous_sha256": str(row["previous_sha256"]) if row["previous_sha256"] else None,
            "new_sha256": str(row["new_sha256"]),
            "created": bool(row["created"]),
            "backup_skipped": bool(row["backup_skipped"]),
            "backup_size": int(row["backup_size"]),
            "undone": bool(row["undone"]),
            "batch_id": row["batch_id"],
        }

    def batch_records(self, batch_id: str) -> list[dict[str, Any]]:
        rows = self.database.connection().execute(
            "SELECT * FROM undo_log WHERE batch_id=? AND undone=0 ORDER BY id DESC",
            (batch_id,),
        )
        return [self._undo_dict(row) for row in rows]

    def get_latest_undo(self) -> dict[str, Any] | None:
        row = self.database.connection().execute(
            "SELECT * FROM undo_log WHERE undone=0 ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return self._undo_dict(row) if row is not None else None

    def get_undo_record(self, record_id: int) -> dict[str, Any] | None:
        row = self.database.connection().execute(
            "SELECT * FROM undo_log WHERE id=?", (int(record_id),)
        ).fetchone()
        return self._undo_dict(row) if row is not None else None

    def list_undo_records(self, limit: int = 20, offset: int = 0) -> list[dict[str, Any]]:
        safe_limit = min(200, max(1, int(limit)))
        safe_offset = max(0, int(offset))
        rows = self.database.connection().execute(
            "SELECT * FROM undo_log ORDER BY id DESC LIMIT ? OFFSET ?",
            (safe_limit, safe_offset),
        ).fetchall()
        return [self._undo_dict(row) for row in rows]

    def mark_undo_applied(self, record_id: int) -> bool:
        with self.database.transaction() as connection:
            cursor = connection.execute(
                "UPDATE undo_log SET undone=1,backup_path=NULL,backup_size=0 "
                "WHERE id=? AND undone=0",
                (int(record_id),),
            )
        return cursor.rowcount == 1

    def delete_undo_record(self, record_id: int) -> bool:
        with self.database.transaction() as connection:
            cursor = connection.execute("DELETE FROM undo_log WHERE id=?", (int(record_id),))
        return cursor.rowcount == 1

    def prune_undo_records(
        self, max_records: int = 200, max_backup_bytes: int = 500 * 1024 * 1024,
    ) -> list[str]:
        record_limit = min(200, max(1, int(max_records)))
        byte_limit = min(500 * 1024 * 1024, max(0, int(max_backup_bytes)))
        rows = self.database.connection().execute(
            "SELECT id,backup_path,backup_size FROM undo_log ORDER BY id DESC"
        ).fetchall()
        total_bytes = sum(max(0, int(row["backup_size"])) for row in rows)
        backup_paths_to_remove: list[str] = []
        with self.database.transaction() as connection:
            kept_count = len(rows)
            for row in reversed(rows):
                if kept_count <= record_limit and total_bytes <= byte_limit:
                    break
                path = str(row["backup_path"]) if row["backup_path"] else ""
                size = max(0, int(row["backup_size"]))
                connection.execute("DELETE FROM undo_log WHERE id=?", (int(row["id"]),))
                kept_count -= 1
                total_bytes -= size
                if path:
                    backup_paths_to_remove.append(path)
        return backup_paths_to_remove

    def add_audit(
        self, tool_name: str, arguments: dict[str, object], approval_result: str,
        result_summary: str,
    ) -> None:
        sanitized: dict[str, object] = {}
        for key, value in arguments.items():
            name = str(key)
            if tool_name == "dosya_yaz" and name == "content":
                content = str(value)
                sanitized["content_length"] = len(content)
                sanitized["content_sha256"] = hashlib.sha256(content.encode("utf-8")).hexdigest()
            else:
                sanitized[name] = self._sanitize_audit_value(value)

        encoded = json.dumps(sanitized, ensure_ascii=False, default=str, separators=(",", ":"))
        if len(encoded) > 2000:
            compact: dict[str, object] = {}
            if tool_name == "dosya_yaz":
                for key in ("filepath", "path", "content_length", "content_sha256"):
                    if key in sanitized:
                        compact[key] = sanitized[key]
            else:
                for key, value in sanitized.items():
                    candidate = {**compact, str(key): self._sanitize_audit_value(value, max_string=80)}
                    if len(json.dumps(candidate, ensure_ascii=False, default=str, separators=(",", ":"))) <= 1900:
                        compact = candidate
            compact["_truncated"] = True
            encoded = json.dumps(compact, ensure_ascii=False, default=str, separators=(",", ":"))
        if len(encoded) > 2000:
            compact = {key: sanitized[key] for key in ("content_length", "content_sha256") if key in sanitized}
            compact["_truncated"] = True
            encoded = json.dumps(compact, ensure_ascii=False, separators=(",", ":"))
        with self.database.transaction() as connection:
            connection.execute(
                "INSERT INTO audit_log(timestamp,tool_name,arguments_json,approval_result,result_summary) VALUES(?,?,?,?,?)",
                (_now(), tool_name, encoded, approval_result, result_summary[:500]),
            )

    @staticmethod
    def _audit_filter_sql(filters: Mapping[str, str]) -> tuple[str, tuple[str, ...]]:
        clauses: list[str] = []
        parameters: list[str] = []
        tool_name = str(filters.get("tool_name", "")).strip()
        approval_result = str(filters.get("approval_result", "")).strip()
        start_at = str(filters.get("start_at", "")).strip()
        end_before = str(filters.get("end_before", "")).strip()
        if tool_name:
            clauses.append("instr(lower(tool_name),lower(?))>0")
            parameters.append(tool_name[:200])
        if approval_result:
            clauses.append("approval_result=?")
            parameters.append(approval_result[:100])
        if start_at:
            clauses.append("julianday(timestamp)>=julianday(?)")
            parameters.append(start_at[:40])
        if end_before:
            clauses.append("julianday(timestamp)<julianday(?)")
            parameters.append(end_before[:40])
        return (" WHERE " + " AND ".join(clauses) if clauses else "", tuple(parameters))

    def list_audit(
        self, filters: Mapping[str, str] | None = None, limit: int = 200, offset: int = 0,
    ) -> list[dict[str, Any]]:
        where, parameters = self._audit_filter_sql(filters or {})
        safe_limit = min(200, max(1, int(limit)))
        safe_offset = max(0, int(offset))
        rows = self.database.connection().execute(
            "SELECT id,timestamp,tool_name,arguments_json,approval_result,result_summary "
            f"FROM audit_log{where} ORDER BY id DESC LIMIT ? OFFSET ?",
            (*parameters, safe_limit, safe_offset),
        ).fetchall()
        return [dict(row) for row in rows]

    def count_audit(self, filters: Mapping[str, str] | None = None) -> int:
        where, parameters = self._audit_filter_sql(filters or {})
        row = self.database.connection().execute(
            f"SELECT COUNT(*) AS total FROM audit_log{where}", parameters,
        ).fetchone()
        return int(row["total"])

    def export_audit_csv(self, filters: Mapping[str, str] | None = None) -> str:
        where, parameters = self._audit_filter_sql(filters or {})
        rows = self.database.connection().execute(
            "SELECT timestamp,tool_name,approval_result,result_summary,arguments_json "
            f"FROM audit_log{where} ORDER BY id DESC",
            parameters,
        ).fetchall()
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(("timestamp", "tool_name", "approval_result", "result_summary", "arguments_json"))
        writer.writerows(
            (row["timestamp"], row["tool_name"], row["approval_result"],
             row["result_summary"], row["arguments_json"])
            for row in rows
        )
        return output.getvalue()

    def delete_audit_before(self, timestamp: str) -> int:
        with self.database.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM audit_log WHERE julianday(timestamp)<julianday(?)", (timestamp,),
            )
        return max(0, int(cursor.rowcount))

    @classmethod
    def _sanitize_audit_value(cls, value: object, max_string: int = 300) -> object:
        if isinstance(value, str):
            return value if len(value) <= max_string else value[:max_string] + "…[kırpıldı]"
        if isinstance(value, dict):
            return {
                (str(key)[:300] + ("…[kırpıldı]" if len(str(key)) > 300 else "")):
                    cls._sanitize_audit_value(item, max_string)
                for key, item in list(value.items())[:40]
            }
        if isinstance(value, (list, tuple)):
            return [cls._sanitize_audit_value(item, max_string) for item in value[:40]]
        if value is None or isinstance(value, (bool, int, float)):
            return value
        return cls._sanitize_audit_value(str(value), max_string)

    def archive_messages(self, message_ids: list[int], summary: str, conversation_id: str) -> None:
        with self.database.transaction() as connection:
            connection.executemany(
                "UPDATE messages SET context_archived=1 WHERE id=? AND conversation_id=?",
                [(message_id, conversation_id) for message_id in message_ids],
            )
            connection.execute(
                "UPDATE conversations SET summary=?,updated_at=? WHERE id=?",
                (summary, _now(), conversation_id),
            )
