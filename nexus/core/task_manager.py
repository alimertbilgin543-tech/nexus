"""Persistent one-shot task scheduling with explicit execution approval."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from nexus.storage.repositories import Repository


class TaskManager:
    def __init__(self, repository: Repository) -> None:
        self.repository = repository

    @staticmethod
    def normalize_datetime(value: str) -> datetime:
        raw = str(value).strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        scheduled = datetime.fromisoformat(raw)
        if scheduled.tzinfo is None:
            scheduled = scheduled.astimezone()
        return scheduled.astimezone(timezone.utc)

    @classmethod
    def validate_datetime(cls, value: str) -> datetime:
        due = cls.normalize_datetime(value)
        now = datetime.now(timezone.utc)
        if due <= now:
            raise ValueError("Görev zamanı gelecekte olmalı.")
        if due > now + timedelta(days=365 * 5):
            raise ValueError("Görev en fazla beş yıl sonrasına planlanabilir.")
        return due

    def schedule(
        self, conversation_id: str, title: str, prompt: str, scheduled_at: str,
        recurrence: str = "",
    ) -> dict[str, Any]:
        clean_prompt = str(prompt).strip()
        clean_title = " ".join(str(title).split())[:120] or clean_prompt[:80]
        if not conversation_id:
            raise ValueError("Görev bir sohbete bağlı olmalı.")
        if not clean_prompt or len(clean_prompt) > 4000:
            raise ValueError("Görev metni boş olamaz ve 4.000 karakteri aşamaz.")
        due = self.validate_datetime(scheduled_at)
        repeat = str(recurrence).strip().casefold()
        if repeat not in {"", "hourly", "daily", "weekly"}:
            raise ValueError("Tekrarlama hourly, daily veya weekly olmalıdır.")
        return self.repository.create_scheduled_task(
            uuid4().hex, conversation_id, clean_title, clean_prompt,
            due.isoformat(timespec="seconds"), repeat,
        )

    def list(self, limit: int = 100) -> list[dict[str, Any]]:
        return self.repository.list_scheduled_tasks(limit)

    def due(self, limit: int = 10) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return self.repository.due_scheduled_tasks(now, limit)

    def claim(self, task_id: str) -> bool:
        return self.repository.transition_scheduled_task(
            task_id, ("scheduled",), "awaiting_approval",
        )

    def start(self, task_id: str) -> bool:
        return self.repository.transition_scheduled_task(
            task_id, ("awaiting_approval",), "running",
        )

    def finish(self, task_id: str, status: str, result: str = "") -> bool:
        if status not in {"completed", "failed", "cancelled"}:
            return False
        task = self.repository.get_scheduled_task(task_id)
        if status in {"completed", "failed"} and task and task.get("recurrence"):
            next_time = self.next_occurrence(str(task["scheduled_at"]), str(task["recurrence"]))
            return self.repository.reschedule_recurring_task(
                task_id, "running", next_time.isoformat(timespec="seconds"), result,
            )
        return self.repository.transition_scheduled_task(
            task_id, ("running",), status, result,
        )

    @classmethod
    def next_occurrence(cls, previous: str, recurrence: str) -> datetime:
        interval = {"hourly": timedelta(hours=1), "daily": timedelta(days=1), "weekly": timedelta(days=7)}.get(recurrence)
        if interval is None:
            raise ValueError("Tekrarlama türü desteklenmiyor.")
        now = datetime.now(timezone.utc)
        due = cls.normalize_datetime(previous)
        return due + interval * max(1, (now - due) // interval + 1)

    def skip_occurrence(self, task_id: str) -> bool:
        task = self.repository.get_scheduled_task(task_id)
        if task and task.get("recurrence"):
            next_time = self.next_occurrence(str(task["scheduled_at"]), str(task["recurrence"]))
            return self.repository.reschedule_recurring_task(
                task_id, "awaiting_approval", next_time.isoformat(timespec="seconds"),
                "Bu tekrar için kullanıcı onayı verilmedi.",
            )
        return self.cancel(task_id)

    def cancel(self, task_id: str) -> bool:
        return self.repository.transition_scheduled_task(
            task_id, ("scheduled", "awaiting_approval"), "cancelled",
        )

    def reset_interrupted(self) -> int:
        with self.repository.database.transaction() as connection:
            cursor = connection.execute(
                "UPDATE scheduled_tasks SET status='scheduled',updated_at=? "
                "WHERE status IN ('awaiting_approval','running')",
                (datetime.now().astimezone().isoformat(timespec="seconds"),),
            )
        return cursor.rowcount
