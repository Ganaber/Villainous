from __future__ import annotations

from typing import TYPE_CHECKING

from engine.choices import ChoiceCancelled
from engine.effects.effect import Effect

if TYPE_CHECKING:
    from engine.game_state import GameState


class Action:
    """Something a player can do at a location: a label plus one Effect.

    ``intent`` is the machine-readable kind (MOVE, PLAY_CARD, FATE...) that the
    UI uses to decide how to present the action. ``amount`` carries an optional
    numeric value for actions such as gaining Power.
    """

    def __init__(self, name: str, effect: Effect, intent: str = "",
                 amount: int | None = None) -> None:
        self.name: str = name
        self.effect: Effect = effect
        self.intent: str = intent
        self.amount: int | None = amount
        self.used_this_turn: bool = False

    def do_action(self, game_state: "GameState") -> bool:
        """Run the action. Returns False if the player cancelled it.

        A cancelled action is NOT marked used, so it stays available this turn.
        """
        try:
            self.effect.execute(game_state)
        except ChoiceCancelled:
            return False
        self.used_this_turn = True
        return True

    def reset(self) -> None:
        """Clear the once-per-turn flag (called at the start of a turn)."""
        self.used_this_turn = False

    def __repr__(self) -> str:
        return f"Action({self.name!r}, intent={self.intent!r})"