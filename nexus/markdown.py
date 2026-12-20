"""Sohbet, dışa aktarım ve dosya önerileri için ortak kod bloğu ayrıştırıcısı."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

_OPENING = re.compile(r"[ \t]*(\x60{3,}|~{3,})([^\r\n]*)")


@dataclass(frozen=True)
class CodeBlock:
    start: int
    end: int
    language: str
    code: str
    closed: bool


def code_blocks(text: str) -> Iterator[CodeBlock]:
    """Dış çitten kısa iç çitleri ve satır içi ters tırnakları olduğu gibi koru."""
    fence = ""
    offset = 0
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        if not fence:
            match = _OPENING.fullmatch(body)
            if match:
                marker, info = match.groups()
                if marker[0] != "\x60" or "\x60" not in info:
                    fence = marker
                    language = info.split()[0] if info.strip() else ""
                    start = offset
                    content_start = offset + len(line)
        else:
            marker = body.strip(" \t")
            if len(marker) >= len(fence) and not marker.strip(fence[0]):
                content = text[content_start:offset].removesuffix("\n").removesuffix("\r")
                yield CodeBlock(start, offset + len(body), language, content, True)
                fence = ""
        offset += len(line)
    if fence:
        yield CodeBlock(start, len(text), language, text[content_start:], False)
