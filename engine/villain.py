from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

from engine.villain_extras import VillainExtras

if TYPE_CHECKING:
    from engine.board import Board
    from engine.deck import Deck
    from engine.game_state import GameState
    from engine.player import Player


class Villain(ABC):
    """A playable villain: its name, its extras, and how it builds its realm.

    Subclasses supply their own decks and board, and decide their win condition.
    """

    def __init__(self, name: str, extras: dict[VillainExtras, Any] | None = None) -> None:
        self.name: str = name
        self.extras: dict[VillainExtras, Any] = dict(extras or {})

    @abstractmethod
    def win_condition(self, game_state: "GameState", player: "Player") -> bool:
        """True when ``player`` (who plays this villain) has won.

        The player is passed in so two copies of the same villain can be in one
        game and each is checked independently.
        """

    @abstractmethod
    def get_villain_deck(self) -> "Deck":
        """The villain's own deck."""

    @abstractmethod
    def get_fate_deck(self) -> "Deck":
        """The fate deck used against this villain."""

    @abstractmethod
    def get_board(self) -> "Board":
        """This villain's realm board."""

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.name!r})"
