"""AI opponents.

Each AI is a Chooser (answers the engine's choices) plus a turn driver. Add a new
AI by subclassing ``AI`` and registering it in ``registry.py``.
"""
from engine.ai.base import AI
from engine.ai.heuristic import HeuristicAI
from engine.ai.ismcts import ISMCTSAI
from engine.ai.opponents import available_opponents, opponent_weights_path
from engine.ai.random_action import RandomActionAI
from engine.ai.registry import (
    AI_REGISTRY,
    ai_choice_label,
    available_ai_choices,
    available_ais,
    make_ai,
)

__all__ = [
    "AI",
    "HeuristicAI",
    "ISMCTSAI",
    "RandomActionAI",
    "AI_REGISTRY",
    "available_ais",
    "available_ai_choices",
    "ai_choice_label",
    "available_opponents",
    "opponent_weights_path",
    "make_ai",
]
