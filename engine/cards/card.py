from __future__ import annotations

from typing import TYPE_CHECKING, Callable

from engine.effects.effect import Effect
from engine.cards.trigger_type import TriggerType
from engine.game_object import GameObject

if TYPE_CHECKING:
    from engine.game_state import GameState
    from engine.player import Player

# A card is data plus triggers: its behaviour comes from the effects it is given,
# so the same class covers every villain. Subclasses add fields (strength, etc).
class Card(GameObject):

    def __init__(self, name: str, cost: int,
                 front_image_path: str,
                 back_image_path: str,
                 type: str, deck_type: str,
                 effects: dict[TriggerType, Effect] | None = None,
                 can_play: Callable[["GameState", "Player"], bool] | None = None,
                 strength: int | None = None,
                 vanquish_range: int = 0,
                 attaches_to: str | None = None,
                 protects_ally: bool = False,
                 prevents_vanquish: bool = False,
                 cost_reduction: int = 0,
                 cost_increase: int = 0,
                 aura_strength: int = 0,
                 aura_target: str | None = None,
                 unlock_actions: bool = False,
                 cannot_enter: list[str] | None = None,
                 immune_to: list[str] | None = None,
                 removable_cost: int | None = None,
                 power_gain_reduction: int = 0) -> None:
        super().__init__(front_image_path, back_image_path)
        self.name: str = name
        self.cost: int = cost
        self.type: str = type            # ALLY, ITEM, EFFECT, CONDITION, HERO...
        self.deck_type: str = deck_type  # VILLAIN or FATE
        self.effects: dict[TriggerType, Effect] = dict(effects or {})
        self.can_play: Callable[["GameState", "Player"], bool] = can_play or (lambda game_state, owner: True)
        self.strength: int | None = strength
        self.vanquish_range: int = vanquish_range  # 0 = same location, 1 = adjacent too
        self.attaches_to: str | None = attaches_to    # ALLY or HERO: played onto that card
        self.protects_ally: bool = protects_ally        # discarded instead of its ally in a vanquish
        self.prevents_vanquish: bool = prevents_vanquish  # its host hero cannot be vanquished
        self.cost_reduction: int = cost_reduction       # reduces card costs while the mover is here
        self.cost_increase: int = cost_increase         # raises card costs while on the board (Robin Hood)
        self.aura_strength: int = aura_strength         # strength granted to other cards here (Nutsy/Trigger)
        self.aura_target: str | None = aura_target      # which type the aura affects (ALLY or HERO)
        self.unlock_actions: bool = unlock_actions      # reopens covered actions here (Sir Hiss)
        self.cannot_enter: list[str] = list(cannot_enter or [])  # locations this card may never enter
        self.immune_to: list[str] = list(immune_to or [])        # card names that cannot defeat this card
        self.stored_power: int = 0                      # power attached to a hero (Steal from the Rich)
        self.attached_items: list[Card] = []
        self.moved_this_turn: bool = False              # a card may move itself once per turn
        # Power the owner may pay to remove this card from its host (Clever Disguise).
        self.removable_cost: int | None = removable_cost
        # Reduces every Power gain by this much while on the board (Robin Hood).
        self.power_gain_reduction: int = power_gain_reduction

    # Whether this card may be played right now by ``owner``. Defaults to always playable.
    def is_playable(self, game_state: "GameState", owner: "Player") -> bool:
        return bool(self.can_play(game_state, owner))

    # Run one trigger's effect with this card set as the resolving card, so
    # effects can reference "this card" (move_self, remove_attached_item, ...).
    def _fire(self, trigger: TriggerType, game_state: "GameState") -> None:
        if trigger not in self.effects:
            return
        previous_card = game_state.resolving_card
        previous_location = game_state.resolving_location
        game_state.resolving_card = self
        try:
            self.effects[trigger].execute(game_state)
        finally:
            game_state.resolving_card = previous_card
            game_state.resolving_location = previous_location

    # when this card is played to the board
    def on_play(self, game_state: "GameState") -> None:
        self._fire(TriggerType.ON_PLAY, game_state)

    # when this card is discarded from the board, not from the hand
    def on_discard(self, game_state: "GameState") -> None:
        self._fire(TriggerType.ON_DISCARD, game_state)

    # while this card is on the board
    def on_board(self, game_state: "GameState") -> None:
        self._fire(TriggerType.ON_BOARD, game_state)

    # when this card is moved from one location to another
    def on_move(self, game_state: "GameState") -> None:
        self._fire(TriggerType.ON_MOVE, game_state)

    # when this card is activated (if it can be activated)
    def on_activate(self, game_state: "GameState") -> None:
        self._fire(TriggerType.ON_ACTIVATE, game_state)

    # when a hero is played to this card's location (e.g. Warrant)
    def on_hero_played(self, game_state: "GameState") -> None:
        self._fire(TriggerType.ON_HERO_PLAYED, game_state)

    # when this card (or the ally it is attached to) is used in a vanquish
    def on_vanquish(self, game_state: "GameState") -> None:
        self._fire(TriggerType.ON_VANQUISH, game_state)

    # at the start of its owner's turn (e.g. Sheriff of Nottingham)
    def on_start_of_turn(self, game_state: "GameState") -> None:
        self._fire(TriggerType.START_OF_TURN, game_state)

    def __repr__(self) -> str:
        return f"Card({self.name!r}, {self.type})"