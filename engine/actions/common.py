"""Board action factories.

Each function wraps an effect from ``engine.effects.common`` in an ``Action``
with a label and an intent. Board actions are built before the game exists, so
they take no player: the effect resolves the current player at execution time.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from engine.actions.action import Action
from engine.cards.card import Card
from engine.constants import ACTIVATE, DISCARD, FATE, GAIN_POWER, MOVE, PLAY_CARD, REMOVE_ITEM, VANQUISH
from engine.effects.effect import Effect
import engine.effects.common as effects

if TYPE_CHECKING:
    from engine.game_state import GameState
    from engine.location import Location
    from engine.player import Player


def _location_name(location: "Location | str | int") -> str:
    return location.name if hasattr(location, "name") else str(location)


def pending(name: str, intent: str) -> Action:
    """A board action whose target is chosen at play time.

    The board is static, so actions like "Play a Card" or "Fate" cannot name a
    specific card. The effect asks the GameState's chooser instead.
    """
    builders = {
        PLAY_CARD: lambda: effects.play_card(),
        FATE: lambda: effects.fate(),
        VANQUISH: lambda: effects.vanquish(),
        MOVE: lambda: effects.move_ally_or_item(),
        DISCARD: lambda: effects.discard_cards(count=None, min_count=0),
        REMOVE_ITEM: lambda: effects.remove_removable_item(),
    }
    builder = builders.get(intent)
    if builder is None:
        raise ValueError(f"No chooser-backed effect for intent {intent!r}")
    return Action(name=name, effect=builder(), intent=intent)


# ===== Common actions on boards =====
def gain_power(amount: int) -> Action:
    return Action(
        name=f"Gain {amount} Power",
        effect=effects.gain_power(amount),
        intent=GAIN_POWER,
        amount=amount,
    )


def play_card(card: Card, location: "Location | str | int | None" = None,
              top: bool = False) -> Action:
    return Action(
        name=f"Play {card.name}",
        effect=effects.play_card(card, location, top),
        intent=PLAY_CARD,
    )


def activate(activated: effects.Effect | Card) -> Action:
    return Action(
        name=f"Activate {activated.name}",
        effect=effects.activate(activated),
        intent=ACTIVATE,
    )


def remove_item() -> Action:
    """Pay to remove a removable item (Clever Disguise) from a hero."""
    return Action(
        name="Remove an Item",
        effect=effects.remove_removable_item(),
        intent=REMOVE_ITEM,
    )


def fate(fated_player: "Player | str | None" = None) -> Action:
    return Action(
        name="Fate",
        effect=effects.fate(fated_player),
        intent=FATE,
    )


def move_ally_or_item(card: Card, new_location: "Location | str | int",
                      adjacent: bool = True) -> Action:
    return Action(
        name=f"Move {card.name} to {_location_name(new_location)}",
        effect=effects.move_ally_or_item(card, new_location, adjacent),
        intent=MOVE,
    )


def move_hero(card: Card, new_location: "Location | str | int",
              adjacent: bool = True) -> Action:
    return Action(
        name=f"Move Hero to {_location_name(new_location)}",
        effect=effects.move_hero(card, new_location, adjacent),
        intent=MOVE,
    )


def vanquish(hero: Card, allies: list[Card]) -> Action:
    return Action(
        name=f"Vanquish {hero.name}",
        effect=effects.vanquish(hero, allies),
        intent=VANQUISH,
    )


def discard_cards(cards: list[Card]) -> Action:
    return Action(
        name=f"Discard {len(cards)} Card(s)",
        effect=effects.discard_cards(cards),
        intent=DISCARD,
    )

# ===== End of common actions on boards =====