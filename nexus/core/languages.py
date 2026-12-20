"""Kullanıcı arayüzü, konuşma tanıma ve varsayılan ses için ortak dil kodları."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    name: str
    locale: str
    voice: str


LANGUAGES = {
    "tr": Language("Türkçe", "tr-TR", "tr-TR-AhmetNeural"),
    "en": Language("English", "en-US", "en-US-JennyNeural"),
    "zh": Language("简体中文", "zh-CN", "zh-CN-XiaoxiaoNeural"),
    "hi": Language("हिन्दी", "hi-IN", "hi-IN-SwaraNeural"),
    "es": Language("Español", "es-ES", "es-ES-ElviraNeural"),
    "fr": Language("Français", "fr-FR", "fr-FR-DeniseNeural"),
    "ar": Language("العربية", "ar-SA", "ar-SA-ZariyahNeural"),
    "bn": Language("বাংলা", "bn-IN", "bn-IN-TanishaaNeural"),
    "pt": Language("Português", "pt-BR", "pt-BR-FranciscaNeural"),
    "de": Language("Deutsch", "de-DE", "de-DE-KatjaNeural"),
    "it": Language("Italiano", "it-IT", "it-IT-ElsaNeural"),
    "ru": Language("Русский", "ru-RU", "ru-RU-SvetlanaNeural"),
    "ja": Language("日本語", "ja-JP", "ja-JP-NanamiNeural"),
}
