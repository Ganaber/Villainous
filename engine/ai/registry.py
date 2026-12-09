"""AI registry.

Maps a stable key to an AI class, so the UI (or a config) can pick an AI by name
and new AIs are easy to add:

    from engine.ai.registry import make_ai, available_ais
    player.controller = make_ai("random_action")
"""
from __future__ import annotations

from engine.ai.base import AI
from engine.ai.heuristic import HeuristicAI
from engine.ai.random_action import RandomActionAI

# key -> AI class. Add new AIs here.
AI_REGISTRY: dict[str, type[AI]] = {
    "heuristic": HeuristicAI,
    "random_action": RandomActionAI,
}


def make_ai(key: str, seed: int | None = None) -> AI:
    """Build an AI by registry key."""
    if key not in AI_REGISTRY:
        raise KeyError(f"Unknown AI {key!r}. Known: {sorted(AI_REGISTRY)}")
    return AI_REGISTRY[key](seed)


def available_ais() -> list[str]:
    return sorted(AI_REGISTRY)
