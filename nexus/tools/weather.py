from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any

from nexus.tools.registry import Tool, ToolContext, register_tool


class WeatherService:
    """Open-Meteo current weather lookup."""
    @staticmethod
    def weather(city: str) -> str:
        """Open-Meteo geocoding ve forecast API'lerinden güncel hava bilgisini alır."""
        city = city.strip()
        if len(city) < 2:
            return "❌ Hava durumu için en az iki karakterli bir şehir adı girin."

        def get_json(url: str) -> dict[str, Any]:
            request = urllib.request.Request(
                url,
                headers={"User-Agent": "NexusAI/2.1 (weather lookup)"},
            )
            with urllib.request.urlopen(request, timeout=8) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Beklenmeyen API yanıtı")
            return payload

        try:
            geo_url = "https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode({
                "name": city, "count": 1, "language": "tr", "format": "json",
            })
            locations = get_json(geo_url).get("results") or []
            if not locations:
                return f"'{city}' için konum bulunamadı. Şehir ve ülke adıyla tekrar deneyin."
            location = locations[0]
            forecast_url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
                "latitude": location["latitude"],
                "longitude": location["longitude"],
                "current": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m",
                "timezone": "auto",
            })
            forecast = get_json(forecast_url)
            current = forecast.get("current", {})
            timezone = forecast.get("timezone", "yerel saat")
            descriptions = {
                0: "Açık", 1: "Çoğunlukla açık", 2: "Parçalı bulutlu", 3: "Kapalı",
                45: "Sisli", 48: "Kırağılı sis", 51: "Hafif çisenti", 53: "Çisenti",
                55: "Yoğun çisenti", 56: "Hafif donan çisenti", 57: "Yoğun donan çisenti",
                61: "Hafif yağmur", 63: "Yağmur", 65: "Kuvvetli yağmur",
                66: "Hafif donan yağmur", 67: "Kuvvetli donan yağmur", 71: "Hafif kar",
                73: "Kar", 75: "Yoğun kar", 77: "Kar taneleri", 80: "Hafif sağanak",
                81: "Sağanak", 82: "Kuvvetli sağanak", 85: "Hafif kar sağanağı",
                86: "Kuvvetli kar sağanağı", 95: "Gök gürültülü fırtına",
                96: "Dolu ihtimalli fırtına", 99: "Kuvvetli dolu ihtimalli fırtına",
            }
            code = current.get("weather_code")
            description = descriptions.get(code, "Bilinmeyen hava durumu")
            place = ", ".join(part for part in (location.get("name"), location.get("admin1"), location.get("country")) if part)
            return (
                f"**{place} — güncel hava**\n"
                f"• Durum: {description}\n"
                f"• Sıcaklık: {current.get('temperature_2m', '—')} °C "
                f"(hissedilen {current.get('apparent_temperature', '—')} °C)\n"
                f"• Nem: %{current.get('relative_humidity_2m', '—')}\n"
                f"• Rüzgâr: {current.get('wind_speed_10m', '—')} km/sa\n"
                f"• Yağış: {current.get('precipitation', '—')} mm\n"
                f"• Veri zamanı: {current.get('time', '—')} ({timezone})\n"
                "Kaynak: Open-Meteo"
            )
        except Exception as exc:
            return f"Hava durumu sorgusu başarısız: {exc}"


@register_tool
class WeatherTool(Tool):
    name = "hava_durumu_sorgula"
    description = "Open-Meteo üzerinden belirtilen şehir için güncel hava durumunu getirir."
    intents = frozenset({"WEATHER"})
    parameters = {
        "type": "object", "properties": {
            "sehir": {"type": "string", "description": "Şehir adı; gerekirse ülkeyi de ekleyin."},
        }, "required": ["sehir"],
    }

    def execute(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> str:
        return WeatherService.weather(str(arguments.get("sehir", "")))

    def activity_text(self, arguments: dict[str, object], result: str) -> str:
        city = str(arguments.get("sehir", "")).strip() or "belirtilen şehir"
        if any(term in result.casefold() for term in ("başarısız", "bulunamadı", "❌")):
            return f"⚠️ Hava durumu sorgulanamadı: {city}"
        return f"🌤️ Hava durumu sorgulandı: {city}"
