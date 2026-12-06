from __future__ import annotations

from typing import TYPE_CHECKING, Callable

from engine.effects.effect import Effect
from engine.cards.trigger_type import TriggerType
from engine.game_object import GameObject

if TYPE_CHECKING:
    from engine.game_state import GameState

# A card is data plus triggers: its behaviour comes from the effects it is given,
# so the same class covers every villain. Subclasses add fields (strength, etc).
class Card(GameObject):

    def __init__(self, name: str, cost: int,
                 front_image_path: str,
                 back_image_path: str,
                 type: str, deck_type: str,
                 effects: dict[TriggerType, Effect] | None = None,
                 can_play: Callable[["GameState"], bool] | None = None,
                 strength: int | None = None) -> None:
        super().__init__(front_image_path, back_image_path)
        self.name: str = name
        self.cost: int = cost
        self.type: str = type            # ALLY, ITEM, EFFECT, CONDITION, HERO...
        self.deck_type: str = deck_type  # VILLAIN or FATE
        self.effects: dict[TriggerType, Effect] = dict(effects or {})
        self.can_play: Callable[["GameState"], bool] = can_play or (lambda game_state: True)
        self.strength: int | None = strength
        self.attached_items: list[Card] = []

    # Whether this card may be played right now. Defaults to always playable.
    def is_playable(self, game_state: "GameState") -> bool:
        return bool(self.can_play(game_state))

    # when this card is played to the board
    def on_play(self, game_state: "GameState") -> None:
        if TriggerType.ON_PLAY in self.effects:
            self.effects[TriggerType.ON_PLAY].execute(game_state)

    # when this card is discarded from the board, not from the hand
    def on_discard(self, game_state: "GameState") -> None:
        if TriggerType.ON_DISCARD in self.effects:
            self.effects[TriggerType.ON_DISCARD].execute(game_state)

    # while this card is on the board
    def on_board(self, game_state: "GameState") -> None:
        if TriggerType.ON_BOARD in self.effects:
            self.effects[TriggerType.ON_BOARD].execute(game_state)

    # when this card is moved from one location to another
    def on_move(self, game_state: "GameState") -> None:
        if TriggerType.ON_MOVE in self.effects:
            self.effects[TriggerType.ON_MOVE].execute(game_state)

    # when this card is activated (if it can be activated)
    def on_activate(self, game_state: "GameState") -> None:
        if TriggerType.ON_ACTIVATE in self.effects:
            self.effects[TriggerType.ON_ACTIVATE].execute(game_state)

    def __repr__(self) -> str:
        return f"Card({self.name!r}, {self.type})"