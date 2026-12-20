"""Sanitizers for static, offline assistant artifact previews."""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

_HTML_TAGS = {
    "a", "b", "blockquote", "br", "caption", "code", "dd", "div", "dl", "dt",
    "em", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "i", "li", "ol", "p",
    "pre", "span", "strong", "sub", "sup", "table", "tbody", "td", "th", "thead",
    "tr", "ul",
}
_DROP_CONTENT_TAGS = {"iframe", "object", "embed", "form", "script", "noscript"}
_SVG_TAGS = {
    "svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon",
    "text", "tspan", "defs", "lineargradient", "radialgradient", "stop", "clippath",
}
_SVG_ATTRIBUTES = {
    "id", "x", "y", "x1", "x2", "y1", "y2", "width", "height", "viewbox", "d",
    "cx", "cy", "r", "rx", "ry", "points", "fill", "stroke", "stroke-width",
    "stroke-linecap", "stroke-linejoin", "opacity", "fill-opacity", "stroke-opacity",
    "transform", "offset", "stop-color", "stop-opacity", "font-size", "font-family",
    "font-weight", "text-anchor", "dominant-baseline", "clip-path", "xmlns", "version",
}


def _clean_css(value: str) -> str:
    css = re.sub(r"/\*.*?\*/", "", value, flags=re.DOTALL)
    css = re.sub(r"@import[^;]+;?", "", css, flags=re.IGNORECASE)
    css = re.sub(r"expression\s*\([^)]*\)", "", css, flags=re.IGNORECASE)
    css = re.sub(r"behavior\s*:[^;]+;?", "", css, flags=re.IGNORECASE)
    return re.sub(r"url\s*\(\s*(['\"]?)(?!#)[^)]*\)", "none", css, flags=re.IGNORECASE)


class _StaticHTMLSanitizer(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.output: list[str] = []
        self._suppressed_depth = 0
        self._in_style = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        clean_tag = tag.casefold()
        if self._suppressed_depth:
            if clean_tag in _DROP_CONTENT_TAGS:
                self._suppressed_depth += 1
            return
        if clean_tag in _DROP_CONTENT_TAGS:
            self._suppressed_depth = 1
            return
        if clean_tag == "style":
            self.output.append("<style>")
            self._in_style = True
            return
        if clean_tag not in _HTML_TAGS:
            return
        safe_attrs: list[str] = []
        for name, value in attrs:
            key = name.casefold()
            content = value or ""
            if key.startswith("on") or key in {"src", "srcset", "action", "formaction", "target"}:
                continue
            if key == "href":
                if not content.startswith("#"):
                    continue
            elif key == "style":
                content = _clean_css(content)
            elif key not in {"class", "title", "colspan", "rowspan", "align", "width", "height"}:
                continue
            safe_attrs.append(f' {key}="{html.escape(content, quote=True)}"')
        self.output.append(f"<{clean_tag}{''.join(safe_attrs)}>")

    def handle_endtag(self, tag: str) -> None:
        clean_tag = tag.casefold()
        if self._suppressed_depth:
            if clean_tag in _DROP_CONTENT_TAGS:
                self._suppressed_depth -= 1
            return
        if clean_tag == "style":
            self.output.append("</style>")
            self._in_style = False
            return
        if clean_tag in _HTML_TAGS and clean_tag not in {"br", "hr"}:
            self.output.append(f"</{clean_tag}>")

    def handle_data(self, data: str) -> None:
        if not self._suppressed_depth:
            if self._in_style:
                self.output.append(_clean_css(data))
                return
            self.output.append(html.escape(data))


def sanitize_html_artifact(source: str, limit: int = 200_000) -> str:
    parser = _StaticHTMLSanitizer()
    parser.feed(str(source)[:limit])
    parser.close()
    return "".join(parser.output)


def sanitize_svg_artifact(source: str, limit: int = 1_000_000) -> bytes:
    raw = str(source)[:limit]
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)", raw, re.IGNORECASE):
        raise ValueError("SVG içinde DTD veya özel entity kullanılamaz.")
    raw = re.sub(r"<\?xml[^>]*\?>", "", raw, flags=re.IGNORECASE)
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError("SVG biçimi okunamadı.") from exc
    if root.tag.rsplit("}", 1)[-1].casefold() != "svg":
        raise ValueError("SVG kök öğesi geçersiz.")
    for parent in list(root.iter()):
        for child in list(parent):
            if child.tag.rsplit("}", 1)[-1].casefold() not in _SVG_TAGS:
                parent.remove(child)
        for key in list(parent.attrib):
            local_key = key.rsplit("}", 1)[-1].casefold()
            value = parent.attrib[key]
            if local_key == "href":
                if not value.startswith("#"):
                    del parent.attrib[key]
            elif local_key == "style":
                parent.attrib[key] = _clean_css(value)
            elif local_key not in _SVG_ATTRIBUTES:
                del parent.attrib[key]
            elif re.search(r"javascript:|data:text/html|url\s*\(\s*(['\"]?)(?!#)", value, re.IGNORECASE):
                del parent.attrib[key]
    return ET.tostring(root, encoding="utf-8", xml_declaration=False)


def mermaid_static_preview(source: str) -> str:
    """Turn common Mermaid flowchart arrows into a safe, readable static diagram."""
    edges: list[tuple[str, str, str]] = []
    nodes: dict[str, str] = {}
    for line in str(source).splitlines()[:300]:
        match = re.search(r"([\w-]+)\s*(?:-->|-\.->|==>)\s*(?:\|([^|]*)\|\s*)?([\w-]+)", line)
        if not match:
            continue
        source_id, label, target_id = match.groups()
        nodes.setdefault(source_id, source_id)
        nodes.setdefault(target_id, target_id)
        edges.append((source_id, (label or "").strip(), target_id))
    if not edges:
        return f"<h3>Mermaid kaynak metni</h3><pre>{html.escape(source[:12000])}</pre>"
    rows = "".join(
        f"<tr><td>{html.escape(nodes[source_id])}</td>"
        f"<td>{html.escape(label + ' →' if label else '→')}</td>"
        f"<td>{html.escape(nodes[target_id])}</td></tr>"
        for source_id, label, target_id in edges
    )
    return f"<h3>Mermaid şeması · statik görünüm</h3><table>{rows}</table>"


def artifact_preview_html(language: str, source: str) -> str:
    normalized = language.casefold().strip()
    if normalized in {"html", "htm", "xhtml"}:
        return sanitize_html_artifact(source)
    if normalized in {"css"}:
        return f"<h3>CSS kaynak metni (çalıştırılmaz)</h3><pre>{html.escape(_clean_css(source)[:200_000])}</pre>"
    if normalized in {"js", "javascript", "typescript", "ts"}:
        return f"<h3>JavaScript önizlemede çalıştırılmaz</h3><pre>{html.escape(source[:200_000])}</pre>"
    if normalized in {"mermaid", "mmd"}:
        return mermaid_static_preview(source)
    return f"<pre>{html.escape(source[:200_000])}</pre>"
