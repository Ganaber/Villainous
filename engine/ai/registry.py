"""AI registry.

Maps a stable key to an AI class, so the UI (or a config) can pick an AI by name
and new AIs are easy to add:

    from engine.ai.registry import make_ai, available_ais
    player.controller = make_ai("random_action")

Heuristic opponents can also be selected by weight file. A choice key of the
form ``heuristic:<opponent>`` builds a ``HeuristicAI`` from that opponent's JSON
(e.g. ``heuristic:opponent_weights``); a bare ``heuristic`` uses the default
weights. See ``engine.ai.opponents``.
"""
from __future__ import annotations

from engine.ai.base import AI
from engine.ai.heuristic import HeuristicAI
from engine.ai.ismcts import ISMCTSAI
from engine.ai.opponents import available_opponents, opponent_weights_path
from engine.ai.random_action import RandomActionAI

# key -> AI class. Add new AIs here.
AI_REGISTRY: dict[str, type[AI]] = {
    "heuristic": HeuristicAI,
    "ismcts": ISMCTSAI,
    "random_action": RandomActionAI,
}

HEURISTIC_PREFIX = "heuristic:"
ISMCTS_PREFIX = "ismcts:"


def make_ai(key: str, seed: int | None = None) -> AI:
    """Build an AI by registry key.

    ``heuristic:<opponent>`` builds a ``HeuristicAI`` from that opponent's
    weights file, and ``ismcts:<opponent>`` builds an ``ISMCTSAI`` that searches
    with those weights; any other key is a plain registry key.
    """
    if key.startswith(HEURISTIC_PREFIX):
        opponent = key[len(HEURISTIC_PREFIX):]
        return HeuristicAI(seed=seed, weights_path=opponent_weights_path(opponent))
    if key.startswith(ISMCTS_PREFIX):
        opponent = key[len(ISMCTS_PREFIX):]
        return ISMCTSAI(seed=seed, weights_path=opponent_weights_path(opponent))
    if key not in AI_REGISTRY:
        raise KeyError(f"Unknown AI {key!r}. Known: {sorted(AI_REGISTRY)}")
    return AI_REGISTRY[key](seed)


def available_ais() -> list[str]:
    return sorted(AI_REGISTRY)


def available_ai_choices() -> list[str]:
    """Selectable AI keys: plain AIs plus one weighted entry per opponent."""
    choices = list(available_ais())
    for opponent in available_opponents():
        choices.append(f"{HEURISTIC_PREFIX}{opponent}")
        choices.append(f"{ISMCTS_PREFIX}{opponent}")
    return choices


def ai_choice_label(key: str) -> str:
    """Human-readable label for a choice key (used by the selection UI)."""
    if key.startswith(HEURISTIC_PREFIX):
        return f"heuristic ({key[len(HEURISTIC_PREFIX):]})"
    if key.startswith(ISMCTS_PREFIX):
        return f"ismcts ({key[len(ISMCTS_PREFIX):]})"
    return key
