"""Information Set Monte Carlo Tree Search AI for Prince John.

Design (matches how the Villainous bot is expected to think):

- The engine hides hands and both draw piles. Each search iteration first
  *determinizes* a copy of the game: the opponent's hand and all draw-pile
  orders are resampled within the cards the viewer cannot see. The viewer sees
  only its own hand, all discard piles, and every board.
- One search decides a single raw action choice (a move destination, or one
  board action, or "stop"). The root is a multi-armed bandit over those choices
  selected with UCB1.
- A rollout plays ``rollout_turns`` whole player-turns forward using a stochastic
  reweighting of the tuned heuristic (softmax over the heuristic's own action and
  card scores). This is the "branch on the normalized heuristic scores" step.
- The leaf is scored by ``_position_value``: Power progress toward the win
  threshold plus a small heuristic-valued board term. Win/lose terminals score
  +/-1.

Sub-choices the engine asks mid-effect (which card, which host, which location)
are answered by the tuned heuristic directly: the rollout already modelled them,
and re-searching inside an effect closure is not safe.
"""
from __future__ import annotations

import math
import random
import time
from copy import deepcopy
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

from engine import constants as g_const
from engine.ai.base import AI
from engine.ai.heuristic import (
    DEFAULT_WEIGHTS_PATH,
    HeuristicAI,
    _read_weights,
    _validate_weights,
    )
from engine.cards.card import Card
from engine.choices import (
    ChoiceCancelled,
    ChoiceContext,
    ChoicePurpose,
    FirstChoice,
    )
from engine.turn_state import TurnState
from engine.villains.prince_john import const as prince_john

if TYPE_CHECKING:
    from engine.game_state import GameState
    from engine.location import Location
    from engine.player import Player

T = object  # documentation only

# Idling is almost never right: moving somewhere should lead to an action.
# Must stay well below the value of the smallest real gain (1 Power = 1/20 = 0.05),
# otherwise "do nothing" ties with "gain 1 Power" and the search picks arbitrarily.
STOP_PENALTY = 0.01
# An action that cannot run (e.g. "Play a Card" with no playable cards) is not a
# lost game. A mild penalty keeps it in contention instead of abandoning it.
ILLEGAL_ACTION_PENALTY = 0.15


# ===== Determinization =====
def _all_cards_of(player: "Player") -> list[Card]:
    """Every card currently belonging to a player, in any zone."""
    cards: list[Card] = list(player.hand)
    for deck in (player.villain_deck, player.fate_deck):
        cards.extend(deck.draw_pile)
        cards.extend(deck.discard_pile)
    for location in player.board.locations:
        for card in location.get_cards():
            if isinstance(card, Card):
                cards.append(card)
                cards.extend(  # attached items live on their host
                    item for item in getattr(card, "attached_items", [])
                    if isinstance(item, Card)
                )
    return cards


# the cards the viewer knows exactly where they are located (on board, discard piles, your hand)
def _fixed_cards(player: "Player", viewer: bool) -> list[Card]:
    """Cards whose identity and position the viewer knows for certain."""
    fixed: list[Card] = []
    for location in player.board.locations:  # board is always visible
        for card in location.get_cards():
            if isinstance(card, Card):
                fixed.append(card)
                fixed.extend(
                    item for item in getattr(card, "attached_items", [])
                    if isinstance(item, Card)
                )
    fixed.extend(player.villain_deck.discard_pile)
    fixed.extend(player.fate_deck.discard_pile)
    if viewer:
        fixed.extend(player.hand)  # own hand known only to its owner
    return fixed


# randomize unknown card locations
def _determinize_player(player: "Player", viewer: bool, rng: random.Random) -> None:
    universe = _all_cards_of(player) # all cards that exist somewhere
    fixed_ids = {id(card) for card in _fixed_cards(player, viewer)}  # identity, not name

    # given deck type, return the cards in the deck (unknown order/shuffled)
    def hidden_pool(deck_type: str, exclude: frozenset = frozenset()) -> list[Card]:
        # Cards of one deck the viewer cannot place (and not reserved elsewhere).
        return [
            card for card in universe
            if card.deck_type == deck_type
            and id(card) not in fixed_ids
            and id(card) not in exclude
        ]

    if viewer:
        # Own draw piles: identity kept, order shuffled. Hand is already fixed.
        for deck_type, deck in (
            (g_const.VILLAIN, player.villain_deck),
            (g_const.FATE, player.fate_deck),
        ):
            draw = hidden_pool(deck_type)
            rng.shuffle(draw)  # only the order is unknown
            deck.draw_pile = draw
        return

    # Opponent: hand = known non-villain cards + a fresh deal of villain cards.
    kept = [card for card in player.hand if card.deck_type != g_const.VILLAIN]
    kept_ids = frozenset(id(card) for card in kept)

    villain_pool = hidden_pool(g_const.VILLAIN) # opponents hidden villain cards (deck and hand)
    # Exclude kept hand cards so they are not also written into a draw pile.
    fate_pool = hidden_pool(g_const.FATE, kept_ids) # opponents fate deck cards
    rng.shuffle(villain_pool)  # sample which cards are in hand
    rng.shuffle(fate_pool)

    # Re-deal exactly as many villain cards as were in hand. The pool always
    # contains them (hand is hidden, so its cards are in the universe), so the
    # hand size can never shrink.
    hand_target = sum(1 for card in player.hand if card.deck_type == g_const.VILLAIN)
    sampled = villain_pool[:hand_target]  # random hand of the right size

    player.villain_deck.draw_pile = villain_pool[hand_target:]  # the rest
    player.fate_deck.draw_pile = fate_pool
    player.hand = kept + sampled

# rewrites the player object, changing the location of unkown cards
def determinize(game_state: "GameState", viewer_index: int, rng: random.Random) -> None:
    """Resample hidden information (opponent hands + all draw-pile orders)."""
    viewer = game_state.players[viewer_index]
    for player in game_state.players:
        _determinize_player(player, player is viewer, rng)  # own seat vs opponent


# ===== Stochastic heuristic policy =====
class _SamplingHeuristic(HeuristicAI):
    """The tuned heuristic, but it samples among its top options (softmax).

    This is the rollout policy: it branches on the normalized heuristic scores,
    which gives the search variety without ignoring what the weights learned.
    """

    name = "Sampling Heuristic"

    def __init__(self, seed: int | None = None, weights_override: dict | None = None, temperature: float = 0.6, top_k: int = 3) -> None:
        super().__init__(seed=seed, weights_override=weights_override)
        self._temperature = max(1e-6, float(temperature))  # lower = greedier, higher = more random
        self._top_k = max(1, int(top_k))  # only top k scored options are eligible

    def _choose_best(self, scored_options: list[tuple[float, T]]) -> T | None:
        if not scored_options:
            return None
        # keep only the best scoring options
        ordered = sorted(
            scored_options, key=lambda pair: pair[0], reverse=True
        )[: self._top_k]
        best = ordered[0][0]
        # softmax: best weight is 1, others fade with score gap
        weights = [
            math.exp((score - best) / self._temperature) # e^[(score-best)/temperature]
            for score, _ in ordered
        ]
        total = sum(weights)
        # weighted random pick across the eligible options
        roll = self._random.random() * total
        running = 0.0
        for weight, (_score, option) in zip(weights, ordered):
            running += weight
            if roll <= running:
                return option
        return ordered[-1][1]  # float-rounding fallback


# ===== Leaf evaluation =====
def _board_value(player: "Player", scorer: HeuristicAI) -> float:
    total = 0.0
    context = ChoiceContext(ChoicePurpose.PLAY_CARD, player=player)
    for location in player.board.locations:
        for card in location.get_cards():
            if not isinstance(card, Card):
                continue
            if card.type == g_const.HERO:  # heroes on board are bad
                total -= 1.5 * scorer._generic_card_value(card)
            elif card.type in (g_const.ALLY, g_const.ITEM):
                try:
                    total += scorer.card_value(card, context)  # allies are good. use tuned weights
                except Exception:
                    total += scorer._generic_card_value(card)  # scoring fallback
    return total


def _hand_value(player: "Player", scorer: HeuristicAI) -> float:
    """Rough worth of the cards in hand, so hand churn is not invisible."""
    context = ChoiceContext(ChoicePurpose.PLAY_CARD, player=player)
    total = 0.0
    for card in player.hand:
        try:
            total += scorer.card_value(card, context)
        except Exception:
            total += scorer._generic_card_value(card)
    return total


# this is NOT zero sum
def _position_value(game_state: "GameState", viewer_index: int, scorer: HeuristicAI) -> float:
    if game_state.winner is not None:
        return 1.0 if game_state.winner == viewer_index else -1.0  # win/loss check
    viewer = game_state.players[viewer_index]
    opponent = game_state.players[1 - viewer_index]
    win = prince_john.WIN_POWER or 20
    # Power is the win condition, so it leads. Board development must be worth
    # roughly what it costs: playing a 3-cost ally spends 0.15 of power value, so
    # the board term needs enough weight that the ally is not a net loss.
    progress = (viewer.power.amount - opponent.power.amount) / win  # (-1,1)
    board = _board_value(viewer, scorer) - _board_value(opponent, scorer)
    hand = _hand_value(viewer, scorer) - _hand_value(opponent, scorer)
    return progress + 0.15 * board + 0.002 * hand


# ===== One simulated turn =====
def _run_turn(game_state: "GameState", ai: AI) -> None:
    """Play the current player's turn forward from wherever the stage is."""
    if game_state.is_over():
        return
    previous = game_state.chooser
    game_state.chooser = ai
    try: # play game based on current turn state
        if game_state.turn_stage is TurnState.START_OF_TURN:
            game_state.advance_turn_stage()  # -> MOVING
        if game_state.turn_stage is TurnState.MOVING:
            if not game_state.get_current_player().has_moved:
                ai.decide_move(game_state)
            if game_state.turn_stage is TurnState.MOVING and not game_state.is_over():
                game_state.advance_turn_stage()  # -> ACTIONS
        if game_state.turn_stage is TurnState.ACTIONS and not game_state.is_over():
            ai.decide_actions(game_state)
        game_state.offer_conditions(at_end=True)  # opponents may react
        while (
            game_state.turn_stage is not TurnState.START_OF_TURN
            and not game_state.is_over()
        ):
            game_state.advance_turn_stage()  # draw, end, hand to next player
        game_state.offer_conditions() # do conditions in hand
    finally:
        game_state.chooser = previous  # always restore the caller's chooser

# upper confidence bound.
# Picks which candidate action to simulate next. stats[index] = [visits, total_value].
# UCB1 score = average payoff + exploration bonus for rarely-tried options:
#     score = (value / visits) + c * sqrt(ln(total_visits) / visits)
#   - value / visits  = "exploit": how good this option looked on average
#   - the bonus term  = "explore": big when visits is small, shrinks as it is tried
#   - c (exploration) = how much we favour untried options over known-good ones
def _ucb_select(
    stats: dict[object, list[float]], exploration: float
) -> object:
    """Pick an arm: unseen arms first, then UCB1 over mean payoff. An Arm is a single choice/action"""
    # Phase 1: any option never tried gets tried now (no evidence yet)
    for arm, (visits, _value) in stats.items():
        if visits == 0:
            return arm  # try every option at least once

    # Phase 2: all options have data, so score them with UCB1
    total = sum(visits for visits, _value in stats.values())  # N = all visits
    best_arm = None
    best_score = -math.inf
    for arm, (visits, value) in stats.items():
        mean = value / visits  # exploit: average payoff so far
        # explore: ln(N)/visits is large when visits is small -> bonus for rare options
        score = mean + exploration * math.sqrt(math.log(total) / visits)
        if score > best_score:
            best_score = score
            best_arm = arm
    return best_arm


class ISMCTSAI(AI):
    """Information Set MCTS guided by the tuned heuristic weights."""

    name = "ISMCTS AI"

    def __init__(self, seed: int | None = None, weights_path: str | Path = None, weights_override: dict | None = None, iterations: int = 100, rollout_turns: int = 6, temperature: float = 0.6, top_k: int = 3, exploration: float = 1.2, time_limit: float | None = 30.0,) -> None:
        super().__init__(seed)
        path = Path(weights_path) if weights_path else DEFAULT_WEIGHTS_PATH # json file path
        source = deepcopy(weights_override) if weights_override is not None \
            else _read_weights(path)
        self._weights = _validate_weights(deepcopy(source), path)

        self.iterations = max(1, int(iterations))  # futures looked at per decision, default 80
        self.rollout_turns = max(1, int(rollout_turns))  # player-turns simulated ahead, default 6
        self.exploration = float(exploration)  # UCB1 explore balance (does it try new things, or stick with the 'best')
        self.time_limit = time_limit  # optional per-decision cap

        # Greedy tuned heuristic, used for sub-choices and leaf scoring.
        self._heuristic = HeuristicAI(weights_override=deepcopy(self._weights))
        # Two stochastic policies, one per player
        self._policies = [
            _SamplingHeuristic(
                seed=self._random.getrandbits(32),
                weights_override=deepcopy(self._weights),
                temperature=temperature,
                top_k=top_k,
            )
            for _ in range(2)
        ]

    # ---- Chooser delegation (sub-choices use the tuned heuristic directly)
    def choose(self, prompt, options, disabled=(), context=None):
        return self._heuristic.choose(prompt, options, disabled, context=context) # basic heuristic being used

    def choose_many(self, prompt, options, min_count=0, max_count=None, context=None):
        return self._heuristic.choose_many( # basic heuristic being used
            prompt, options, min_count, max_count, context=context
        )

    # ---- Turn decisions
    def decide_move(self, game_state: "GameState") -> None:
        player = game_state.get_current_player()
        destinations = [  # every location except the current one
            index for index in range(len(player.board.locations))
            if index != player.mover_location
        ]
        if not destinations:
            return

        def apply_move(sim: "GameState", index: int) -> None:
            sim.get_current_player().move_mover(index)  # mutate the copy

        choice = self._search(game_state, destinations, apply_move) # determine the best location to move to (picked by UCB, with iterations and future attempts)
        if choice is not None:
            player.move_mover(choice)  # change the REAL game state here

    def decide_actions(self, game_state: "GameState") -> None:
        player = game_state.get_current_player()
        if player.current_location() is None:
            return

        attempted: set[int] = set()  # ids of actions already tried this turn
        while not game_state.is_over():
            location = player.current_location()
            if location is None:
                break
            # Arms are the Action OBJECTS, not list indices: available_actions()
            # changes shape when a location becomes covered, so indices are not
            # stable identities across search iterations.
            candidates = [
                action for action in location.available_actions()
                if not action.used_this_turn and id(action) not in attempted
            ]
            if not candidates:
                break
            choice = self._choose_action(game_state, candidates)
            if choice is None:
                break
            attempted.add(id(choice))
            try:
                choice.do_action(game_state)
            except ChoiceCancelled:
                continue  # cancelled actions stay available
            except Exception:
                continue  # keep the turn alive on a bad action

    def _choose_action(
        self, game_state: "GameState", candidates: list
    ) -> object:
        """Pick one Action to perform, or None to stop acting."""
        options = list(candidates) + [None]  # None = the "stop" arm

        # Arms are Action objects from the REAL game. deepcopy gives the copy its
        # own Action instances, so identity cannot be used to find them again.
        # Instead remember each arm's slot in its location's action list and
        # resolve that slot on the copy (the list order is stable for a location).
        location = game_state.get_current_player().current_location()
        slots = {}
        if location is not None:
            for slot, action in enumerate(location.available_actions()):
                slots[id(action)] = slot

        def apply_action(sim: "GameState", action) -> None:
            if action is None:
                return  # stopping changes nothing
            slot = slots.get(id(action))
            if slot is None:
                return
            sim_location = sim.get_current_player().current_location()
            if sim_location is None:
                return
            sim_actions = sim_location.available_actions()
            if 0 <= slot < len(sim_actions):
                sim_actions[slot].do_action(sim)

        return self._search(game_state, options, apply_action)

    # ---- Search ---- CORE TREE LOOP ----
    def _search(self, game_state: "GameState", candidates: list, apply) -> object:
        if not candidates:
            return None
        if len(candidates) == 1:
            return candidates[0]  # nothing to decide

        viewer_index = game_state.current_player_index
        # Arms are whatever the caller passes (Action objects, location indices,
        # or None for "stop"); they must be stable identities, not list positions.
        stats: dict[object, list[float]] = {arm: [0, 0.0] for arm in candidates}
        rng = random.Random(self._random.getrandbits(32))
        deadline = (  # optional wall-clock cutoff
            time.monotonic() + self.time_limit
            if self.time_limit is not None else None
        )

        # iterating x (default=100) times
        for _ in range(self.iterations):
            if deadline is not None and time.monotonic() >= deadline:
                break # time's up
            choice = _ucb_select(stats, self.exploration)  # which arm to sample
            sim = self._copy(game_state)  # fresh copy each rollout
            determinize(sim, viewer_index, rng)  # sample a plausible hidden world
            # Baseline before the action, so the immediate score is a DELTA.
            # A delta cancels the shared board/hand noise that would otherwise
            # swamp a single action's small effect (e.g. +1 Power = 0.05).
            baseline = _position_value(sim, viewer_index, self._heuristic)
            try:
                apply(sim, choice)  # play our current test action
            except Exception:
                # The action could not run (e.g. no playable card). That is not a
                # lost game, so penalise mildly and keep the arm in contention.
                stats[choice][0] += 1
                stats[choice][1] -= ILLEGAL_ACTION_PENALTY
                continue
            immediate = _position_value(sim, viewer_index, self._heuristic) - baseline
            if not sim.is_over():
                try:
                    self._rollout(sim, rng)  # heuristic plays both players looking ahead
                except Exception:
                    pass  # a broken rollout still scores the leaf
            future = _position_value(sim, viewer_index, self._heuristic)
            # Blend: the immediate delta is the signal, the rollout is context.
            value = 0.7 * immediate + 0.3 * future
            if choice is None:
                value -= STOP_PENALTY  # idling is a last resort, not a default
            stats[choice][0] += 1
            stats[choice][1] += value

        best = max(  # highest mean value
            stats,
            key=lambda arm: (
                stats[arm][1] / stats[arm][0]
                if stats[arm][0] else -math.inf
            ),
        )
        return best

    def _rollout(self, game_state: "GameState", rng: random.Random) -> None:
        for index, player in enumerate(game_state.players):
            policy = self._policies[index]  # one sampling policy per seat
            policy._random.seed(rng.getrandbits(32))
            game_state.set_controller(player, policy)

        # Play a fixed number of player-turns. Do NOT stop early on returning to
        # the viewer's turn: mid-turn the viewer is already current, so that
        # would end the rollout after a single turn and erase the action's effect.
        turns = 0
        while turns < self.rollout_turns and not game_state.is_over():
            ai = game_state.players[game_state.current_player_index].controller
            _run_turn(game_state, ai)  # one full player-turn
            turns += 1

    def _copy(self, game_state: "GameState") -> "GameState":
        """Deep-copy the game without dragging the live chooser/controllers."""
        saved_chooser = game_state.chooser
        saved_controllers = [player.controller for player in game_state.players]
        game_state.chooser = FirstChoice()  # keep the copy free of live AI state
        for player in game_state.players:
            player.controller = None
        try:
            return deepcopy(game_state)  # isolated sandbox for one rollout
        finally:  # always restore the real game
            game_state.chooser = saved_chooser
            for player, controller in zip(game_state.players, saved_controllers):
                player.controller = controller