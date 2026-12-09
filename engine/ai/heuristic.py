"""A score-guided AI skeleton for building game-specific heuristics."""
from __future__ import annotations

from typing import TYPE_CHECKING, TypeVar

from engine.actions.action import Action
from engine.ai.base import AI

if TYPE_CHECKING:
    from engine.game_state import GameState

T = TypeVar("T")


class HeuristicAI(AI):
    """Choose moves and actions by score; override scoring hooks to add strategy.

    The default scores are neutral, so ties are broken randomly until
    game-specific heuristics are implemented. Other choices (such as cards
    selected by an effect) use the base AI's chooser behavior for now.
    """

    name = "Heuristic AI"

    def decide_move(self, game_state: GameState) -> None:
        player = game_state.get_current_player()

        # where can the player move?
        options = [ index for index in range(len(player.board)) if index != player.mover_location]

        # seeing which location is the best
        scored_locations = [ (self.score_location(game_state, index), index) for index in options]
        
        # move to best location
        destination = self._choose_best(scored_locations) 
        if destination is not None:
            player.move_mover(destination)



    def decide_actions(self, game_state: GameState) -> None:
        player = game_state.get_current_player()
        location = player.current_location()
        if location is None:
            return

        attempted: set[int] = set()
        while not game_state.is_over():

            # what actions are available? (this will update if actions become available later in the turn)
            available = [ action for action in location.available_actions() if not action.used_this_turn and id(action) not in attempted]
            
            # seeing best action order (accounting for Sir Hiss)
            scored_actions = [ (self.score_action(game_state, action), action) for action in available]

            # best action
            action = self._choose_best(scored_actions)
            if action is None:
                break
            attempted.add(id(action))
            action.do_action(game_state)

    def score_location(self, game_state: GameState, location_index: int) -> float:
        """Return the desirability of moving to a location."""
        return 0.0

    def score_action(self, game_state: GameState, action: Action) -> float:
        """Return the desirability of attempting an available action."""
        return 0.0


    
    def _choose_best(self, scored_options: list[tuple[float, T]]) -> T | None:
        if not scored_options:
            return None

        # max in list
        best_score = max(score for score, _ in scored_options)
        # list of tied best options
        best_options = [ option for score, option in scored_options if score == best_score]
        return self._random.choice(best_options) # random hopefully isn't needed
