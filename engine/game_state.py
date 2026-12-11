from __future__ import annotations

from typing import Sequence, TypeVar

from engine.choices import (
    ChoiceCancelled,
    ChoiceContext,
    ChoiceError,
    Chooser,
    FirstChoice,
)
from engine.constants import CONDITION
from engine.player import Player
from engine.turn_state import TurnState

T = TypeVar("T")


class GameState:
    """The whole game: every seat, whose turn it is, and the turn stage.

    Drives the turn state machine via ``advance_turn_stage``. Player indices are
    0-based here; the UI snapshot adds 1 when it presents them.

    Decisions (which card to play, where to move) go through ``choose``, which
    delegates to the installed ``Chooser`` -- a human UI now, an AI bot later.
    """

    def __init__(self, players: list[Player], chooser: Chooser | None = None) -> None:
        self.players: list[Player] = list(players)
        self.current_player_index: int = 0
        self.turn_stage: TurnState = TurnState.BEFORE_GAME
        self.turn_num: int = 1
        self.winner: int | None = None
        self.last_event: str = ""
        self.event_log: list[str] = []
        self._resume_stage: TurnState | None = None
        self.chooser: Chooser = chooser or FirstChoice()
        # The player whose card is currently resolving. Differs from the current
        # player for condition cards played on an opponent's turn.
        self.resolving_player: Player | None = None
        # The player who makes the choices for the resolving card. Usually the
        # same as resolving_player, but differs for fate (the fater decides).
        self.deciding_player: Player | None = None
        # The card currently resolving, so effects can reference "this card".
        self.resolving_card: object | None = None
        # The location the resolving card was at (e.g. a defeated hero's location).
        self.resolving_location: object | None = None

    # ===== Setup =====
    def setup(self, starting_power: int = 0) -> None:
        """Shuffle decks and deal opening hands for every player.

        The first player starts with ``starting_power``; every later player gets
        one extra Power to offset going later in the turn order.
        """
        for index, player in enumerate(self.players):
            player.setup(starting_power + (1 if index > 0 else 0))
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
            # Actions are once-per-turn; clear last turn's usage.
            player = self.get_current_player()
            player.has_moved = False
            player.condition_played = False
            # Age every card in hand so the AI can prefer discarding stale cards.
            for card in player.hand:
                card.turns_in_hand += 1
            for location in player.board.locations:
                for action in location.top_actions + location.bottom_actions:
                    action.reset()
            # Start-of-turn abilities (e.g. Sheriff of Nottingham) fire here.
            from engine.effects.common import fire_start_of_turn
            fire_start_of_turn(player, self)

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
        """Set and return the winning player's index, or None if nobody has won.

        Only the current player is checked: a villain wins at the start of their
        own turn, so an opponent cannot win during someone else's turn.
        """
        index = self.current_player_index
        player = self.players[index]
        if player.villain.win_condition(self, player):
            self.winner = index
            self.log(f"{player.username} ({player.villain.name}) wins!")
            return index
        return None

    # ===== Choices =====
    def set_chooser(self, chooser: Chooser) -> None:
        """Install the default decision-maker (human UI or AI bot)."""
        self.chooser = chooser

    def set_controller(self, player: Player, controller: Chooser) -> None:
        """Give one player their own decision-maker (e.g. an AI opponent)."""
        player.controller = controller

    def _chooser_for(self, player: Player | None) -> Chooser:
        """The chooser that decides for ``player`` (their controller, else default)."""
        if player is not None and getattr(player, "controller", None) is not None:
            return player.controller
        return self.chooser

    def _decider(self) -> Player | None:
        """The player who makes the current choice (deciding_player, else resolving)."""
        return self.deciding_player or self.resolving_player

    def choose(self, prompt: str, options: Sequence[T],
               disabled: Sequence[T] = (),
               context: ChoiceContext | None = None) -> T:
        """Ask the deciding player's chooser to pick one of ``options``.

        Effects call this instead of deciding themselves. ``disabled`` options
        are shown to the player but cannot be picked. Raises if there is nothing
        to choose from.
        """
        if not options:
            raise ChoiceError(f"No options for {prompt!r}")
        chooser = self._chooser_for(self._decider())
        if context is None:
            return chooser.choose(prompt, options, disabled)
        return chooser.choose(prompt, options, disabled, context=context)

    def choose_many(self, prompt: str, options: Sequence[T],
                    min_count: int = 0, max_count: int | None = None,
                    context: ChoiceContext | None = None) -> list[T]:
        """Ask the deciding player's chooser to pick a subset of ``options``."""
        if len(options) < min_count:
            raise ChoiceError(f"Not enough options for {prompt!r}")
        chooser = self._chooser_for(self._decider())
        if context is None:
            return chooser.choose_many(prompt, options, min_count, max_count)
        return chooser.choose_many(
            prompt, options, min_count, max_count, context=context)

    def confirm(
        self, prompt: str, context: ChoiceContext | None = None
    ) -> bool:
        """Ask a yes/no question (for optional effects)."""
        return bool(self.choose(prompt, [True, False], context=context))

    def notify(self, message: str) -> None:
        """Log a message and show it to the deciding player (a popup in the UI)."""
        self.log(message)
        chooser = self._chooser_for(self._decider())
        notify = getattr(chooser, "notify", None)
        if notify is not None:
            notify(message)

    # ===== Conditions =====
    def playable_conditions(self, player: Player) -> list:
        """Condition cards in ``player``'s hand that may be played right now.

        Conditions are reactions played on an opponent's turn, so they are only
        offered while it is NOT ``player``'s turn. Any number may be played in
        the same window (each card is played once).
        """
        if player is self.get_current_player():
            return []
        return [card for card in player.hand
                if getattr(card, "type", "") == CONDITION
                and card.is_playable(self, player)]

    def offer_conditions(self, at_end: bool = False) -> str | None:
        """Let opponents play condition cards (they react on someone else's turn).

        Each non-active player is asked (via their own chooser) whether to play a
        condition, and is re-asked until they decline or have nothing playable,
        so multiple conditions can be played in the same window.
        ``playable_conditions`` re-checks the trigger, so an invalid condition is
        not offered. Returns a status message if a condition was played, else None.
        """
        from engine.effects import common as effects

        current = self.get_current_player()
        when = "end of the turn" if at_end else "now"
        status = None
        for player in self.players:
            if player is current:
                continue
            while True:
                options = self.playable_conditions(player)
                if not options:
                    break
                chooser = self._chooser_for(player)
                try:
                    choice = chooser.choose(
                        f"{player.username}: play a condition ({when})?",
                        options + [None],
                    )
                except ChoiceCancelled:
                    break
                if choice is None:
                    break
                try:
                    effects.play_card(card=choice, player=player).execute(self)
                    self.log(f"{player.username} played {choice.name}.")
                    status = f"{player.username} played {choice.name}."
                except Exception as exc:  # keep the game alive on a bad play
                    status = f"Error: {exc}"
                    break
                if choice in player.hand:
                    # The card was not consumed; stop to avoid an infinite loop.
                    break
        return status

    # ===== Event log =====
    def log(self, message: str) -> None:
        self.last_event = message
        self.event_log.append(message)

    def __repr__(self) -> str:
        return (f"GameState(players={len(self.players)}, "
                f"turn={self.turn_num}, stage={self.turn_stage.name})")