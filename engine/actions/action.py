from __future__ import annotations

from typing import TYPE_CHECKING

from engine.effects.effect import Effect

if TYPE_CHECKING:
    from engine.game_state import GameState


class Action:
    """Something a player can do at a location: a label plus one Effect.

    ``intent`` is the machine-readable kind (MOVE, PLAY_CARD, FATE...) that the
    UI uses to decide how to present the action.
    """

    def __init__(self, name: str, effect: Effect, intent: str = "") -> None:
        self.name: str = name
        self.effect: Effect = effect
        self.intent: str = intent

    def do_action(self, game_state: "GameState") -> None:
        self.effect.execute(game_state)

    def __repr__(self) -> str:
        return f"Action({self.name!r}, intent={self.intent!r})"