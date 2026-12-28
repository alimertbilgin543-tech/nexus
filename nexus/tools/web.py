from __future__ import annotations

import html
import ipaddress
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

from nexus.core.edition import SEARCH_UNAVAILABLE, is_text_beta
from nexus.tools.registry import Tool, ToolContext, register_tool

try:
    from ddgs import DDGS
except ImportError:
    try:
        from duckduckgo_search import DDGS
    except ImportError:
        DDGS = None

class WebService:
    """DuckDuckGo search implementation."""

    @staticmethod
    def _public_http_url(url: str) -> tuple[bool, str]:
        parsed = urllib.parse.urlsplit(url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return False, "Yalnızca tam http:// veya https:// adresleri okunabilir."
        if parsed.username is not None or parsed.password is not None:
            return False, "Kimlik bilgisi içeren URL adresleri okunamaz."
        host = parsed.hostname.rstrip(".").casefold()
        if host in {"localhost", "localhost.localdomain"} or host.endswith(
            (".local", ".internal", ".localhost")
        ):
            return False, "Yerel ağ ve localhost adresleri web aracıyla okunamaz."
        try:
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            addresses = {
                item[4][0]
                for item in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            }
            if not addresses or any(
                not ipaddress.ip_address(address.split("%", 1)[0]).is_global
                for address in addresses
            ):
                return False, "Yerel veya özel ağ adresleri engellendi."
        except (OSError, ValueError):
            return False, "Alan adı çözümlenemedi."
        return True, ""

    @staticmethod
    def web_search(query: str) -> str:
        if is_text_beta():
            return SEARCH_UNAVAILABLE
        if DDGS is None:
            return "❌  DuckDuckGo modülü eksik — `pip install ddgs` ile kur."
        query = query.strip()
        if not query:
            return "❌  Arama sorgusu boş olamaz."
        try:
            with DDGS() as client:
                results = list(client.text(query, max_results=5))
            if not results:
                return "Sonuç bulunamadı."
            lines = []
            for i, r in enumerate(results, 1):
                lines.append(
                    f"{i}. **{r.get('title', '—')}**\n"
                    f"   {r.get('body', '')}\n"
                    f"   🔗 {r.get('href', '')}"
                )
            return "\n\n".join(lines)
        except Exception as exc:
            return f"Arama hatası: {exc}"

    @staticmethod
    def fetch_page(url: str, timeout: float = 12.0, max_chars: int = 20_000) -> str:
        allowed, reason = WebService._public_http_url(url)
        if not allowed:
            return f"HATA: {reason}"

        class TextExtractor(HTMLParser):
            def __init__(self) -> None:
                super().__init__(convert_charrefs=True)
                self.hidden_depth = 0
                self.parts: list[str] = []
                self.title = ""
                self.in_title = False

            def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
                if tag in {"script", "style", "noscript", "svg", "nav", "footer", "header"}:
                    self.hidden_depth += 1
                if tag == "title":
                    self.in_title = True
                if tag in {"p", "div", "br", "li", "h1", "h2", "h3", "tr"} and not self.hidden_depth:
                    self.parts.append("\n")

            def handle_endtag(self, tag: str) -> None:
                if tag in {"script", "style", "noscript", "svg", "nav", "footer", "header"}:
                    self.hidden_depth = max(0, self.hidden_depth - 1)
                if tag == "title":
                    self.in_title = False
                if tag in {"p", "div", "br", "li", "h1", "h2", "h3", "tr"} and not self.hidden_depth:
                    self.parts.append("\n")

            def handle_data(self, data: str) -> None:
                clean = html.unescape(data).strip()
                if self.in_title and clean:
                    self.title += clean + " "
                if not self.hidden_depth and clean:
                    self.parts.append(clean + " ")

        class SafeRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                is_public, reason = WebService._public_http_url(newurl)
                if not is_public:
                    raise urllib.error.HTTPError(newurl, code, reason, headers, fp)
                return super().redirect_request(req, fp, code, msg, headers, newurl)

        request = urllib.request.Request(
            url, headers={"User-Agent": "NexusDesktop/1.0 (+local assistant)"},
        )
        opener = urllib.request.build_opener(SafeRedirect)
        try:
            with opener.open(request, timeout=max(2.0, min(timeout, 20.0))) as response:
                final = urllib.parse.urlsplit(response.geturl())
                if final.scheme not in {"http", "https"} or not final.hostname:
                    return "HATA: Web sayfası güvenli bir adrese yönlendirilmedi."
                payload = response.read(1_000_001)
                if len(payload) > 1_000_000:
                    payload = payload[:1_000_000]
                charset = response.headers.get_content_charset() or "utf-8"
                source = payload.decode(charset, errors="replace")
                if "html" not in response.headers.get("Content-Type", "").casefold() and not re.search(r"<html\b", source, re.I):
                    text = source
                    title = ""
                else:
                    parser = TextExtractor()
                    parser.feed(source)
                    title = " ".join(parser.title.split())
                    text = " ".join(" ".join(parser.parts).split())
                text = text[:max_chars]
                header = f"Başlık: {title}\n" if title else ""
                notice = "\n[Sayfa içeriği uzunluk sınırı nedeniyle kısaltıldı.]" if len(text) >= max_chars else ""
                return f"{header}URL: {response.geturl()}\n\n{text}{notice}"
        except (OSError, TimeoutError, urllib.error.URLError, UnicodeError) as exc:
            return f"Web sayfası okunamadı: {exc}"


@register_tool
class WebSearchTool(Tool):
    name = "web_ara"
    description = "DuckDuckGo ile internette arama yapar."
    intents = frozenset({"WEB_SEARCH"})
    parameters = {
        "type": "object", "properties": {
            "sorgu": {"type": "string", "description": "Arama sorgusu."},
        }, "required": ["sorgu"],
    }

    def execute(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> str:
        return WebService.web_search(str(arguments.get("sorgu", "")))

    def activity_text(self, arguments: dict[str, object], result: str) -> str:
        query = str(arguments.get("sorgu", "")).strip() or "sorgu"
        if any(term in result.casefold() for term in ("arama hatası", "bulunamadı", "❌")):
            return f"⚠️ Web araması tamamlanamadı: “{query}”"
        return f"🔍 Web arandı: “{query}”"


@register_tool
class WebFetchTool(Tool):
    name = "url_oku"
    description = "Verilen herkese açık HTTP(S) web sayfasının script/style içermeyen metnini okur."
    intents = frozenset({"WEB_SEARCH"})
    parameters = {
        "type": "object", "properties": {
            "url": {"type": "string", "description": "Tam http(s) URL."},
        }, "required": ["url"],
    }

    def execute(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> str:
        return WebService.fetch_page(str(arguments.get("url", "")))

    def activity_text(self, arguments: dict[str, object], result: str) -> str:
        if result.startswith("HATA:") or result.startswith("Web sayfası okunamadı:"):
            return "⚠️ Web sayfası okunamadı"
        return f"🌐 Web sayfası okundu: {str(arguments.get('url', ''))[:120]}"


@register_tool
class WebFetchAliasTool(WebFetchTool):
    """English tool-name alias kept for models trained on web_fetch schemas."""

    name = "web_fetch"
    description = "Verilen herkese açık HTTP(S) web sayfasının temiz metnini okur."
