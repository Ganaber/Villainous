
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


def _heroes_on_board(player: "Player") -> int:
    return sum(1 for location in player.board.locations
               for card in location.top_cards if card.type == const.HERO)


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


def requires_ally_on_board() -> PlayCondition:
    """Playable only while the owner has at least one ally on the board.

    Used by items that attach to an ally (Bow and Arrows), so they cannot be
    played with nothing to attach to.
    """
    def predicate(game_state: "GameState", owner: "Player") -> bool:
        return _allies_on_board(owner) > 0
    return predicate


def requires_hero_on_board() -> PlayCondition:
    """Playable only while the owner has at least one hero on the board.

    Used by fate cards that need a hero to target (Steal from the Rich).
    """
    def predicate(game_state: "GameState", owner: "Player") -> bool:
        return _heroes_on_board(owner) > 0
    return predicate


def hero_outside_jail() -> PlayCondition:
    """Playable only while a hero is on the board somewhere other than the Jail.

    Used by Imprison, which moves a hero to the Jail.
    """
    def predicate(game_state: "GameState", owner: "Player") -> bool:
        jail = const.wtia_prince_john.THE_JAIL
        return any(card.type == const.HERO and location.name != jail
                   for location in owner.board.locations
                   for card in location.top_cards)
    return predicate


def can_vanquish() -> PlayCondition:
    """Playable only while the owner could actually defeat a hero on the board.

    Used by Set a Trap, which moves an ally (anywhere) and then vanquishes, so
    allies anywhere on the board count toward the total.
    """
    def predicate(game_state: "GameState", owner: "Player") -> bool:
        from engine.effects.common import _can_vanquish
        return _can_vanquish(owner, movable=True)
    return predicate


def all_of(*conditions: PlayCondition) -> PlayCondition:
    """Playable only when every given condition holds."""
    def predicate(game_state: "GameState", owner: "Player") -> bool:
        return all(condition(game_state, owner) for condition in conditions)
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