"""Dependency-free, escaped conversation export formats."""

from __future__ import annotations

import html
import json
import re
from collections.abc import Mapping, Sequence
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from nexus.markdown import code_blocks

_ROLE_LABELS = {
    "user": "Siz", "assistant": "Nexus", "tool": "Araç adımı",
    "thinking": "Düşünme süreci", "analysis": "Düşünme süreci",
}
_CODE_EXTENSIONS = {
    "python": "py", "py": "py", "javascript": "js", "js": "js", "typescript": "ts",
    "ts": "ts", "html": "html", "css": "css", "json": "json", "bash": "sh",
    "sh": "sh", "powershell": "ps1", "ps1": "ps1", "sql": "sql", "xml": "xml",
    "yaml": "yml", "rust": "rs", "go": "go", "java": "java", "c": "c", "cpp": "cpp",
}
_FALLBACK_PALETTE = {
    "window": "#0d1117", "surface": "#161b22", "code": "#0b0f14",
    "text": "#e6edf3", "muted": "#8b949e", "border": "#30363d", "accent": "#3fb950",
}


def _messages_json(conversation: Mapping[str, object], messages: Sequence[Mapping[str, object]]) -> str:
    clean_conversation = dict(conversation)
    clean_messages = [dict(message) for message in messages]
    return json.dumps(
        {"conversation": clean_conversation, "messages": clean_messages},
        ensure_ascii=False, indent=2, default=str,
    )


def render_conversation_markdown(
    title: str, messages: Sequence[Mapping[str, object]],
) -> str:
    blocks = [f"# {title}"]
    for message in messages:
        role = str(message.get("role", "assistant"))
        label = _ROLE_LABELS.get(role, "Nexus")
        blocks.append(f"## {label}\n\n{str(message.get('content', ''))}")
    return "\n\n---\n\n".join(blocks) + "\n"


def _safe_palette(palette: Mapping[str, str] | None) -> dict[str, str]:
    result = dict(_FALLBACK_PALETTE)
    if palette is None:
        return result
    for name, value in palette.items():
        if name in result and re.fullmatch(r"#[0-9A-Fa-f]{6}", str(value)):
            result[name] = str(value)
    return result


def _render_html_content(content: str) -> str:
    pieces: list[str] = []
    last_end = 0
    for block in code_blocks(content):
        if not block.closed:
            continue
        plain = html.escape(content[last_end:block.start])
        pieces.append(plain.replace("\r\n", "\n").replace("\n", "<br>\n"))
        language = html.escape(block.language or "Kod")
        code = html.escape(block.code)
        pieces.append(
            f'<div class="code-label">{language}</div><pre><code>{code}</code></pre>'
        )
        last_end = block.end
    tail = html.escape(content[last_end:])
    pieces.append(tail.replace("\r\n", "\n").replace("\n", "<br>\n"))
    return "".join(pieces)


def render_conversation_html(
    title: str,
    messages: Sequence[Mapping[str, object]],
    palette: Mapping[str, str] | None = None,
) -> str:
    colors = _safe_palette(palette)
    cards: list[str] = []
    for message in messages:
        role = str(message.get("role", "assistant"))
        label = _ROLE_LABELS.get(role, "Nexus")
        body = _render_html_content(str(message.get("content", "")))
        if role in {"thinking", "analysis"}:
            cards.append(
                '<details class="thinking"><summary>Düşünme süreci</summary>'
                f'<div class="body">{body}</div></details>'
            )
        else:
            cards.append(
                f'<article class="message {html.escape(role, quote=True)}">'
                f'<h2>{html.escape(label)}</h2><div class="body">{body}</div></article>'
            )
    safe_title = html.escape(title)
    return f'''<!doctype html>
<html lang="tr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{safe_title}</title><style>
:root{{--background:{colors['window']};--surface:{colors['surface']};--code:{colors['code']};--text:{colors['text']};--muted:{colors['muted']};--border:{colors['border']};--accent:{colors['accent']}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--background);color:var(--text);font:15px/1.6 "Segoe UI",sans-serif}}
main{{max-width:920px;margin:0 auto;padding:32px 24px 64px}}h1{{font-size:25px;border-bottom:1px solid var(--border);padding-bottom:16px}}
.message,.thinking{{margin:18px 0;padding:18px 20px;background:var(--surface);border:1px solid var(--border);border-radius:10px}}
.message h2{{font-size:14px;color:var(--accent);margin:0 0 10px}}.thinking summary{{cursor:pointer;color:var(--muted);font-weight:600}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:var(--code);border:1px solid var(--border);padding:14px;border-radius:8px;overflow:auto}}
code{{font:13px/1.5 Consolas,"Courier New",monospace}}.code-label{{color:var(--muted);font:12px Consolas,monospace;margin-top:12px}}
.body{{overflow-wrap:anywhere}}footer{{color:var(--muted);font-size:12px;margin-top:28px}}
</style></head><body><main><h1>{safe_title}</h1>{''.join(cards)}<footer>Nexus Desktop sohbet dışa aktarımı</footer></main></body></html>'''


def extract_code_blocks(messages: Sequence[Mapping[str, object]]) -> list[tuple[str, str]]:
    blocks: list[tuple[str, str]] = []
    for message in messages:
        content = str(message.get("content", ""))
        blocks.extend((block.language.casefold(), block.code) for block in code_blocks(content) if block.closed)
    return blocks


def build_conversation_zip(
    conversation: Mapping[str, object], messages: Sequence[Mapping[str, object]],
) -> bytes:
    title = str(conversation.get("title", "Sohbet"))
    archive = BytesIO()
    with ZipFile(archive, mode="w", compression=ZIP_DEFLATED, compresslevel=6) as bundle:
        bundle.writestr("sohbet.md", render_conversation_markdown(title, messages))
        bundle.writestr("sohbet.json", _messages_json(conversation, messages))
        for index, (language, code) in enumerate(extract_code_blocks(messages), start=1):
            extension = _CODE_EXTENSIONS.get(language, "txt")
            bundle.writestr(f"kod/kod-{index:03d}.{extension}", code)
    return archive.getvalue()
