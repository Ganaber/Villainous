
"""Shared play-condition predicates.

A card's ``can_play`` is a callable ``(game_state, owner) -> bool``. ``owner`` is
the player who holds the card, which matters for condition cards played on an
opponent's turn. The GameState is supplied when the card is checked, not when it
is built.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Callable

import engine.constants as const

if TYPE_CHECKING:
    from engine.game_state import GameState
    from engine.player import Player

PlayCondition = Callable[["GameState", "Player"], bool]


def _allies_on_board(player: "Player") -> int:
    return sum(1 for location in player.board.locations
               for card in location.bottom_cards if card.type == const.ALLY)


# ===== Used for can_play =====
def can_pay_cost(cost: int) -> PlayCondition:
    """Playable only if the owner can afford ``cost``."""
    def predicate(game_state: "GameState", owner: "Player") -> bool:
        return owner.power.can_afford(cost)
    return predicate


def king_richard_stopper() -> PlayCondition:
    """Playable only while King Richard is NOT on the owner's board."""
    def predicate(game_state: "GameState", owner: "Player") -> bool:
        return not owner.board.contains(const.wtia_prince_john.KING_RICHARD)
    return predicate


def prince_john_can_pay_cost(cost: int) -> PlayCondition:
    """Affordable and not blocked by King Richard."""
    def predicate(game_state: "GameState", owner: "Player") -> bool:
        return can_pay_cost(cost)(game_state, owner) and king_richard_stopper()(game_state, owner)
    return predicate


# ===== Condition cards (played on an opponent's turn) =====
def cowardice_condition() -> PlayCondition:
    """Cowardice: only on an opponent's turn, when they have 3+ allies, and only
    if the owner holds an ally to play for free."""
    def predicate(game_state: "GameState", owner: "Player") -> bool:
        if owner is game_state.get_current_player():
            return False
        opponent = game_state.get_current_player()
        if _allies_on_board(opponent) < 3:
            return False
        return any(card.type == const.ALLY for card in owner.hand)
    return predicate


def greed_condition(min_power: int = 6) -> PlayCondition:
    """Greed: only on an opponent's turn, when they have ``min_power`` or more."""
    def predicate(game_state: "GameState", owner: "Player") -> bool:
        if owner is game_state.get_current_player():
            return False
        return game_state.get_current_player().power.amount >= min_power
    return predicate