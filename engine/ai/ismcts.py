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

# Leaf weights. Power progress is the win condition and leads at weight 1.0.
# Board development must be worth roughly what it costs: playing a 3-cost ally
# spends 0.15 of power value, so the board term needs enough weight that the ally
# is not a net loss. 0.05 was tuned empirically: lower and the AI never builds a
# board, higher and it hoards cards and stalls instead of gaining Power.
BOARD_WEIGHT = 0.05
HAND_WEIGHT = 0.002
# Power denial: rewards keeping the opponent suppressed even when the viewer is
# not gaining. Off by default because it can make both sides fate each other
# forever instead of racing to 20.
DENIAL_WEIGHT = 0.0
# Closeness to the win threshold. The progress term is a DIFFERENCE, so it scores
# "both at 0" and "both at 18" identically. That is wrong: at 18 you are one turn
# from winning. This term rewards absolute progress, which breaks the Fate
# tug-of-war stalemate where neither side can hold a lead.
CLOSENESS_WEIGHT = 0.0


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
def _position_value(
    game_state: "GameState",
    viewer_index: int,
    scorer: HeuristicAI,
    board_weight: float = BOARD_WEIGHT,
    hand_weight: float = HAND_WEIGHT,
    denial_weight: float = DENIAL_WEIGHT,
    closeness_weight: float = CLOSENESS_WEIGHT,
    opponent_weight: float = 1.0,
) -> float:
    if game_state.winner is not None:
        return 1.0 if game_state.winner == viewer_index else -1.0  # win/loss check
    viewer = game_state.players[viewer_index]
    opponent = game_state.players[1 - viewer_index]
    win = prince_john.WIN_POWER or 20
    # Power is the win condition, so it leads. Board development must be worth
    # roughly what it costs: playing a 3-cost ally spends 0.15 of power value, so
    # the board term needs enough weight that the ally is not a net loss.
    # 0.05 was tuned empirically: lower and the AI never builds a board, higher
    # and it hoards cards and stalls instead of gaining Power.
    # opponent_weight < 1 discounts the opponent's Power. During a rollout the
    # opponent's gains are mostly draw luck, not a response to our action, so
    # counting them fully injects noise into every arm's score.
    progress = (
        viewer.power.amount - opponent_weight * opponent.power.amount
    ) / win  # (-1,1)
    board = _board_value(viewer, scorer) - _board_value(opponent, scorer)
    hand = _hand_value(viewer, scorer) - _hand_value(opponent, scorer)
    # Optional power-denial term: rewards keeping the opponent suppressed even
    # when the viewer is not gaining. Off by default (0.0) because it can make
    # both sides fate each other forever instead of racing to 20.
    denial = -denial_weight * (opponent.power.amount / win)
    # Absolute progress toward 20, so "both at 18" scores better than "both at 0".
    closeness = closeness_weight * (viewer.power.amount / win)
    return progress + closeness + board_weight * board + hand_weight * hand + denial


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


# ===== Turn tree =====
# A node stores only the ARM that led to it, never a game state. Each iteration
# replays the arm path on a freshly determinized copy, which is what makes this
# a true information-set search: the tree is shared, the hidden world is not.
class _Node:
    __slots__ = (
        "parent", "arm", "children", "visits", "value", "untried", "prior",
        "priors",
    )

    def __init__(
        self, parent: "_Node | None" = None, arm: object = None,
        prior: float = 0.0,
    ) -> None:
        self.parent = parent
        self.arm = arm
        self.children: dict[object, "_Node"] = {}
        self.visits = 0
        self.value = 0.0
        self.untried: list = []  # arms not yet expanded from this node
        self.prior = prior  # heuristic prior probability of this arm
        self.priors: dict = {}  # prior for each arm still in ``untried``


def _action_arms(location: "Location") -> list:
    """Stable action arms.

    ``available_actions()`` returns a DIFFERENT list depending on which actions
    are already used (Sir Hiss reopens covered top actions), so a flat slot index
    can point at the wrong action after a copy. Encoding the zone and the index
    within that zone's own list is stable across deepcopy and across turns.
    """
    available = {id(action) for action in location.available_actions()}
    arms = []
    for zone, actions in (
        ("top", location.top_actions),
        ("bottom", location.bottom_actions),
    ):
        for index, action in enumerate(actions):
            if id(action) in available and not action.used_this_turn:
                arms.append(("action", zone, index))
    arms.append(("stop",))  # stop acting and end the turn
    return arms


def _decision_arms(state: "GameState", viewer_index: int | None = None) -> list:
    """Arms available at the current decision point (empty = turn is over)."""
    if state.is_over():
        return []
    if viewer_index is not None and state.current_player_index != viewer_index:
        # The tree plans only the viewer's own turn. Without this the search
        # grows into the opponent's turn and the play-out would hijack it.
        return []
    player = state.get_current_player()
    stage = state.turn_stage
    if stage is TurnState.MOVING:
        if player.has_moved:
            return [("advance",)]
        return [
            ("move", index)
            for index in range(len(player.board.locations))
            if index != player.mover_location
        ]
    if stage is TurnState.ACTIONS:
        location = player.current_location()
        if location is None:
            return [("stop",)]
        return _action_arms(location)
    return [("advance",)]


def _apply_arm(state: "GameState", arm: tuple) -> None:
    """Perform one arm on ``state`` (mutates it)."""
    kind = arm[0]
    if kind == "move":
        state.get_current_player().move_mover(arm[1])
        state.advance_turn_stage()  # MOVING -> ACTIONS
    elif kind == "action":
        location = state.get_current_player().current_location()
        if location is not None:
            zone, index = arm[1], arm[2]
            actions = (
                location.top_actions if zone == "top"
                else location.bottom_actions
            )
            if 0 <= index < len(actions):
                actions[index].do_action(state)
    elif kind == "stop":
        # Run out the rest of the turn (draw, end, hand to the next player).
        guard = 0
        while (not state.is_over()
               and state.turn_stage is not TurnState.START_OF_TURN
               and guard < 20):
            state.advance_turn_stage()
            guard += 1
    else:  # "advance"
        state.advance_turn_stage()


def _fast_forward(state: "GameState") -> None:
    """Advance through stages that need no decision, stopping at MOVING/ACTIONS."""
    guard = 0
    while not state.is_over() and guard < 20:
        guard += 1
        stage = state.turn_stage
        if stage is TurnState.ACTIONS:
            return
        if stage is TurnState.MOVING:
            if not state.get_current_player().has_moved:
                return
            state.advance_turn_stage()
            continue
        state.advance_turn_stage()


def _arm_priors(state: "GameState", arms: list, scorer: HeuristicAI) -> dict:
    """Heuristic prior probability for each arm, normalized to sum to 1.

    This is what makes the search *refine* the tuned heuristic instead of
    replacing it with rollout noise. Without a prior, ISMCTS using the same
    weights as its rollout policy can only tie the heuristic or lose to it.
    """
    player = state.get_current_player()
    location = player.current_location()
    raw: dict = {}
    for arm in arms:
        kind = arm[0]
        score = 0.0
        try:
            if kind == "action" and location is not None:
                zone, index = arm[1], arm[2]
                actions = (
                    location.top_actions if zone == "top"
                    else location.bottom_actions
                )
                if 0 <= index < len(actions):
                    score = scorer.score_action(state, actions[index], location)
            elif kind == "move":
                score = scorer.score_location(state, arm[1])
        except Exception:
            score = 0.0
        raw[arm] = max(0.0, float(score))

    # Floor so no arm is starved of exploration (notably "stop").
    floor = 0.05 * max(raw.values(), default=0.0)
    raw = {arm: value + floor for arm, value in raw.items()}
    total = sum(raw.values())
    if total <= 0:
        uniform = 1.0 / len(arms) if arms else 0.0
        return {arm: uniform for arm in arms}
    return {arm: value / total for arm, value in raw.items()}


def _puct_child(node: _Node, c_puct: float) -> _Node:
    """Pick the child with the best PUCT score.

        score = Q + c_puct * P * sqrt(N_parent) / (1 + N_child)

    Q is the mean value, P the heuristic prior. A high prior gets explored
    early; as visits accumulate the Q term takes over. This is the AlphaZero
    selection rule, and it is what lets the search trust the tuned weights
    until it has evidence to override them.
    """
    total = sum(child.visits for child in node.children.values())
    sqrt_total = math.sqrt(total) if total > 0 else 1.0
    best = None
    best_score = -math.inf
    for child in node.children.values():
        q = child.value / child.visits if child.visits else 0.0
        u = c_puct * child.prior * sqrt_total / (1 + child.visits)
        score = q + u
        if score > best_score:
            best_score = score
            best = child
    return best if best is not None else next(iter(node.children.values()))


class ISMCTSAI(AI):
    """Information Set MCTS guided by the tuned heuristic weights."""

    name = "ISMCTS AI"

    def __init__(self, seed: int | None = None, weights_path: str | Path = None, weights_override: dict | None = None, iterations: int = 100, rollout_turns: int = 6, temperature: float = 0.6, top_k: int = 3, exploration: float = 1.2, time_limit: float | None = None, board_weight: float = BOARD_WEIGHT, hand_weight: float = HAND_WEIGHT, denial_weight: float = DENIAL_WEIGHT, closeness_weight: float = CLOSENESS_WEIGHT, opponent_weight: float = 1.0, future_weight: float = 0.3,) -> None:
        super().__init__(seed)
        path = Path(weights_path) if weights_path else DEFAULT_WEIGHTS_PATH # json file path
        source = deepcopy(weights_override) if weights_override is not None \
            else _read_weights(path)
        self._weights = _validate_weights(deepcopy(source), path)

        # Defaults are tuned for interactive play (~0.5s/turn). Evaluation runs
        # (sweep_ismcts) raise these explicitly; 400/20 costs ~3.7s/turn.
        self.iterations = max(1, int(iterations))  # tree iterations per turn
        self.rollout_turns = max(1, int(rollout_turns))  # player-turns simulated ahead
        self.exploration = float(exploration)  # UCB1 explore balance (does it try new things, or stick with the 'best')
        self.time_limit = time_limit  # optional per-turn cap; None = run every iteration
        self.board_weight = float(board_weight)  # leaf weight for board development
        self.hand_weight = float(hand_weight)  # leaf weight for cards in hand
        self.denial_weight = float(denial_weight)  # leaf weight for suppressing the opponent
        self.closeness_weight = float(closeness_weight)  # leaf weight for absolute progress to 20
        self.opponent_weight = float(opponent_weight)  # how much the opponent's Power counts
        self.future_weight = float(future_weight)  # blend: rollout value vs immediate delta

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

    # ---- Leaf scoring
    def _leaf_value(self, game_state: "GameState", viewer_index: int) -> float:
        """Score a position using this AI's configured leaf weights."""
        return _position_value(
            game_state,
            viewer_index,
            self._heuristic,
            board_weight=self.board_weight,
            hand_weight=self.hand_weight,
            denial_weight=self.denial_weight,
            closeness_weight=self.closeness_weight,
            opponent_weight=self.opponent_weight,
        )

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
        """Plan the whole turn with the tree, then play it out."""
        player = game_state.get_current_player()
        if player.current_location() is None:
            return
        self._tree_search(game_state)

    # ---- Search ---- TREE LOOP ----
    def _search(self, game_state: "GameState", candidates: list, apply) -> object:
        """Legacy single-decision search, kept for move selection.

        ``candidates`` are location indices; ``apply`` performs one on a copy.
        """
        if not candidates:
            return None
        if len(candidates) == 1:
            return candidates[0]

        viewer_index = game_state.current_player_index
        stats: dict[object, list[float]] = {arm: [0, 0.0] for arm in candidates}
        rng = random.Random(self._random.getrandbits(32))
        deadline = (
            time.monotonic() + self.time_limit
            if self.time_limit is not None else None
        )

        for _ in range(self.iterations):
            if deadline is not None and time.monotonic() >= deadline:
                break
            choice = _ucb_select(stats, self.exploration)
            sim = self._copy(game_state)
            determinize(sim, viewer_index, rng)
            baseline = self._leaf_value(sim, viewer_index)
            try:
                apply(sim, choice)
            except Exception:
                stats[choice][0] += 1
                stats[choice][1] -= ILLEGAL_ACTION_PENALTY
                continue
            immediate = self._leaf_value(sim, viewer_index) - baseline
            if not sim.is_over():
                try:
                    self._rollout(sim, rng)
                except Exception:
                    pass
            future = self._leaf_value(sim, viewer_index)
            value = (
                (1.0 - self.future_weight) * immediate
                + self.future_weight * future
            )
            stats[choice][0] += 1
            stats[choice][1] += value

        return max(
            stats,
            key=lambda arm: (
                stats[arm][1] / stats[arm][0]
                if stats[arm][0] else -math.inf
            ),
        )

    def _tree_search(self, game_state: "GameState") -> None:
        """Plan and play the whole turn with a real MCTS tree.

        Each iteration replays the chosen arm path on a freshly determinized
        copy, so the tree is shared across hidden worlds (information-set MCTS).
        """
        viewer_index = game_state.current_player_index
        root = _Node()
        rng = random.Random(self._random.getrandbits(32))
        deadline = (
            time.monotonic() + self.time_limit
            if self.time_limit is not None else None
        )

        for _ in range(self.iterations):
            if deadline is not None and time.monotonic() >= deadline:
                break
            sim = self._copy(game_state)
            determinize(sim, viewer_index, rng)
            _fast_forward(sim)
            if sim.is_over():
                continue

            # Baseline BEFORE any arm is applied, on this same determinized copy.
            # Scoring the delta (after - before) cancels the shared board/hand
            # noise that otherwise swamps a single action's small effect
            # (+1 Power is only 0.05). Without this the tree sees pure noise.
            baseline = self._leaf_value(sim, viewer_index)

            # --- Selection: walk down the tree, replaying arms on the copy ---
            node = root
            path = [node]
            while not node.untried and node.children and not sim.is_over():
                node = _puct_child(node, self.exploration)
                path.append(node)
                try:
                    _apply_arm(sim, node.arm)
                except Exception:
                    break
                _fast_forward(sim)

            # --- Expansion: try one new arm ---
            immediate = 0.0
            if not sim.is_over():
                if not node.untried:
                    node.untried = _decision_arms(sim, viewer_index)
                    node.priors = _arm_priors(sim, node.untried, self._heuristic)
                if node.untried:
                    arm = node.untried.pop(rng.randrange(len(node.untried)))
                    prior = node.priors.get(arm, 0.0)
                    child = _Node(parent=node, arm=arm, prior=prior)
                    node.children[arm] = child
                    path.append(child)
                    try:
                        _apply_arm(sim, arm)
                    except Exception:
                        pass
                    _fast_forward(sim)
                    # The arm's own effect, measured against the pre-arm baseline.
                    immediate = self._leaf_value(sim, viewer_index) - baseline

            # --- Simulation: roll out the rest of the turn ---
            if not sim.is_over():
                try:
                    self._rollout(sim, rng)
                except Exception:
                    pass

            # --- Backpropagation ---
            # Blend the low-variance immediate delta with the rollout's context.
            # The rollout alone is too noisy at 100 iterations to rank arms.
            future = self._leaf_value(sim, viewer_index)
            value = (
                (1.0 - self.future_weight) * immediate
                + self.future_weight * future
            )
            for visited in path:
                visited.visits += 1
                visited.value += value

        # --- Play the most-visited line from the root ---
        guard = 0
        while root.children and not game_state.is_over() and guard < 40:
            guard += 1
            root = max(root.children.values(), key=lambda child: child.visits)
            try:
                _apply_arm(game_state, root.arm)
            except Exception:
                break
            if game_state.current_player_index != viewer_index:
                break  # the turn ended; never play the opponent's arms
            _fast_forward(game_state)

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