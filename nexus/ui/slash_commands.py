"""Slash command definitions and prompt expansion helpers."""

from __future__ import annotations

from collections.abc import Mapping

BUILTIN_SLASH_COMMANDS: dict[str, str] = {
    "ozetle": "Bu konuşmayı Türkçe olarak özetle. Önemli kararları ve açık işleri koru.",
    "kod-incele": "Aşağıdaki kodu dikkatle incele. Hataları, güvenlik sorunlarını ve gerekli düzeltmeleri somut örneklerle açıkla:",
    "git-incele": "Bu çalışma alanındaki değişiklikleri git_durum ve git_diff salt okunur araçlarıyla incele; riskleri ve etkileri özetle.",
    "rag": "Yerel bilgi bankasında isteğimle ilgili belgeleri ara, bulunan kaynak parçalarına dayanarak yanıtla:",
}


def resolve_slash_template(
    text: str, templates: Mapping[str, str],
) -> tuple[str, str | None]:
    """Expand a leading built-in or stored slash template without losing its argument."""
    clean = text.strip()
    if not clean.startswith("/"):
        return text, None
    command, separator, argument = clean[1:].partition(" ")
    key = command.casefold()
    if key == "temizle":
        return "", "clear"
    template = BUILTIN_SLASH_COMMANDS.get(key)
    if template is None:
        template = next((value for name, value in templates.items() if name.casefold() == key), None)
    if template is None:
        return text, None
    prompt = str(template).strip()
    if separator and argument.strip():
        prompt = f"{prompt}\n\n{argument.strip()}"
    return prompt, key
