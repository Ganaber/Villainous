"""AI base class.

An AI is a Chooser (it answers the engine's choices) plus a turn driver (it
decides the current player's move and actions). Subclass and override the
``decide_*`` hooks (and the Chooser methods) to change behaviour; the defaults
make random legal moves.

    from engine.ai.registry import make_ai
    player.controller = make_ai("random_action")
"""
from __future__ import annotations

import random
from typing import Sequence

from engine.choices import ChoiceContext, ChoiceError
from engine.turn_state import TurnState


class AI:
    """Base AI: random choices and a random legal turn.

    Override ``decide_move`` / ``decide_actions`` (and the Chooser methods) to
    build a different AI. ``take_turn`` drives the whole turn.
    """

    name: str = "AI"

    def __init__(self, seed: int | None = None) -> None:
        self._random = random.Random(seed)

    # ---- Chooser protocol
    def choose(self, prompt: str, options: Sequence, disabled: Sequence = (),
               context: ChoiceContext | None = None):
        available = [option for option in options if option not in disabled]
        if not available:
            raise ChoiceError(f"No options for {prompt!r}")
        return self._random.choice(available)

    def choose_many(self, prompt: str, options: Sequence,
                    min_count: int = 0, max_count: int | None = None,
                    context: ChoiceContext | None = None) -> list:
        options = list(options)
        if len(options) < min_count:
            raise ChoiceError(f"Not enough options for {prompt!r}")
        if min_count == 0:
            # 25% chance per option (e.g. discard each card in hand).
            return [option for option in options if self._random.random() < 0.25]
        cap = len(options) if max_count is None else min(max_count, len(options))
        count = self._random.randint(min_count, cap)
        return self._random.sample(options, count)

    def confirm(self, prompt: str) -> bool:
        return self._random.random() < 0.5

    def notify(self, message: str) -> None:
        pass

    # ---- Turn driver
    def take_turn(self, game_state) -> None:
        """Play the current player's whole turn (move, actions, end)."""
        if game_state.is_over():
            return
        previous = game_state.chooser
        game_state.chooser = self
        try:
            if game_state.turn_stage is not TurnState.ACTIONS:
                self._advance_to(game_state, TurnState.MOVING)
                self.decide_move(game_state)
                self._advance_to(game_state, TurnState.ACTIONS)
            self.decide_actions(game_state)
        finally:
            # Restore the default chooser before ending the turn, so the next
            # player's start-of-turn abilities (e.g. the Sheriff) and any
            # opponent conditions are decided by their own chooser, not this AI.
            game_state.chooser = previous
        game_state.offer_conditions(at_end=True)
        self._end_turn(game_state)
        game_state.offer_conditions()

    def _advance_to(self, game_state, stage: TurnState) -> None:
        while game_state.turn_stage is not stage and not game_state.is_over():
            game_state.advance_turn_stage()

    def _end_turn(self, game_state) -> None:
        while (game_state.turn_stage is not TurnState.START_OF_TURN
               and not game_state.is_over()):
            game_state.advance_turn_stage()

    # ---- Decision hooks (override these)
    def decide_move(self, game_state) -> None:
        """Move to a random location other than the current one."""
        player = game_state.get_current_player()
        options = [i for i in range(len(player.board)) if i != player.mover_location]
        if options:
            player.move_mover(self._random.choice(options))

    def decide_actions(self, game_state) -> None:
        """Attempt every available action at the current location, once each."""
        player = game_state.get_current_player()
        location = player.current_location()
        if location is None:
            return
        done: set[int] = set()
        while not game_state.is_over():
            available = [a for a in location.available_actions()
                         if not a.used_this_turn and id(a) not in done]
            if not available:
                break
            action = available[0]
            done.add(id(action))
            try:
                action.do_action(game_state)
            except Exception:
                pass

    def __repr__(self) -> str:
        return f"{type(self).__name__}()"
