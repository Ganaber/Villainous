from engine.actions.action import Action
from engine.cards.card import Card
from engine.token import Token

class Location():
    """One board slot: the actions it offers and the cards/tokens sitting on it."""

    def __init__(self, name: str,
                top_actions: list[Action] | None = None,
                bottom_actions: list[Action] | None = None,
                top_cards: list[Card | Token] | None = None,
                bottom_cards: list[Card | Token] | None = None) -> None:
        self.name: str = name
        self.top_actions: list[Action] = list(top_actions or [])
        self.bottom_actions: list[Action] = list(bottom_actions or [])
        self.top_cards: list[Card | Token] = list(top_cards or [])
        self.bottom_cards: list[Card | Token] = list(bottom_cards or [])

    # adding card to location
    def add(self, card: Card | Token, top: bool) -> None:
        if top:
            self.top_cards.append(card)
        else:
            self.bottom_cards.append(card)

    # removing card from location
    def remove(self, card: Card | Token, top: bool) -> bool:
        cards = self.top_cards if top else self.bottom_cards
        if card in cards:
            cards.remove(card)
            return True
        return False

    # cards in the requested zone, top = heroes, bottom = villain's own cards
    def get_cards(self, top: bool | None = None) -> list[Card | Token]:
        if top is None:
            return self.top_cards + self.bottom_cards
        return self.top_cards if top else self.bottom_cards

    # every card of this name on the location, in any zone
    def search_by_name(self, name: str) -> list[Card | Token]:
        return [card for card in self.get_cards() if card.name == name]

    # Checking if location has card name
    def contains(self, name: str) -> bool:
        return bool(self.search_by_name(name))

    def is_empty(self) -> bool:
        return not self.top_cards and not self.bottom_cards

