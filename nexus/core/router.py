from __future__ import annotations

import json
import re
import sys
import threading
import unicodedata
from collections.abc import Callable
from typing import Any

import ollama

from nexus.core.config import Config
from nexus.core.startup import ModelStartTimeout
from nexus.core.types import safe_get


class IntentRouter:
    """
    Kullanıcı mesajını önce hızlı kurallarla sınıflandırır; yalnızca belirsiz
    araç isteklerinde kısa bir yerel model çağrısı kullanır.
    """

    _ROUTER_PROMPT = (
        "Türü seç: SYSTEM_COMMAND, FILE_OPS, MEMORY_OPS, WEATHER, TASK_OPS, "
        "GIT_OPS, MCP_OPS, CODE veya CHAT. "
        'Sadece JSON döndür: {"type":"CHAT","complexity":"SIMPLE"}. İstek: {input}'
    )
    _OFFICEHOLDER_ROLE_PATTERN = (
        r"(?:başkan\w*|cumhurbaşkan\w*|başbakan\w*|devlet başkan\w*|belediye başkan\w*|"
        r"vali\w*|lider\w*|hükümdar\w*|kral\w*|kraliçe\w*|genel müdür\w*|"
        r"president\w*|prime minister\w*|head of state|chief executive officer|ceo\w*|"
        r"mayor\w*|governor\w*|leader\w*|monarch\w*|king\w*|queen\w*|chancellor\w*|pope\w*)"
    )
    _PERSON_QUERY_PATTERN = r"(?:kim(?:dir)?|who\s+is|who['’]s)"
    _CURRENT_FACT_PATTERN = re.compile(
        rf"(?:\b{_PERSON_QUERY_PATTERN}\b.{{0,120}}\b{_OFFICEHOLDER_ROLE_PATTERN}\b)"
        rf"|(?:\b{_OFFICEHOLDER_ROLE_PATTERN}\b.{{0,120}}\b{_PERSON_QUERY_PATTERN}\b)",
        re.IGNORECASE,
    )
    _FILE_ACTION_PATTERN = re.compile(
        r"\b(?:oku|okumak|aç|ac|yaz|yazmak|oluştur|olustur|kaydet|düzenle|duzenle|"
        r"güncelle|guncelle|ekle|read|open|write|create|save|edit)\b",
        re.IGNORECASE,
    )
    _FILE_TARGET_PATTERN = re.compile(
        r"\b(?:dosya\w*|belge\w*|file\w*|masaüstü\w*|desktop\w*|documents?)\b"
        r"|\.[a-z0-9]{1,8}\b",
        re.IGNORECASE,
    )
    _COMMAND_ACTION_PATTERN = re.compile(
        r"\b(?:çalıştır|calistir|yürüt|yurut|execute|run)\b", re.IGNORECASE
    )
    _COMMAND_TARGET_PATTERN = re.compile(
        r"\b(?:powershell|power\s*shell|cmd|terminal|komut|command|script|betik)\w*\b",
        re.IGNORECASE,
    )
    _DATED_EVENT_PATTERN = re.compile(
        r"\b(?:\d{1,2}\s+(?:ocak|şubat|subat|mart|nisan|mayıs|mayis|haziran|"
        r"temmuz|ağustos|agustos|eylül|eylul|ekim|kasım|kasim|aralık|aralik)\s+20\d{2}|"
        r"20\d{2}[-/.]\d{1,2}[-/.]\d{1,2})\b",
        re.IGNORECASE,
    )
    _EVENT_WORD_PATTERN = re.compile(
        r"\b(?:olay\w*|haber\w*|gelişme\w*|gelisme\w*|yaşan\w*|yasan\w*|"
        r"gerçekleş\w*|gercekles\w*|sonuç\w*|sonuc\w*|seçim\w*|secim\w*|"
        r"maç\w*|mac\w*|turnuva\w*|release\w*|announcement\w*|news|ne oldu|what happened)\b",
        re.IGNORECASE,
    )
    _EXPLICIT_WEB_PATTERN = re.compile(
        r"\b(?:internette ara|internetten ara|webde ara|internette bul|"
        r"internetten bul|araştır|arastir|search the web|search online|web search|find online)\b",
        re.IGNORECASE,
    )
    _PRICE_QUERY_PATTERN = re.compile(
        r"\b(?:fiyat|fiyatı|fiyati|fiyatlar|fiyatları|fiyatlari|price|prices|"
        r"döviz(?:\s+kuru)?|doviz(?:\s+kuru)?|kur|kuru|kurlar|kurları|kurlari|"
        r"borsa|hisse|hissesi|hisseler|hisseleri|"
        r"exchange rate|stock price|dolar kaç|euro kaç|altın kaç|bitcoin fiyat|btc fiyat|"
        r"ethereum fiyat|eth fiyat)\b",
        re.IGNORECASE,
    )
    _PRICE_SUBJECT_PATTERN = re.compile(
        r"\b(?:dolar|usd|euro|eur|sterlin|gbp|bitcoin|btc|ethereum|eth|"
        r"altın|altin|gram altın|gram altin|gümüş|gumus|tesla|apple|nvidia|"
        r"microsoft|amazon|google|meta|iphone|ipad|macbook|playstation|ps[45]|xbox)\b",
        re.IGNORECASE,
    )
    _MARKET_PRICE_PATTERN = re.compile(
        r"\b(?:borsa|hisse(?: senedi)?|bist|nasdaq|s&p 500|dow jones)\b",
        re.IGNORECASE,
    )
    _PRICE_VALUE_PATTERN = re.compile(
        r"\b(?:kaç|ne kadar|kaç tl|kaç lira|how much|costs?)\b"
        r"|\b(?:fiyat\w*|price\w*)\s+(?:ne|nedir|kaç|ne kadar)\b"
        r"|\bkur\w*\s+(?:ne|nedir|kaç|ne kadar)\b"
        r"|\bwhat\s+is\s+the\s+price\b",
        re.IGNORECASE,
    )
    _STATIC_EXPLANATION_PATTERN = re.compile(
        r"\b(?:nedir|ne demek|anlamı|anlami|nasıl çalışır|nasıl calisir|"
        r"nasıl hesaplanır|nasıl hesaplanir|nasıl belirlenir|nasıl belirlenir|"
        r"what is|definition)\b",
        re.IGNORECASE,
    )
    _RECENT_EVENT_PATTERN = re.compile(
        r"\b(?:son dakika|son haberler|güncel haberler|guncel haberler|bugünkü haberler|"
        r"bugunku haberler|son gelişmeler|son gelismeler|son olaylar|"
        r"current events|latest news|today['’]?s news|recent events|ne oldu(?: bugün| bugünlerde)?|"
        r"ne yaşandı|ne yasandi|ne yaşanıyor|ne yasaniyor)\b",
        re.IGNORECASE,
    )
    _RECENCY_MARKER_PATTERN = re.compile(
        r"\b(?:bugün|bugünkü|bugunku|şu an|su an|son \d+ (?:gün|saat)|bu hafta|bu ay|"
        r"this week|today|currently|recently|şimdiki|simdiki)\b",
        re.IGNORECASE,
    )
    _CODE_PATTERN = re.compile(
        r"\b(?:kod\w*|code\w*|debug|hata ayıkla|hata ayikla|"
        r"stack trace|traceback|syntaxerror|typeerror|exception|refactor|kod düzelt|kod duzelt|"
        r"python kodu|javascript kodu|sql sorgusu|programla)\b|```",
        re.IGNORECASE,
    )
    _CODE_LANGUAGE_PATTERN = re.compile(
        r"\b(?:python|javascript|typescript|java|c\+\+|rust|go|sql|html|css|json)\b",
        re.IGNORECASE,
    )
    _CODE_ACTION_PATTERN = re.compile(
        r"\b(?:yaz|yazmak|oluştur|olustur|düzelt|duzelt|incele|hata|debug|"
        r"function|fonksiyon|class|sınıf|sinif|implement|refactor|çalışmıyor|calismiyor|write|fix)\b",
        re.IGNORECASE,
    )
    _MEMORY_PATTERN = re.compile(
        r"\b(?:hafızaya|hafizaya|hatırla|hatirla|unutma|kalıcı not|kalici not|"
        r"not ekle|bunu kaydet|remember this|save this note)\b",
        re.IGNORECASE,
    )
    _TASK_PATTERN = re.compile(
        r"\b(?:hatırlat|hatirlat|görev oluştur|gorev olustur|planlı görev|planli gorev|"
        r"zamanla|schedule (?:a )?task|remind me|set a reminder)\b",
        re.IGNORECASE,
    )
    _GIT_PATTERN = re.compile(
        r"\b(?:git\s+(?:status|diff|log)|git_durum|git_diff|git_log|"
        r"değişiklikleri incele|degisiklikleri incele|commit geçmişi|commit gecmisi)\b",
        re.IGNORECASE,
    )
    _MCP_PATTERN = re.compile(
        r"\b(?:mcp|harici araç sunucusu|harici arac sunucusu|mcp aracı|mcp araci)\b",
        re.IGNORECASE,
    )
    _POTENTIAL_TOOL_PATTERN = re.compile(
        r"\b(?:dosya|belge|file|komut|command|powershell|terminal|sistem ayarları|"
        r"hafıza|hafiza|hatırla|hatirla|not ekle|hava durumu|weather|web search|internette ara|"
        r"hatırlat|hatirlat|görev|gorev|remind me|schedule task)\b",
        re.IGNORECASE,
    )

    def __init__(
        self, config: Config, model: str,
        chat_callable: Callable[..., Any] | None = None,
    ) -> None:
        self.config = config
        self.model  = model
        self._client = ollama.Client(timeout=30)
        self._chat_callable = chat_callable

    def _chat(self, **arguments: Any) -> Any:
        if self._chat_callable is not None:
            return self._chat_callable(**arguments)
        return self._client.chat(**arguments)

    @staticmethod
    def _normalize_text(text: str) -> str:
        """Türkçe büyük İ harfinin casefold sonrası birleşik noktasını sadeleştirir."""
        return unicodedata.normalize("NFKC", str(text)).casefold().replace("\u0307", "")

    @classmethod
    def needs_dynamic_search(cls, text: str) -> bool:
        normalized = cls._normalize_text(text)
        has_recency = bool(cls._RECENCY_MARKER_PATTERN.search(normalized))
        has_price = bool(cls._PRICE_QUERY_PATTERN.search(normalized))
        has_price_subject = bool(cls._PRICE_SUBJECT_PATTERN.search(normalized))
        has_market_subject = bool(cls._MARKET_PRICE_PATTERN.search(normalized))
        has_price_value = bool(cls._PRICE_VALUE_PATTERN.search(normalized))
        has_static_explanation = bool(cls._STATIC_EXPLANATION_PATTERN.search(normalized))
        if cls._CURRENT_FACT_PATTERN.search(normalized):
            return True

        price_query = (
            (has_price and (has_recency or has_price_subject))
            or (has_price_subject and has_price_value)
            or (has_market_subject and (has_recency or has_price_value))
        )
        if price_query:
            return not has_static_explanation or has_price_value
        if has_static_explanation:
            return False

        return bool(
            cls._RECENT_EVENT_PATTERN.search(normalized)
            or (has_recency and cls._EVENT_WORD_PATTERN.search(normalized))
            or (
                cls._DATED_EVENT_PATTERN.search(normalized)
                and cls._EVENT_WORD_PATTERN.search(normalized)
            )
        )

    def route(
        self, text: str, cancel_event: threading.Event | None = None,
    ) -> dict[str, str]:
        normalized = self._normalize_text(text).strip()
        if normalized in self.config.GREETING_WORDS:
            return {"type": "CHAT", "complexity": "SIMPLE"}
        if re.search(r"\b(hava durumu|hava nasıl|hava tahmini|hava durumunu|weather|forecast)\b", normalized):
            return {"type": "WEATHER", "complexity": "SIMPLE"}
        if self._COMMAND_ACTION_PATTERN.search(normalized) and self._COMMAND_TARGET_PATTERN.search(normalized):
            return {"type": "SYSTEM_COMMAND", "complexity": "SIMPLE"}
        if self._FILE_ACTION_PATTERN.search(normalized) and self._FILE_TARGET_PATTERN.search(normalized):
            return {"type": "FILE_OPS", "complexity": "SIMPLE"}
        if self._MEMORY_PATTERN.search(normalized):
            return {"type": "MEMORY_OPS", "complexity": "SIMPLE"}
        if self._TASK_PATTERN.search(normalized):
            return {"type": "TASK_OPS", "complexity": "SIMPLE"}
        if self._GIT_PATTERN.search(normalized):
            return {"type": "GIT_OPS", "complexity": "SIMPLE"}
        if self._MCP_PATTERN.search(normalized):
            return {"type": "MCP_OPS", "complexity": "SIMPLE"}
        if self._EXPLICIT_WEB_PATTERN.search(normalized):
            return {"type": "WEB_SEARCH", "complexity": "SIMPLE"}
        if self._CODE_PATTERN.search(normalized) or (
            self._CODE_LANGUAGE_PATTERN.search(normalized)
            and self._CODE_ACTION_PATTERN.search(normalized)
        ):
            return {"type": "CODE", "complexity": "COMPLEX"}
        if self.config.AUTO_WEB_SEARCH and self.needs_dynamic_search(normalized):
            return {"type": "WEB_SEARCH", "complexity": "SIMPLE"}
        if not self._POTENTIAL_TOOL_PATTERN.search(normalized):
            return {"type": "CHAT", "complexity": "SIMPLE"}
        if cancel_event is not None and cancel_event.is_set():
            return {"type": "CHAT", "complexity": "SIMPLE"}
        compact_text = text.strip()[:800]
        prompt = self._ROUTER_PROMPT.replace(
            "{input}", json.dumps(compact_text, ensure_ascii=False)
        )
        try:
            resp    = self._chat(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
                options={"temperature": 0, "num_ctx": min(self.config.NUM_CTX, 2048)},
            )
            if cancel_event is not None and cancel_event.is_set():
                return {"type": "CHAT", "complexity": "SIMPLE"}
            content = safe_get(safe_get(resp, "message", {}), "content", "").strip()
            m       = re.search(r"\{.*?\}", content, re.DOTALL)
            data    = json.loads(m.group(0) if m else content)
            intent  = str(data.get("type", "CHAT")).upper()
            # Explicit web requests were handled above. A classifier suggestion
            # must respect the user's automatic web-search setting.
            if intent == "WEB_SEARCH" and not self.config.AUTO_WEB_SEARCH:
                intent = "CHAT"
            cmplx   = str(data.get("complexity", "SIMPLE")).upper()
            return {
                "type":       intent if intent in self.config.VALID_INTENTS else "CHAT",
                "complexity": cmplx  if cmplx  in {"SIMPLE", "COMPLEX"}    else "SIMPLE",
            }
        except ModelStartTimeout:
            raise
        except Exception as exc:
            print(f"[ROUTER] Sınıflandırma hatası: {exc}", file=sys.stderr)
            return {"type": "CHAT", "complexity": "SIMPLE"}
