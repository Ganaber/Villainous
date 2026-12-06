"""Reusable effect builders.

Every rule in the game is eventually one of these. Compound effects are just
``Effect.sequence(...)`` over the pieces below, so a card that "gains 1 Power and
draws a card" never needs custom code.

Every builder takes an optional player reference: a ``Player``, a username, or
``None`` for the player whose turn it is. That lets board actions be built before
the game exists.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Callable, TypeAlias

from engine.cards.card import Card
from engine.constants import FATE
from engine.effects.effect import Effect

if TYPE_CHECKING:
    from engine.game_state import GameState
    from engine.location import Location
    from engine.player import Player
    from engine.resource import Resource
    from engine.token import Token

# A builder can target a seat, a username, or the current player.
PlayerRef: TypeAlias = "Player | str | None"
LocationRef: TypeAlias = "Location | str | int"


# ===== Helpers =====
def _player(ref: PlayerRef, game_state: "GameState") -> Player:
    if ref is None:
        return game_state.get_current_player()
    if isinstance(ref, str):
        found = game_state.get_player_by_username(ref)
        if found is None:
            raise ValueError(f"Player {ref!r} was not found")
        return found
    return ref


def _location(player: Player, ref: LocationRef) -> Location:
    return player.board.get_location(ref)


def _find_location(player: Player, card: Card) -> "Location | None":
    for location in player.board.locations:
        if card in location.top_cards or card in location.bottom_cards:
            return location
    return None


def _strength(card: Card) -> int:
    return getattr(card, "strength", 0)


def _deck_for(player: Player, card: Card):
    return player.fate_deck if getattr(card, "deck_type", "") == FATE else player.villain_deck


# Fate cards (heroes) live in a location's top zone; use the first empty one.
def _first_free_location(player: Player) -> "Location":
    for location in player.board.locations:
        if not location.top_cards:
            return location
    return player.board.locations[0]


# ===== Zone changes: the base building blocks =====
def change_resource_amount(resource: "Resource", amount: int) -> Effect:
    action = "Gain" if amount >= 0 else "Lose"

    def do_effect(game_state: "GameState") -> None:
        if amount >= 0:
            resource.gain_resource(amount)
        else:
            resource.spend_resource(-amount)

    return Effect(name=f"{action} {resource.name}", function=do_effect,
                  description=f"{action} {abs(amount)} {resource.name}.")


def gain_power(amount: int, player: PlayerRef = None) -> Effect:
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        if amount >= 0:
            target.gain_power(amount)
        else:
            target.spend_power(-amount)

    return Effect(name=f"Gain {amount} Power", function=do_effect,
                  description=f"Gain {abs(amount)} Power.")


def draw_cards(amount: int = 1, player: PlayerRef = None) -> Effect:
    def do_effect(game_state: "GameState") -> None:
        _player(player, game_state).draw_cards(amount)

    return Effect(name=f"Draw {amount}", function=do_effect)


def add_card_to_hand(card: Card, player: PlayerRef = None) -> Effect:
    def do_effect(game_state: "GameState") -> None:
        _player(player, game_state).hand.append(card)

    return Effect(name="Add card to hand", function=do_effect,
                  description=f"Added {card.name} to hand.")


def remove_card_from_hand(card: Card, player: PlayerRef = None) -> Effect:
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        if not target.remove_card_from_hand(card):
            raise ValueError(f"{card.name} was not in {target.username}'s hand")

    return Effect(name="Remove card from hand", function=do_effect,
                  description=f"Removed {card.name} from hand.")


def discard_card(card: Card, player: PlayerRef = None) -> Effect:
    """Discard a card from hand, or from a location if it is on the board."""
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        if card in target.hand:
            target.remove_card_from_hand(card)
        else:
            location = _find_location(target, card)
            if location is None:
                raise ValueError(f"{card.name} was not on {target.username}'s board or hand")
            location.remove(card, card in location.top_cards)
            card.on_discard(game_state)
        _deck_for(target, card).discard(card)

    return Effect(name="Discard a card", function=do_effect,
                  description=f"Discarded {card.name}.")


def discard_cards(cards: list[Card], player: PlayerRef = None) -> Effect:
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        for card in cards:
            if card not in target.hand:
                raise ValueError(f"{card.name} was not in {target.username}'s hand")

    built = [discard_card(card, player) for card in cards]
    return Effect(name=f"Discard {len(cards)} cards", function=built)


def add_card_to_location(card: Card, location: LocationRef, top: bool = False,
                         player: PlayerRef = None) -> Effect:
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        _location(target, location).add(card, top)

    return Effect(name="Add card to location", function=do_effect,
                  description=f"Added {card.name} to a location.")


def remove_card_from_location(card: Card, location: LocationRef, top: bool | None = None,
                              player: PlayerRef = None) -> Effect:
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        resolved = _location(target, location)
        top_zone = (card in resolved.top_cards) if top is None else top
        if not resolved.remove(card, top_zone):
            raise ValueError(f"{card.name} was not at {resolved.name}")

    return Effect(name="Remove card from location", function=do_effect)


def add_card_to_discard_pile(card: Card, player: PlayerRef = None) -> Effect:
    def do_effect(game_state: "GameState") -> None:
        _deck_for(_player(player, game_state), card).discard(card)

    return Effect(name="Add card to discard pile", function=do_effect,
                  description=f"Added {card.name} to discard pile.")


def add_card_to_deck(card: Card, top: bool = True, player: PlayerRef = None) -> Effect:
    def do_effect(game_state: "GameState") -> None:
        deck = _deck_for(_player(player, game_state), card)
        (deck.put_on_top if top else deck.put_on_bottom)(card)

    where = "top" if top else "bottom"
    return Effect(name=f"Put card on {where} of deck", function=do_effect,
                  description=f"Put {card.name} on the {where} of the deck.")


# ===== Board actions =====
def play_card(card: Card, location: LocationRef, top: bool = False,
              player: PlayerRef = None) -> Effect:
    """Pay the cost, move the card from hand to the board, fire ON_PLAY."""
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        if card not in target.hand:
            raise ValueError(f"{card.name} was not in {target.username}'s hand")
        if not card.can_play(game_state):
            raise ValueError(f"{card.name} cannot be played")
        if not target.power.can_afford(card.cost):
            raise ValueError(f"{target.username} cannot afford {card.name}")

        target.remove_card_from_hand(card)
        target.spend_power(card.cost)
        _location(target, location).add(card, top)
        card.on_play(game_state)

    return Effect(name=f"Play {card.name}", function=do_effect)


def move_card(card: Card, new_location: LocationRef, adjacent: bool = True,
              player: PlayerRef = None) -> Effect:
    """Move a card between locations. Adjacent moves respect board neighbours."""
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        source = _find_location(target, card)
        if source is None:
            raise ValueError(f"{card.name} was not on {target.username}'s board")

        destination = _location(target, new_location)
        if destination is source:
            raise ValueError(f"{card.name} is already at {destination.name}")
        if adjacent and destination not in target.board.get_adjacent_locations(source):
            raise ValueError(f"{destination.name} is not adjacent to {source.name}")

        top = card in source.top_cards
        source.remove(card, top)
        destination.add(card, top)
        card.on_move(game_state)

    return Effect(name=f"Move {card.name}", function=do_effect,
                  description=f"Move {card.name}.")


def move_ally_or_item(card: Card, new_location: LocationRef, adjacent: bool = True,
                      player: PlayerRef = None) -> Effect:
    return move_card(card, new_location, adjacent, player)


def move_hero(card: Card, new_location: LocationRef, adjacent: bool = True,
              player: PlayerRef = None) -> Effect:
    return move_card(card, new_location, adjacent, player)


def vanquish(hero: Card, allies: list[Card], player: PlayerRef = None) -> Effect:
    """Remove the hero and the allies used, then discard all of them.

    Rules check: the allies must be at the hero's location and have greater
    combined strength than the hero.
    """
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        hero_location = _find_location(target, hero)
        if hero_location is None:
            raise ValueError(f"{hero.name} is not on {target.username}'s board")
        if any(_find_location(target, ally) is not hero_location for ally in allies):
            raise ValueError("All allies must be at the vanquished hero's location")
        if sum(_strength(ally) for ally in allies) <= _strength(hero):
            raise ValueError(f"Not enough strength to vanquish {hero.name}")

        for card in [hero, *allies]:
            hero_location.remove(card, card in hero_location.top_cards)
            _deck_for(target, card).discard(card)
            card.on_discard(game_state)

    names = ", ".join(ally.name for ally in allies) or "nothing"
    return Effect(name=f"Vanquish {hero.name}", function=do_effect,
                  description=f"Vanquish {hero.name} with {names}.")


def fate(player: PlayerRef = None, choose: Callable[[list[Card]], Card] | None = None) -> Effect:
    """Fate a player: reveal 2 fate cards, play one, discard the other.

    ``choose`` picks which revealed card is played. Without one the first is
    played; the UI layer should supply a chooser.
    """
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        revealed = target.fate_deck.draw(2)
        if not revealed:
            return

        chosen = choose(revealed) if choose else revealed[0]
        if chosen not in revealed:
            raise ValueError(f"{chosen.name} was not one of the revealed fate cards")

        for other in revealed:
            if other is not chosen:
                target.fate_deck.discard(other)

        location = _first_free_location(target)
        location.add(chosen, True)
        chosen.on_play(game_state)

    return Effect(name="Fate", function=do_effect)


def activate(activated: Effect | Card) -> Effect:
    def do_effect(game_state: "GameState") -> None:
        if isinstance(activated, Card):
            activated.on_activate(game_state)
        else:
            activated.execute(game_state)

    return Effect(name="Activate", function=do_effect,
                  description=f"Activate {activated.name}.")
