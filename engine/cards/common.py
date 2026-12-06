
"""Shared play-condition predicates.

A card's ``can_play`` is a callable that takes the GameState and returns whether
the card may be played right now. These factories build the common ones; the
GameState is supplied when the card is checked, not when it is built.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Callable

import engine.constants as const

if TYPE_CHECKING:
    from engine.game_state import GameState

PlayCondition = Callable[["GameState"], bool]


# ===== Used for can_play =====
def can_pay_cost(cost: int) -> PlayCondition:
    """Playable only if the current player can afford ``cost``."""
    def predicate(game_state: "GameState") -> bool:
        return game_state.get_current_player().power.can_afford(cost)
    return predicate


def king_richard_stopper() -> PlayCondition:
    """Playable only while King Richard is NOT on the current player's board."""
    def predicate(game_state: "GameState") -> bool:
        return not game_state.get_current_player().board.contains(const.wtia_prince_john.KING_RICHARD)
    return predicate


def prince_john_can_pay_cost(cost: int) -> PlayCondition:
    """Affordable and not blocked by King Richard."""
    def predicate(game_state: "GameState") -> bool:
        return can_pay_cost(cost)(game_state) and king_richard_stopper()(game_state)
    return predicate