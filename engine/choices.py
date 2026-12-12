"""Choice layer.

Some actions need a decision: which card to play, where to move, which hero to
vanquish. Effects never decide themselves -- they ask the GameState, which
delegates to a Chooser. A human UI supplies one; an AI bot will supply another.
Keeping the decision behind this interface means the engine never knows who is
deciding.

To add an AI, implement ``Chooser`` and assign it with
``GameState.set_chooser(...)``.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Protocol, Sequence, TypeVar, runtime_checkable

T = TypeVar("T")

if TYPE_CHECKING:
    from engine.cards.card import Card
    from engine.player import Player


class ChoicePurpose(Enum):
    """Semantic reason for a choice, for context-aware AI controllers."""

    PLAY_CARD = "play_card"
    DISCARD_CARDS = "discard_cards"
    FATE_CARD = "fate_card"
    FATE_PLAYER = "fate_player"
    VANQUISH_HERO = "vanquish_hero"
    VANQUISH_ALLIES = "vanquish_allies"
    MOVE_CARD = "move_card"
    MOVE_ALLY_IF_NEEDED = "move_ally_if_needed"
    PLAY_HERO_LOCATION = "play_hero_location"
    PLAY_ALLY_LOCATION = "play_ally_location"
    ATTACH_CARD_HOST = "attach_card_host"
    STOLEN_POWER_HERO = "stolen_power_hero"
    STOLEN_POWER_AMOUNT = "stolen_power_amount"
    REMOVE_REMOVABLE_ITEM = "remove_removable_item"
    MOVE_CARD_DESTINATION = "move_card_destination"


@dataclass(frozen=True)
class ChoiceContext:
    """Optional details that help an AI evaluate the choice."""

    purpose: ChoicePurpose
    player: Player | None = None
    target_player: Player | None = None
    card: Card | None = None
    required_strength: int | None = None
    game_state: "GameState | None" = None


class ChoiceError(Exception):
    """Raised when a choice cannot be made (no options, or no chooser set)."""


class ChoiceCancelled(ChoiceError):
    """Raised when the player cancels a choice (e.g. presses Escape).

    Effects that have not yet changed the game state can let this propagate so
    the action stays available for the rest of the turn.
    """


@runtime_checkable
class Chooser(Protocol):
    """Answers choices. Implement this for a human UI or an AI bot."""

    def choose(self, prompt: str, options: Sequence[T],
               disabled: Sequence[T] = (),
               context: ChoiceContext | None = None) -> T:
        """Return one of ``options``. ``disabled`` options are shown but not pickable."""
        ...

    def choose_many(self, prompt: str, options: Sequence[T],
                    min_count: int = 0, max_count: int | None = None,
                    context: ChoiceContext | None = None) -> list[T]:
        """Return a subset of ``options`` (for vanquish, discard, etc.)."""
        ...

    def notify(self, message: str) -> None:
        """Show a message to the player. No decision is needed."""
        ...


class FirstChoice:
    """Deterministic: always takes the first option(s). Good for tests and replays."""

    def choose(self, prompt: str, options: Sequence[T],
               disabled: Sequence[T] = (),
               context: ChoiceContext | None = None) -> T:
        available = [option for option in options if option not in disabled]
        if not available:
            raise ChoiceError(f"No options for {prompt!r}")
        return available[0]

    def notify(self, message: str) -> None:
        pass

    def choose_many(self, prompt: str, options: Sequence[T],
                    min_count: int = 0, max_count: int | None = None,
                    context: ChoiceContext | None = None) -> list[T]:
        if len(options) < min_count:
            raise ChoiceError(f"Not enough options for {prompt!r}")
        limit = len(options) if max_count is None else max_count
        return list(options[:limit])


class RandomChoice:
    """Picks at random. A placeholder bot until the real AI exists."""

    def __init__(self, seed: int | None = None) -> None:
        self._random = random.Random(seed)

    def choose(self, prompt: str, options: Sequence[T],
               disabled: Sequence[T] = (),
               context: ChoiceContext | None = None) -> T:
        available = [option for option in options if option not in disabled]
        if not available:
            raise ChoiceError(f"No options for {prompt!r}")
        return self._random.choice(available)

    def choose_many(self, prompt: str, options: Sequence[T],
                    min_count: int = 0, max_count: int | None = None,
                    context: ChoiceContext | None = None) -> list[T]:
        if len(options) < min_count:
            raise ChoiceError(f"Not enough options for {prompt!r}")
        limit = len(options) if max_count is None else min(max_count, len(options))
        count = self._random.randint(min_count, limit)
        return self._random.sample(list(options), count)

    def notify(self, message: str) -> None:
        pass


class ScriptedChoice:
    """Returns pre-set answers in order. For tests and replays."""

    def __init__(self, answers: list) -> None:
        self._answers = list(answers)

    def choose(self, prompt: str, options: Sequence[T],
               disabled: Sequence[T] = (),
               context: ChoiceContext | None = None) -> T:
        if not self._answers:
            raise ChoiceError(f"Ran out of scripted answers for {prompt!r}")
        answer = self._answers.pop(0)
        if answer not in options or answer in disabled:
            raise ChoiceError(f"Scripted answer {answer!r} is not valid for {prompt!r}")
        return answer

    def choose_many(self, prompt: str, options: Sequence[T],
                    min_count: int = 0, max_count: int | None = None,
                    context: ChoiceContext | None = None) -> list[T]:
        if not self._answers:
            raise ChoiceError(f"Ran out of scripted answers for {prompt!r}")
        answer = self._answers.pop(0)
        chosen = list(answer)
        if any(item not in options for item in chosen):
            raise ChoiceError(f"Scripted answer {answer!r} is not valid for {prompt!r}")
        return chosen

    def notify(self, message: str) -> None:
        pass
