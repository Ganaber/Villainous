from __future__ import annotations

from engine.board import Board
from engine.cards.card import Card
from engine.constants import FATE, HAND_SIZE
from engine.deck import Deck
from engine.location import Location
from engine.resource import Resource
from engine.villain import Villain

# A seat in the game: which villain is being played, plus all of that realm's live state.
class Player:
    """One player's realm state.

    These are low-level state helpers (draw, discard, move the mover). Anything
    that costs power or fires card triggers is an Effect, not a method here.
    """

    def __init__(self, username: str, villain: Villain, villain_deck: Deck,
                 fate_deck: Deck, board: Board) -> None:
        self.username: str = username
        self.villain: Villain = villain
        self.villain_deck: Deck = villain_deck
        self.fate_deck: Deck = fate_deck
        self.board: Board = board
        self.power: Resource = Resource(0, "Power")
        self.hand: list[Card] = []
        self.mover_location: int = -1  # starts off the board (portrait)
        self.has_moved: bool = False  # the mover may move only once per turn
        self.condition_played: bool = False  # one condition per opponent turn
        self.controller = None  # per-player chooser (an AI); None = use the default

    # Shuffle both decks, take starting power, draw opening hand. Call once at start of game
    def setup(self, starting_power: int = 0) -> None:
        self.villain_deck.shuffle()
        self.fate_deck.shuffle()
        self.power.set_resource(starting_power)
        self.hand.clear()
        self.mover_location = -1
        self.has_moved = False
        self.condition_played = False
        self.refill_hand()

    def gain_power(self, amount: int) -> int:
        return self.power.gain_resource(amount)

    def spend_power(self, amount: int) -> int:
        return self.power.spend_resource(amount)

    def draw_cards(self, amount: int = 1) -> list[Card]:
        drawn_cards = self.villain_deck.draw(amount)
        for card in drawn_cards:
            card.turns_in_hand = 0  # freshly drawn: staleness clock restarts
        self.hand.extend(drawn_cards)
        return drawn_cards

    # Top the hand back up to HAND_SIZE, at the end of a turn
    def refill_hand(self) -> list[Card]:
        missing = HAND_SIZE - len(self.hand)
        if missing <= 0:
            return []
        return self.draw_cards(missing)

    # Discard a card from hand. Hand discards do NOT fire ON_DISCARD.
    def _discard_card(self, card: Card) -> bool:
        if card not in self.hand:
            return False

        self.hand.remove(card)
        self._deck_for(card).discard(card)
        return True

    def discard_cards(self, cards: list[Card]) -> list[Card]:
        return [card for card in cards if self._discard_card(card)]

    def remove_card_from_hand(self, card: Card) -> bool:
        if card not in self.hand:
            return False

        self.hand.remove(card)
        return True

    def _deck_for(self, card: Card) -> Deck:
        return self.fate_deck if card.deck_type == FATE else self.villain_deck

    # The mover may go to any location except the one it's already on, at the start of turn
    def move_mover(self, new_location: int) -> bool:
        # TODO: Account for Maleficent's and Syndrome's stay at current location
        if self.has_moved:
            return False
        if not 0 <= new_location < len(self.board):
            return False
        if new_location == self.mover_location:
            return False
        self.mover_location = new_location
        self.has_moved = True
        return True

    def is_on_board(self) -> bool:
        return self.mover_location >= 0

    def current_location(self) -> Location | None:
        return self.board.location_at(self.mover_location) if self.is_on_board() else None

    def add_card_to_location(self, card: Card, location: Location | str | int, top: bool) -> None:
        self.board.get_location(location).add(card, top)

    def remove_card_from_location(self, card: Card, location: Location | str | int, top: bool) -> bool:
        return self.board.get_location(location).remove(card, top)

    def __repr__(self) -> str:
        return f"Player({self.username!r}, {self.villain.name!r})"