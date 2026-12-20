from __future__ import annotations

from nexus.core.context import calculate_context_budget, estimate_tokens


def test_context_budget_uses_configured_token_ratio_and_reserve() -> None:
    messages = [{"role": "user", "content": "x" * 3000}]
    assert estimate_tokens(messages, 3.0) == 1000

    budget = calculate_context_budget(messages, 2048, 3.0)
    assert budget.used_tokens == 1000
    assert budget.budget_tokens == int(2048 * 0.82)
    assert budget.percent == 49
    assert not budget.needs_attention


def test_context_budget_warns_when_archived_history_exists_or_capacity_is_near() -> None:
    archived = calculate_context_budget([], 1024, 3.0, archived_messages=8)
    near_limit = calculate_context_budget([{"content": "x" * 2200}], 1024, 3.0)

    assert archived.percent == 0
    assert archived.needs_attention
    assert near_limit.percent == 72
    assert near_limit.budget_percent >= 85
    assert near_limit.needs_attention
