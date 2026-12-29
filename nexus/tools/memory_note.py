"""Persistent memory-note tool."""

from __future__ import annotations

from nexus.core.labels import formatted, label
from nexus.tools.registry import Tool, ToolContext, register_tool


@register_tool
class MemoryNoteTool(Tool):
    name = "hafizaya_not_ekle"
    description = "Kullanıcı onayıyla kalıcı hafızaya not kaydeder."
    intents = frozenset({"MEMORY_OPS"})
    requires_approval = True
    parameters = {
        "type": "object", "properties": {
            "not_metni": {"type": "string", "description": "Kaydedilecek not."},
        }, "required": ["not_metni"],
    }

    def approval_text(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> tuple[str, str]:
        note = str(arguments.get("not_metni", "")).strip()
        path = context.config.DATABASE_FILE
        return label("🧠  HAFIZA ONAYI", getattr(context.config, "LANGUAGE", "tr")), (
            formatted('Yapılacak işlem: Kalıcı hafızaya kişisel not ekleme\nUygulama yöntemi: Not, bu cihazdaki SQLite veritabanının notes tablosuna kaydedilecek.\nVeri dosyası: {1}\n\nKaydedilecek not ({3} karakter):\n{5}', getattr(context.config, "LANGUAGE", "tr"), {'1': f'{path}', '3': f'{len(note)}', '5': f"{note or '[Boş not]'}"})
        )

    def execute(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> str:
        note = str(arguments.get("not_metni", "")).strip()
        if not note:
            return "❌ Hafızaya boş not eklenemez."
        return context.memory.add_note(note)

    def activity_text(self, arguments: dict[str, object], result: str) -> str:
        folded = result.casefold()
        if result.startswith("✅"):
            return "🧠 Hafızaya not eklendi"
        if "zaten mevcut" in folded:
            return "🧠 Bu not zaten hafızada"
        if "iptal edildi" in folded:
            return "🧠 Hafızaya not ekleme iptal edildi"
        return "⚠️ Hafıza notu eklenemedi"
