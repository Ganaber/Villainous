from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, TypeAlias

if TYPE_CHECKING:
    from engine.game_state import GameState


EffectFunction: TypeAlias = Callable[["GameState"], None]
# An effect holds one function, another Effect, or a nested list of either.
EffectPart: TypeAlias = "Effect | EffectFunction | list[EffectPart]"


class Effect:
    """A named change to the game state, applied in order.

    ``function`` may be a callable, another ``Effect``, or a (nested) list of
    those. One trigger can therefore do several things, e.g. a card's ON_MOVE
    might gain power and then give the player a card.
    """

    def __init__(self, name: str, function: EffectPart, description: str = "") -> None:
        # Tolerate the older positional order Effect(name, description, function).
        if isinstance(function, str) and not isinstance(description, str):
            function, description = description, function
        self.name: str = name
        self.function: EffectPart = function
        self.description: str = description or name

    def execute(self, game_state: GameState) -> None:
        self._run(self.function, game_state, set())

    def _run(self, part: EffectPart, game_state: GameState, seen: set[int]) -> None:
        if isinstance(part, (Effect, list)):
            if id(part) in seen:
                raise ValueError(f"Effect {self.name!r} contains itself")
            seen.add(id(part))

        if isinstance(part, Effect):
            part._run(part.function, game_state, seen)
        elif isinstance(part, list):
            for item in part:
                self._run(item, game_state, seen)
        else:
            part(game_state)

    @classmethod
    def sequence(cls, name: str, *parts: EffectPart, description: str = "") -> "Effect":
        """Combine several effects/functions into one effect that runs in order."""
        return cls(name=name, function=list(parts), description=description)

    def __repr__(self) -> str:
        return f"Effect({self.name!r})"