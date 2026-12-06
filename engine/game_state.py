from __future__ import annotations

from engine.player import Player
from engine.turn_state import TurnState


class GameState:
    """The whole game: every seat, whose turn it is, and the turn stage.

    Drives the turn state machine via ``advance_turn_stage``. Player indices are
    0-based here; the UI snapshot adds 1 when it presents them.
    """

    def __init__(self, players: list[Player]) -> None:
        self.players: list[Player] = list(players)
        self.current_player_index: int = 0
        self.turn_stage: TurnState = TurnState.BEFORE_GAME
        self.turn_num: int = 1
        self.winner: int | None = None
        self.last_event: str = ""
        self.event_log: list[str] = []
        self._resume_stage: TurnState | None = None

    # ===== Setup =====
    def setup(self, starting_power: int = 0) -> None:
        """Shuffle decks and deal opening hands for every player."""
        for player in self.players:
            player.setup(starting_power)
        self.current_player_index = 0
        self.turn_num = 1
        self.winner = None
        self.turn_stage = TurnState.BEFORE_GAME
        self.log(f"{self.get_current_player().username} begins the game.")

    # ===== Lookups =====
    def get_current_player(self) -> Player:
        return self.players[self.current_player_index]

    def get_player_by_index(self, index: int) -> Player:
        return self.players[index]

    def get_player_by_villain(self, villain_name: str) -> Player | None:
        for player in self.players:
            if player.villain.name == villain_name:
                return player
        return None

    def get_player_by_username(self, username: str) -> Player | None:
        for player in self.players:
            if player.username == username:
                return player
        return None

    def number_of_players(self) -> int:
        return len(self.players)

    def is_over(self) -> bool:
        return self.winner is not None

    # ===== Turn flow =====
    def next_turn(self) -> None:
        self.current_player_index = (self.current_player_index + 1) % len(self.players)

    def advance_turn_stage(self) -> TurnState:
        """Move to the next stage of the turn and run that stage's entry effect.

        END_OF_TURN wraps to the next player's START_OF_TURN. Interrupts must be
        cleared with ``resume`` first.
        """
        if self.is_over():
            return self.turn_stage
        if self.turn_stage.is_interrupt:
            raise RuntimeError("Turn is paused; call resume() before advancing")

        if self.turn_stage is TurnState.END_OF_TURN:
            self.next_turn()
            self.turn_num += 1
            self.turn_stage = TurnState.START_OF_TURN
        else:
            following = self.turn_stage.next_stage()
            if following is None:
                raise RuntimeError(f"No stage follows {self.turn_stage.name}")
            self.turn_stage = following

        self._on_enter_stage()
        return self.turn_stage

    def _on_enter_stage(self) -> None:
        if self.turn_stage is TurnState.DRAWING_CARDS:
            self.get_current_player().refill_hand()
        elif self.turn_stage is TurnState.START_OF_TURN:
            self.check_winner()

    # ===== Interrupts =====
    def pause(self, stage: TurnState = TurnState.PAUSED) -> None:
        """Freeze the turn (e.g. while another player resolves a condition)."""
        if self.turn_stage.is_interrupt:
            return
        self._resume_stage = self.turn_stage
        self.turn_stage = stage

    def resume(self) -> None:
        """Return to the stage that was active when the turn was paused."""
        if self._resume_stage is None:
            raise RuntimeError("Turn is not paused")
        self.turn_stage = self._resume_stage
        self._resume_stage = None

    # ===== Winning =====
    def check_winner(self) -> int | None:
        """Set and return the winning player's index, or None if nobody has won."""
        for index, player in enumerate(self.players):
            if player.villain.win_condition(self):
                self.winner = index
                self.log(f"{player.username} ({player.villain.name}) wins!")
                return index
        return None

    # ===== Event log =====
    def log(self, message: str) -> None:
        self.last_event = message
        self.event_log.append(message)

    def __repr__(self) -> str:
        return (f"GameState(players={len(self.players)}, "
                f"turn={self.turn_num}, stage={self.turn_stage.name})")