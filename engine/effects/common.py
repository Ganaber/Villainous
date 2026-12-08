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
from engine.constants import ALLY, CONDITION, EFFECT, FATE, HERO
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
        # A card being resolved targets its owner; otherwise the current player.
        return game_state.resolving_player or game_state.get_current_player()
    if isinstance(ref, str):
        found = game_state.get_player_by_username(ref) or game_state.get_player_by_villain(ref)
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


def _strength(card: Card, player: Player | None = None) -> int:
    """Effective strength: own strength, attached items, and any auras here.

    Auras (Nutsy, Trigger, Alan-A-Dale) add strength to *other* cards at the same
    location, so they disappear automatically when the source moves or leaves.
    ``aura_target`` limits an aura to a card type (default: allies).
    """
    total = getattr(card, "strength", 0) or 0
    total += sum(getattr(item, "strength", 0) or 0 for item in getattr(card, "attached_items", []))
    if player is not None:
        location = _find_location(player, card)
        if location is not None:
            card_type = getattr(card, "type", "")
            for other in location.get_cards():
                if other is card:
                    continue
                target = getattr(other, "aura_target", None) or ALLY
                if target == card_type:
                    total += getattr(other, "aura_strength", 0)
    return total


def _heroes_on_board(player: Player) -> list[Card]:
    return [card for location in player.board.locations
            for card in location.top_cards if getattr(card, "type", "") == HERO]


# Cost reduction from cards at the player's current location (King Richard's Crown).
def _cost_reduction(player: Player) -> int:
    location = player.current_location()
    if location is None:
        return 0
    return sum(getattr(card, "cost_reduction", 0) for card in location.get_cards())


# Cost increase from cards anywhere on the board (Robin Hood).
def _cost_increase(player: Player) -> int:
    return sum(getattr(card, "cost_increase", 0)
               for location in player.board.locations for card in location.get_cards())


def _effective_cost(player: Player, card: Card) -> int:
    return max(0, card.cost - _cost_reduction(player) + _cost_increase(player))


# Fire ON_HERO_PLAYED on every card already at the location a hero just landed on.
def _fire_hero_played(location: "Location", game_state: "GameState") -> None:
    for card in location.get_cards():
        card.on_hero_played(game_state)


def _deck_for(player: Player, card: Card):
    return player.fate_deck if getattr(card, "deck_type", "") == FATE else player.villain_deck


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


def gain_power_per_hero(player: PlayerRef = None) -> Effect:
    """Gain 1 Power for each hero on the player's board."""
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        target.gain_power(len(_heroes_on_board(target)))

    return Effect(name="Gain 1 Power per Hero", function=do_effect,
                  description="Gain 1 Power for each Hero on the board.")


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


def discard_cards(cards: list[Card] | None = None, count: int | None = 1,
                  player: PlayerRef = None, min_count: int | None = None) -> Effect:
    """Discard cards from hand. If ``cards`` is omitted, the chooser picks them.

    ``count`` is the maximum to discard; ``None`` means "as many as you like".
    ``min_count`` defaults to ``count`` (exactly ``count`` cards); pass 0 to let
    the player discard any number from 0 up to ``count``.
    """
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        if cards is not None:
            chosen = cards
        else:
            ceiling = len(target.hand) if count is None else count
            floor = ceiling if min_count is None else min_count
            chosen = game_state.choose_many(
                f"Discard up to {ceiling} card(s)", list(target.hand),
                min_count=floor, max_count=ceiling)
        for card in chosen:
            if card not in target.hand:
                raise ValueError(f"{card.name} was not in {target.username}'s hand")
            discard_card(card, player).execute(game_state)

    if cards is not None:
        label = f"Discard {len(cards)} card(s)"
    elif count is None:
        label = "Discard any number of cards"
    else:
        label = f"Discard {count} card(s)"
    return Effect(name=label, function=do_effect)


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
def play_card(card: Card | None = None, location: LocationRef | None = None,
              top: bool = False, player: PlayerRef = None, free: bool = False) -> Effect:
    """Pay the cost, resolve the card, then place it.

    Allies and items go to a location (items attach to a host); heroes go to the
    top zone. Conditions and effects resolve from hand and are discarded -- they
    are never placed on the board.

    If ``card`` or ``location`` is omitted, the chooser picks it at play time.
    ``free`` skips the power cost (e.g. Cowardice).
    """
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        chosen = card or game_state.choose(
            "Choose a card to play",
            [c for c in target.hand if c.is_playable(game_state, target)
             and (free or target.power.can_afford(_effective_cost(target, c)))],
        )
        if chosen not in target.hand:
            raise ValueError(f"{chosen.name} was not in {target.username}'s hand")
        if not chosen.is_playable(game_state, target):
            raise ValueError(f"{chosen.name} cannot be played")
        cost = 0 if free else _effective_cost(target, chosen)
        if not target.power.can_afford(cost):
            raise ValueError(f"{target.username} cannot afford {chosen.name}")

        card_type = getattr(chosen, "type", "")
        is_condition = card_type == CONDITION
        is_effect = card_type == EFFECT
        attaches_to = getattr(chosen, "attaches_to", None)

        target.remove_card_from_hand(chosen)
        if cost:
            target.spend_power(cost)

        destination = None
        if attaches_to:
            hosts = [c for loc in target.board.locations for c in loc.get_cards()
                     if getattr(c, "type", "") == attaches_to]
            if not hosts:
                raise ValueError(f"No {attaches_to} to attach {chosen.name} to")
            host = game_state.choose(f"Attach {chosen.name} to which {attaches_to}?", hosts)
            host.attached_items.append(chosen)
        elif not (is_condition or is_effect):
            if location is not None:
                destination = _location(target, location)
            else:
                # The player chooses where the card goes (any location).
                destination = game_state.choose("Choose a location", list(target.board.locations))
            # Heroes always sit in the top zone; other cards follow the caller's choice.
            destination.add(chosen, top or card_type == HERO)

        # The card's own effects resolve for its owner, even on an opponent's turn.
        previous = game_state.resolving_player
        game_state.resolving_player = target
        try:
            chosen.on_play(game_state)
        finally:
            game_state.resolving_player = previous

        if is_condition or is_effect:
            _deck_for(target, chosen).discard(chosen)   # resolve from hand, then discard
        elif card_type == HERO:
            _fire_hero_played(destination, game_state)

    return Effect(name="Play a card", function=do_effect)


def play_ally_free(player: PlayerRef = None) -> Effect:
    """Play an ally from hand for free (Cowardice)."""
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        allies = [c for c in target.hand if getattr(c, "type", "") == ALLY]
        if not allies:
            raise ValueError(f"{target.username} has no ally to play")
        chosen = game_state.choose("Choose an ally to play for free", allies)
        play_card(card=chosen, player=target, free=True).execute(game_state)

    return Effect(name="Play an ally for free", function=do_effect)


def move_card(card: Card | None = None, new_location: LocationRef | None = None,
              adjacent: bool = True, player: PlayerRef = None) -> Effect:
    """Move a card between locations. Adjacent moves respect board neighbours.

    If ``card`` or ``new_location`` is omitted, the chooser picks it.
    """
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        # Items attached to a host move with it and cannot be moved on their own.
        attached = {item for loc in target.board.locations
                    for host in loc.get_cards()
                    for item in getattr(host, "attached_items", [])}
        movable = [c for loc in target.board.locations for c in loc.get_cards()
                   if c not in attached]
        chosen = card or game_state.choose("Choose a card to move", movable)
        source = _find_location(target, chosen)
        if source is None:
            raise ValueError(f"{chosen.name} was not on {target.username}'s board")

        if new_location is not None:
            destination = _location(target, new_location)
        else:
            destination = game_state.choose("Choose a destination", target.board.get_adjacent_locations(source))

        if destination is source:
            raise ValueError(f"{chosen.name} is already at {destination.name}")
        if destination.name in getattr(chosen, "cannot_enter", []):
            raise ValueError(f"{chosen.name} cannot be moved to {destination.name}")
        if adjacent and destination not in target.board.get_adjacent_locations(source):
            raise ValueError(f"{destination.name} is not adjacent to {source.name}")

        top = chosen in source.top_cards
        source.remove(chosen, top)
        destination.add(chosen, top)
        chosen.on_move(game_state)

    return Effect(name="Move a card", function=do_effect)


def move_ally_or_item(card: Card | None = None, new_location: LocationRef | None = None,
                      adjacent: bool = True, player: PlayerRef = None) -> Effect:
    return move_card(card, new_location, adjacent, player)


def move_ally(card: Card | None = None, new_location: LocationRef | None = None,
              adjacent: bool = False, player: PlayerRef = None) -> Effect:
    """Move an ally to any location (default: not restricted to adjacent)."""
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        allies = [c for loc in target.board.locations for c in loc.bottom_cards
                  if getattr(c, "type", "") == ALLY]
        if not allies:
            return
        chosen = card or game_state.choose("Choose an ally to move", allies)
        source = _find_location(target, chosen)
        if source is None:
            raise ValueError(f"{chosen.name} is not on {target.username}'s board")

        if new_location is not None:
            destination = _location(target, new_location)
        else:
            others = [loc for loc in target.board.locations if loc is not source]
            destination = game_state.choose("Choose a destination", others)

        if destination is source:
            raise ValueError(f"{chosen.name} is already at {destination.name}")
        if adjacent and destination not in target.board.get_adjacent_locations(source):
            raise ValueError(f"{destination.name} is not adjacent to {source.name}")

        source.remove(chosen, False)
        destination.add(chosen, False)
        chosen.on_move(game_state)

    return Effect(name="Move an ally", function=do_effect)


def optional(effect: Effect, prompt: str = "Use this effect?") -> Effect:
    """Run ``effect`` only if the chooser confirms."""
    def do_effect(game_state: "GameState") -> None:
        if game_state.confirm(prompt):
            effect.execute(game_state)

    return Effect(name=f"Optional: {effect.name}", function=do_effect)


def move_self(adjacent: bool = False, player: PlayerRef = None) -> Effect:
    """Move the card currently resolving to a chosen location (Sheriff of Nottingham)."""
    def do_effect(game_state: "GameState") -> None:
        card = game_state.resolving_card
        if card is None:
            raise ValueError("move_self used outside a card resolution")
        target = _player(player, game_state)
        source = _find_location(target, card)
        if source is None:
            raise ValueError(f"{card.name} is not on {target.username}'s board")

        if adjacent:
            options = target.board.get_adjacent_locations(source)
        else:
            options = [loc for loc in target.board.locations if loc is not source]
        destination = game_state.choose(f"Move {card.name} to", options)

        top = card in source.top_cards
        source.remove(card, top)
        destination.add(card, top)
        card.on_move(game_state)

    return Effect(name="Move this card", function=do_effect)


def gain_power_if_hero_at_self(amount: int = 1, player: PlayerRef = None) -> Effect:
    """Gain Power if the card currently resolving shares its location with a hero."""
    def do_effect(game_state: "GameState") -> None:
        card = game_state.resolving_card
        target = _player(player, game_state)
        location = _find_location(target, card) if card is not None else None
        if location is not None and any(getattr(c, "type", "") == HERO for c in location.top_cards):
            target.gain_power(amount)

    return Effect(name=f"Gain {amount} Power if a Hero is here", function=do_effect)


def remove_attached_item(item: Card | None = None, player: PlayerRef = None) -> Effect:
    """Detach ``item`` (default: the resolving card) from its host and discard it."""
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        actual = item or game_state.resolving_card
        if actual is None:
            raise ValueError("remove_attached_item used outside a card resolution")
        for location in target.board.locations:
            for host in location.get_cards():
                if actual in getattr(host, "attached_items", []):
                    host.attached_items.remove(actual)
                    _deck_for(target, actual).discard(actual)
                    actual.on_discard(game_state)
                    return
        raise ValueError(f"{actual.name} is not attached to anything")

    return Effect(name="Remove attached item", function=do_effect)


def discard_named_at_self(card_name: str, player: PlayerRef = None) -> Effect:
    """Discard every card named ``card_name`` at the resolving card's location.

    The discarded cards do NOT fire their triggers (Friar Tuck discards Warrants
    before they can react to him being played).
    """
    def do_effect(game_state: "GameState") -> None:
        card = game_state.resolving_card
        target = _player(player, game_state)
        location = _find_location(target, card) if card is not None else None
        if location is None:
            return
        for other in list(location.get_cards()):
            if other is not card and other.name == card_name:
                location.remove(other, other in location.top_cards)
                _deck_for(target, other).discard(other)

    return Effect(name=f"Discard all {card_name}", function=do_effect)


def steal_power_to_hero(victim: PlayerRef, max_amount: int = 4, player: PlayerRef = None) -> Effect:
    """Steal up to ``max_amount`` Power from ``victim`` and store it on a chosen hero.

    The power returns to the victim when that hero is defeated.
    """
    def do_effect(game_state: "GameState") -> None:
        thief = _player(player, game_state)
        target = _player(victim, game_state)
        heroes = [c for loc in target.board.locations for c in loc.top_cards
                  if getattr(c, "type", "") == HERO]
        if not heroes:
            return

        hero = game_state.choose("Attach stolen Power to which hero?", heroes)
        limit = min(max_amount, target.power.amount)
        amount = game_state.choose("How much Power to steal?", list(range(limit + 1)))
        target.spend_power(amount)
        hero.stored_power += amount

    return Effect(name="Steal Power", function=do_effect)


def return_self_to_deck(shuffle: bool = True, player: PlayerRef = None) -> Effect:
    """Return the resolving card from the discard pile back into its deck (Toby)."""
    def do_effect(game_state: "GameState") -> None:
        card = game_state.resolving_card
        if card is None:
            raise ValueError("return_self_to_deck used outside a card resolution")
        target = _player(player, game_state)
        deck = _deck_for(target, card)
        if card in deck.discard_pile:
            deck.discard_pile.remove(card)
        deck.put_on_top(card)
        if shuffle:
            deck.shuffle()

    return Effect(name="Return to deck", function=do_effect)


def play_named_at_self_location(card_name: str, player: PlayerRef = None) -> Effect:
    """Play the named card to the resolving card's location, from anywhere.

    Used by Maid Marian: when she is defeated, Robin Hood is played to her
    location wherever he is (board, deck, or discard). Any items attached to him
    are discarded first.
    """
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        location = game_state.resolving_location
        if location is None:
            return

        found = None
        for deck in (target.villain_deck, target.fate_deck):
            found = deck.find(card_name)
            if found is not None:
                deck.delete(found)
                break
        if found is None:
            for loc in target.board.locations:
                for card in loc.get_cards():
                    if card.name == card_name:
                        found = card
                        loc.remove(card, card in loc.top_cards)
                        break
                if found is not None:
                    break
        if found is None:
            return

        for item in list(found.attached_items):
            _deck_for(target, item).discard(item)
        found.attached_items = []

        location.add(found, True)
        found.on_play(game_state)

    return Effect(name=f"Play {card_name}", function=do_effect)


def steal_power_to_self(victim: PlayerRef, max_amount: int = 4, player: PlayerRef = None) -> Effect:
    """Steal up to ``max_amount`` Power from ``victim`` and store it on the resolving card.

    The power returns to the victim when that card is defeated (Little John).
    """
    def do_effect(game_state: "GameState") -> None:
        card = game_state.resolving_card
        if card is None:
            raise ValueError("steal_power_to_self used outside a card resolution")
        target = _player(victim, game_state)
        limit = min(max_amount, target.power.amount)
        amount = game_state.choose("How much Power to steal?", list(range(limit + 1)))
        target.spend_power(amount)
        card.stored_power += amount

    return Effect(name="Steal Power onto self", function=do_effect)


def fire_start_of_turn(player: Player, game_state: "GameState") -> None:
    """Fire START_OF_TURN on every card on the player's board.

    Called by GameState when a turn enters START_OF_TURN.
    """
    for location in player.board.locations:
        for card in list(location.get_cards()):
            card.on_start_of_turn(game_state)


def move_hero(card: Card | None = None, new_location: LocationRef | None = None,
              adjacent: bool = True, player: PlayerRef = None) -> Effect:
    return move_card(card, new_location, adjacent, player)


def move_hero_to(destination: LocationRef, exclude: LocationRef | None = None,
                 player: PlayerRef = None) -> Effect:
    """Move a chosen hero to ``destination``, ignoring heroes already at ``exclude``."""
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        excluded = _location(target, exclude) if exclude is not None else None
        candidates = [card for location in target.board.locations if location is not excluded
                      for card in location.top_cards if getattr(card, "type", "") == HERO]
        if not candidates:
            return

        chosen = game_state.choose("Choose a hero to move", candidates)
        source = _find_location(target, chosen)
        dest = _location(target, destination)
        if source is dest:
            raise ValueError(f"{chosen.name} is already at {dest.name}")
        if dest.name in getattr(chosen, "cannot_enter", []):
            raise ValueError(f"{chosen.name} cannot be moved to {dest.name}")

        top = chosen in source.top_cards
        source.remove(chosen, top)
        dest.add(chosen, top)
        chosen.on_move(game_state)

    return Effect(name="Move a hero", function=do_effect)


def vanquish(hero: Card | None = None, allies: list[Card] | None = None,
             player: PlayerRef = None, discard_allies: bool = True) -> Effect:
    """Remove the hero and the allies used, then discard all of them.

    An ally can only join if it is at the hero's location, or within its
    ``vanquish_range`` of it (Wolf Archers reach adjacent locations). The allies
    must have greater combined strength than the hero. Hero and allies are
    chosen if omitted.

    ``discard_allies=False`` (Intimidation) keeps the allies and their attached
    items on the board; only the hero is discarded.
    """
    def do_effect(game_state: "GameState") -> None:
        target = _player(player, game_state)
        heroes = [c for loc in target.board.locations for c in loc.top_cards]
        chosen_hero = hero or game_state.choose("Choose a hero to vanquish", heroes)
        hero_location = _find_location(target, chosen_hero)
        if hero_location is None:
            raise ValueError(f"{chosen_hero.name} is not on {target.username}'s board")
        if any(getattr(item, "prevents_vanquish", False) for item in chosen_hero.attached_items):
            raise ValueError(f"{chosen_hero.name} cannot be vanquished while an item protects it")

        def can_reach(ally: Card) -> bool:
            ally_location = _find_location(target, ally)
            if ally_location is None:
                return False
            if ally.name in getattr(chosen_hero, "immune_to", []):
                return False
            if ally_location is hero_location:
                return True
            return (getattr(ally, "vanquish_range", 0) >= 1
                    and ally_location in target.board.get_adjacent_locations(hero_location))

        candidates = [c for loc in target.board.locations for c in loc.bottom_cards if can_reach(c)]
        chosen_allies = allies if allies is not None else game_state.choose_many(
            "Choose allies to vanquish with", candidates, min_count=1)
        if any(not can_reach(ally) for ally in chosen_allies):
            raise ValueError("All allies must be within range of the vanquished hero")
        if sum(_strength(ally, target) for ally in chosen_allies) <= _strength(chosen_hero, target):
            raise ValueError(f"Not enough strength to vanquish {chosen_hero.name}")

        # Power stored on the hero (Steal from the Rich) returns to the villain.
        if chosen_hero.stored_power:
            target.gain_power(chosen_hero.stored_power)
            chosen_hero.stored_power = 0

        # Fire ON_VANQUISH for each ally used and everything attached to it.
        for ally in chosen_allies:
            ally.on_vanquish(game_state)
            for item in list(ally.attached_items):
                item.on_vanquish(game_state)

        # A protecting item (Bow and Arrows) is discarded instead of its ally.
        discarded: list[Card] = [chosen_hero]
        if discard_allies:
            for ally in chosen_allies:
                protectors = [item for item in ally.attached_items if getattr(item, "protects_ally", False)]
                if protectors:
                    discarded.extend(protectors)
                    ally.attached_items = [i for i in ally.attached_items if i not in protectors]
                else:
                    # The ally is discarded, so everything attached to it goes too.
                    discarded.append(ally)
                    discarded.extend(ally.attached_items)
                    ally.attached_items = []

        for card in discarded:
            location = _find_location(target, card)
            if location is not None:
                location.remove(card, card in location.top_cards)
            # Remember where it was, so ON_DISCARD effects can use it.
            game_state.resolving_location = location
            _deck_for(target, card).discard(card)
            card.on_discard(game_state)
            game_state.resolving_location = None

    return Effect(name="Vanquish", function=do_effect)


def fate(player: PlayerRef = None) -> Effect:
    """Fate a player: reveal 2 fate cards, play one, discard the other.

    With no explicit target, the current player fates an opponent. The fating
    player chooses which card to play and where it goes: a hero is placed at a
    chosen location (respecting ``cannot_enter``), an item attaches to a chosen
    host, and an effect card simply resolves.
    """
    def do_effect(game_state: "GameState") -> None:
        if player is None:
            current = game_state.get_current_player()
            opponents = [p for p in game_state.players if p is not current]
            target = (opponents[0] if len(opponents) == 1
                      else game_state.choose("Fate which player?", opponents))
        else:
            target = _player(player, game_state)
        revealed = target.fate_deck.draw(2)
        if not revealed:
            return

        def playable(card) -> bool:
            """A fate card can only be played if it has something to resolve on."""
            if not card.is_playable(game_state, target):
                return False
            attaches_to = getattr(card, "attaches_to", None)
            if attaches_to:
                return any(getattr(c, "type", "") == attaches_to
                           for loc in target.board.locations for c in loc.get_cards())
            if getattr(card, "type", "") == HERO:
                return any(loc.name not in getattr(card, "cannot_enter", [])
                           for loc in target.board.locations)
            return True

        # Show every revealed card, but only let the player pick a playable one.
        disabled = [c for c in revealed if not playable(c)]
        if len(disabled) == len(revealed):
            for card in revealed:
                target.fate_deck.discard(card)
            return

        chosen = game_state.choose("Choose a fate card to play", revealed, disabled)
        for other in revealed:
            if other is not chosen:
                target.fate_deck.discard(other)

        card_type = getattr(chosen, "type", "")
        attaches_to = getattr(chosen, "attaches_to", None)

        if attaches_to:
            hosts = [c for loc in target.board.locations for c in loc.get_cards()
                     if getattr(c, "type", "") == attaches_to]
            if not hosts:
                target.fate_deck.discard(chosen)
                return
            host = game_state.choose(f"Attach {chosen.name} to which {attaches_to}?", hosts)
            host.attached_items.append(chosen)
            chosen.on_play(game_state)
        elif card_type == HERO:
            options = [loc for loc in target.board.locations
                       if loc.name not in getattr(chosen, "cannot_enter", [])]
            location = game_state.choose("Choose where to play the hero", options)
            location.add(chosen, True)
            chosen.on_play(game_state)
            _fire_hero_played(location, game_state)
        else:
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
