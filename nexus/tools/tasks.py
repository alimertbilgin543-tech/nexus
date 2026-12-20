"""Approved one-time task scheduling tool."""

from __future__ import annotations

from nexus.core.labels import formatted, label, recurrence_label
from nexus.core.task_manager import TaskManager
from nexus.tools.registry import Tool, ToolContext, register_tool


@register_tool
class ScheduleTaskTool(Tool):
    name = "gorev_zamanla"
    description = "Kullanıcı onayıyla gelecekte çalıştırılacak bir Nexus görevi planlar."
    intents = frozenset({"TASK_OPS"})
    requires_approval = True
    parameters = {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "Görevin kısa adı."},
            "prompt": {"type": "string", "description": "Zamanı gelince Nexus'a gönderilecek istek."},
            "scheduled_at": {
                "type": "string", "description": "Saat dilimi içeren ISO 8601 tarih ve saat.",
            },
            "recurrence": {
                "type": "string", "enum": ["", "hourly", "daily", "weekly"],
                "description": "İsteğe bağlı tekrarlama: hourly, daily veya weekly.",
            },
        },
        "required": ["title", "prompt", "scheduled_at"],
    }

    def prepare(self, context: ToolContext, arguments: dict[str, object]) -> object:
        prompt = str(arguments.get("prompt", "")).strip()
        scheduled_at = str(arguments.get("scheduled_at", "")).strip()
        if not prompt:
            raise ValueError("Görev isteği boş olamaz.")
        return TaskManager.validate_datetime(scheduled_at)

    def approval_text(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> tuple[str, str]:
        title = str(arguments.get("title", label('Planlı görev', getattr(context.config, "LANGUAGE", "tr")))).strip()
        prompt = str(arguments.get("prompt", "")).strip()
        due = prepared.isoformat(timespec="minutes") if hasattr(prepared, "isoformat") else str(
            arguments.get("scheduled_at", "")
        )
        recurrence = str(arguments.get("recurrence", "")).strip().casefold()
        language = getattr(context.config, "LANGUAGE", "tr")
        return label("🗓️ PLANLI GÖREV ONAYI", language), (
            formatted('Görev: {1}\nZaman: {3}\nTekrar: {5}\n\nİstek:\n{7}\n\nZamanı geldiğinde görevi başlatmadan önce ayrıca onayınız istenecek.', getattr(context.config, "LANGUAGE", "tr"), {'1': f'{title}', '3': f'{due}', '5': recurrence_label(recurrence, language), '7': f'{prompt[:1200]}'})
        )

    def execute(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> str:
        task = context.memory.schedule_task(
            str(arguments.get("title", "Planlı görev")),
            str(arguments.get("prompt", "")),
            str(arguments.get("scheduled_at", "")),
            conversation_id=context.conversation_id,
            recurrence=str(arguments.get("recurrence", "")),
        )
        return f"✅ Görev planlandı: {task['title']} — {task['scheduled_at']}"

    def activity_text(self, arguments: dict[str, object], result: str) -> str | None:
        if result.startswith("✅"):
            return f"🗓️ Planlı görev kaydedildi: {str(arguments.get('title', 'Görev'))[:80]}"
        return None
