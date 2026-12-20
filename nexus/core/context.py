"""Approximate model context accounting shared by the agent and UI."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

SUMMARY_PREFIX = "Önceki sohbet özeti; kullanıcı bağlamı olarak kullan:\n"


def token_ratio(value: float) -> float:
    return min(4.5, max(2.0, float(value)))


def image_characters(count: int, ratio: float) -> int:
    return max(0, count) * int(ratio * 768)


@dataclass(frozen=True)
class ContextBudget:
    used_tokens: int
    budget_tokens: int
    num_ctx: int
    archived_messages: int = 0

    @property
    def percent(self) -> int:
        if self.num_ctx <= 0:
            return 0
        return min(100, round(self.used_tokens * 100 / self.num_ctx))

    @property
    def budget_percent(self) -> int:
        if self.budget_tokens <= 0:
            return 0
        return min(100, round(self.used_tokens * 100 / self.budget_tokens))

    @property
    def needs_attention(self) -> bool:
        return self.archived_messages > 0 or self.budget_percent >= 85


def estimate_tokens(
    messages: Sequence[Mapping[str, object]], token_char_ratio: float,
    *, history_characters: int = 0,
) -> int:
    ratio = token_ratio(token_char_ratio)
    characters = max(0, history_characters)
    for message in messages:
        characters += len(str(message.get("content", "")))
        calls = message.get("tool_calls")
        if calls:
            characters += len(json.dumps(calls, ensure_ascii=False, default=str))
        images = message.get("images")
        if isinstance(images, (list, tuple)):
            characters += image_characters(len(images), ratio)
    return int(characters / ratio)


def calculate_context_budget(
    messages: Sequence[Mapping[str, object]],
    num_ctx: int,
    token_char_ratio: float,
    archived_messages: int = 0,
    reserve_ratio: float = 0.82,
    *, history_characters: int = 0,
) -> ContextBudget:
    capacity = max(1, int(num_ctx))
    reserve = min(0.95, max(0.5, float(reserve_ratio)))
    return ContextBudget(
        used_tokens=estimate_tokens(messages, token_char_ratio, history_characters=history_characters),
        budget_tokens=max(1, int(capacity * reserve)),
        num_ctx=capacity,
        archived_messages=max(0, int(archived_messages)),
    )
