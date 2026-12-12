"""A first-pass, score-based AI for Prince John."""
from __future__ import annotations

import json
import math
from copy import deepcopy
from collections.abc import Sequence
from itertools import combinations
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar

from engine.actions.action import Action
from engine.ai.base import AI
from engine.cards.card import Card
from engine.choices import ChoiceContext, ChoiceError, ChoicePurpose
import engine.constants as constants
from engine.effects.common import _can_vanquish, _strength, removable_items
from engine.location import Location
from engine.player import Player
from engine.villains.prince_john import const as prince_john

if TYPE_CHECKING:
    from engine.game_state import GameState

T = TypeVar("T")
DEFAULT_WEIGHTS_PATH = Path(__file__).with_name("heuristic_weights.json")
TOTAL_FATE_HEROES = 9  # Number of hero cards in Prince John's fate deck.

# Discard staleness: each turn a card sits in hand lowers its keep value.
STALENESS_PER_TURN = 0.05   # fraction of value lost per turn held
STALENESS_CAP = 0.75        # max fraction lost, so very old cards always look discardable
# Small nudge to seek out discard actions when the hand is going stale.
STALENESS_DISCARD_BONUS = 0.12      # score bonus per turn the stalest card was held
STALENESS_DISCARD_BONUS_CAP = 1.2   # keeps the bonus from dominating the decision

_REQUIRED_ACTION_WEIGHTS = (
    constants.GAIN_POWER,
    constants.PLAY_CARD,
    constants.FATE,
    constants.VANQUISH,
    constants.DISCARD,
    constants.MOVE,
    constants.REMOVE_ITEM,
    constants.ACTIVATE,
)

_REQUIRED_TUNING_WEIGHTS = (
    "gain_power_remaining_bonus",
    "move_card_strength_bonus",
    "card_cost_penalty",
    "sir_hiss_covered_action_bonus",
    "intimidation_vanquish_bonus",
    "set_a_trap_vanquish_bonus",
    "hero_target_base",
    "hero_target_strength",
    "hero_target_stored_power",
    "stolen_power_effect_per_power",
    "imprison_location_bonus",
    "friar_tuck_warrant_bonus",
    "hero_location_ally_threat",
    "hero_location_existing_hero_penalty",
    "nutsy_location_bonus",
    "trigger_location_penalty",
    "attached_power_strength_bonus",
    "attached_power_fate_penalty",
    "attached_power_stacked_penalty",
)

# ensures weights are valid
def _validate_weights(weights: object, path: Path) -> dict[str, dict[str, float]]:
    required_sections = ("villain_cards", "fate_cards", "actions", "tuning")
    if not isinstance(weights, dict):
        raise ValueError(f"Heuristic weights in {path} must be a JSON object")

    for section in required_sections:
        if not isinstance(weights.get(section), dict):
            raise ValueError(
                f"Heuristic weights in {path} must include a {section!r} object"
            )
        for name, value in weights[section].items():
            if (not isinstance(name, str) or isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
                raise ValueError(
                    f"Invalid weight for {name!r} in section {section!r}"
                )


    missing_actions = set(_REQUIRED_ACTION_WEIGHTS) - weights["actions"].keys()
    if missing_actions:
        missing = ", ".join(sorted(missing_actions))
        raise ValueError(f"Heuristic weights in {path} are missing actions: {missing}")

    missing_tuning = set(_REQUIRED_TUNING_WEIGHTS) - weights["tuning"].keys()
    if missing_tuning:
        missing = ", ".join(sorted(missing_tuning))
        raise ValueError(f"Heuristic weights in {path} are missing tuning weights: {missing}")

    return {
        section: {name: float(value) for name, value in weights[section].items()}
        for section in required_sections
    }

# get weights from json file
def _read_weights(path: Path) -> dict[str, dict[str, float]]:
    with path.open(encoding="utf-8") as weight_file:
        weights = json.load(weight_file)
    return _validate_weights(weights, path)


class HeuristicAI(AI):
    """Choose actions using card and action weights loaded from JSON."""

    name = "Heuristic AI"

    def __init__(
        self,
        seed: int | None = None,
        weights_path: str | Path | None = None,
        weights_override: dict[str, dict[str, float]] | None = None,
    ) -> None:
        super().__init__(seed)
        self.weights_path = Path(weights_path) if weights_path else DEFAULT_WEIGHTS_PATH
        weights = (
            _validate_weights(deepcopy(weights_override), self.weights_path)
            if weights_override is not None
            else _read_weights(self.weights_path)
        )
        self.villain_card_values = weights["villain_cards"]
        self.fate_card_values = weights["fate_cards"]
        self.action_values = weights["actions"]
        self.tuning = weights["tuning"]

    # updates weights with changes made during training
    def save_weights(self, path: str | Path | None = None) -> None:
        """Write the current mutable weights for reuse by a later AI instance."""
        destination = Path(path) if path is not None else self.weights_path
        if destination.exists():
            with destination.open(encoding="utf-8") as weight_file:
                weights = json.load(weight_file)
        else:
            weights = {}
        weights["villain_cards"] = self.villain_card_values
        weights["fate_cards"] = self.fate_card_values
        weights["actions"] = self.action_values
        weights["tuning"] = self.tuning
        weights = _validate_weights(weights, destination)
        with destination.open("w", encoding="utf-8") as weight_file:
            json.dump(weights, weight_file, indent=2, sort_keys=True)
            weight_file.write("\n")


    # moves to the best location (ignores current location)
    def decide_move(self, game_state: GameState) -> None:
        player = game_state.get_current_player()
        options = [
            index for index in range(len(player.board))
            if index != player.mover_location
        ]
        scored_locations = [
            (self.score_location(game_state, index), index)
            for index in options
        ]
        destination = self._choose_best(scored_locations)
        if destination is not None:
            player.move_mover(destination)

    # performs the best actions starting with the best
    def decide_actions(self, game_state: GameState) -> None:
        player = game_state.get_current_player()
        location = player.current_location()
        if location is None:
            return

        # A cancelled action stays unused, so remember attempts to avoid retry loops.
        attempted: set[int] = set()
        while not game_state.is_over():
            available = [
                action for action in location.available_actions()
                if not action.used_this_turn and id(action) not in attempted
            ]
            scored_actions = [
                (self.score_action(game_state, action, location), action)
                for action in available
            ]
            action = self._choose_best([
                (score, option) for score, option in scored_actions if score >= 0
            ])
            if action is None:
                break
            attempted.add(id(action))
            action.do_action(game_state)


    # based on the prompt and options, returns the best choice
    def choose(self, prompt: str, options: Sequence[T], disabled: Sequence[T] = (), context: ChoiceContext | None = None) -> T:
        # random choice if no context
        if context is None:
            return super().choose(prompt, options, disabled)

        available = [option for option in options if option not in disabled]
        if not available:
            raise ChoiceError(f"No options for {prompt!r}")

        # play card and fate action (select one card from list)
        if context.purpose in (ChoicePurpose.PLAY_CARD, ChoicePurpose.FATE_CARD):
            cards = [option for option in available if isinstance(option, Card)]
            scored = [ # scored is a list of (value, card) pairs, that are safe to play
                (self.card_value(option, context), option)
                for option in cards
                if (
                    context.purpose is not ChoicePurpose.PLAY_CARD
                    or context.player is None
                    or self._safe_to_play(option, context.player)
                )
            ]
            if scored:
                choice = self._choose_best(scored)
                if choice is not None:
                    return choice
            if cards:
                raise ChoiceError(f"No suitable card for {prompt!r}")

        # chooses who to fate (for 3+ player games)
        if context.purpose is ChoicePurpose.FATE_PLAYER:
            players = [option for option in available if isinstance(option, Player)]
            if players:
                return max(players, key=self._player_threat)

        # If hero can be vanquished by allies on board, considers if a move would help (for set a trap)
        if context.purpose is ChoicePurpose.MOVE_ALLY_IF_NEEDED:
            if context.player is None: # fallback to random
                return super().choose(prompt, available)
            return not _can_vanquish(context.player)

        # vanquishes the most valuable hero (most annoying)
        if context.purpose is ChoicePurpose.VANQUISH_HERO:
            heroes = [
                hero for hero in available
                if isinstance(hero, Card)
                and context.player is not None
                and self._can_vanquish_hero(context.player, hero)
            ]
            if not heroes:
                raise ChoiceError("No available hero can be vanquished")
            return max(heroes, key=lambda hero: self._hero_value(context.player, hero))

        # where to play a hero, based on where other heroes are, and strength of allies that can vanquish them
        if context.purpose is ChoicePurpose.PLAY_HERO_LOCATION:
            locations = [
                location for location in available
                if isinstance(location, Location)
            ]
            target = context.target_player
            if locations and target is not None:
                scored_locations = [
                    (
                        self._score_hero_location(
                            target,
                            location,
                            context.card,
                        ),
                        location,
                    )
                    for location in locations
                ]
                return self._choose_best(scored_locations)

        if context.purpose is ChoicePurpose.PLAY_ALLY_LOCATION:
            locations = [
                location for location in available
                if isinstance(location, Location)
            ]
            ally = context.card
            if locations and ally is not None:
                return max(
                    locations,
                    key=lambda location: self._score_ally_location(
                        context.player,
                        location,
                        ally,
                    ),
                )

        if context.purpose is ChoicePurpose.ATTACH_CARD_HOST:
            hosts = [
                host for host in available
                if isinstance(host, Card)
            ]
            item = context.card
            if hosts and item is not None:
                return max(
                    hosts,
                    key=lambda host: self._score_item_host(
                        context.player,
                        host,
                        item,
                    ),
                )

        if context.purpose is ChoicePurpose.STOLEN_POWER_HERO:
            heroes = [
                hero for hero in available
                if isinstance(hero, Card)
            ]
            if heroes:
                return max(
                    heroes,
                    key=lambda hero: self._score_power_target(
                        context.target_player or context.player,
                        hero,
                    ),
                )

        if context.purpose is ChoicePurpose.STOLEN_POWER_AMOUNT:
            if available:
                return max(available)

        if context.purpose is ChoicePurpose.REMOVE_REMOVABLE_ITEM:
            items = [
                item for item in available
                if isinstance(item, Card)
            ]
            if items:
                return max(
                    items,
                    key=lambda item: self._score_removable_item(
                        context.player,
                        item,
                    ),
                )

        if context.purpose is ChoicePurpose.MOVE_CARD_DESTINATION:
            locations = [
                location for location in available
                if isinstance(location, Location)
            ]
            card = context.card
            if locations and card is not None:
                if card.name == prince_john.SHERIFF_OF_NOTTINGHAM:
                    hero_locations = [
                        location for location in locations
                        if any(
                            isinstance(hero, Card)
                            and getattr(hero, "type", "") == constants.HERO
                            for hero in location.top_cards
                        )
                    ]
                    if hero_locations:
                        return super().choose(
                            prompt,
                            hero_locations,
                        )
                return super().choose(prompt, locations)

        # moving item/ally action
        if context.purpose is ChoicePurpose.MOVE_CARD and context.player is not None:
            cards = [card for card in available if isinstance(card, Card)]
            if cards:
                return max(
                    cards,
                    key=lambda card: self._keep_value(card, context.player)
                    + (getattr(card, "strength", 0) or 0)
                    * self.tuning["move_card_strength_bonus"],
                )

        return super().choose(prompt, available)

    # based on prompt and options, returns a list of what to do (discard multiple cards, vanquish with multiple cards)
    def choose_many(self, prompt: str, options: Sequence[T], min_count: int = 0, max_count: int | None = None, context: ChoiceContext | None = None) -> list[T]:
        if len(options) < min_count:
            raise ChoiceError(f"Not enough options for {prompt!r}")

        # which cards to discard
        if context is not None and context.purpose is ChoicePurpose.DISCARD_CARDS:
            if context.player is None or not all(isinstance(card, Card) for card in options):
                return super().choose_many(prompt, options, min_count, max_count)
            return self._choose_discards(
                options, min_count, max_count, context.player,
                context.game_state,
            )

        # which cards to use in a vanquish action
        if (context is not None
                and context.purpose is ChoicePurpose.VANQUISH_ALLIES
                and context.player is not None
                and context.required_strength is not None
                and all(isinstance(ally, Card) for ally in options)):
            return self._choose_vanquish_allies(
                prompt, options, min_count, max_count, context
            )

        # random fallback
        return super().choose_many(prompt, options, min_count, max_count)

    # gets the score of a location from the score of its actions
    def score_location(self, game_state: GameState, location_index: int) -> float:
        player = game_state.get_current_player()
        location = player.board.location_at(location_index)
        action_scores = [
            self.score_action(game_state, action, location)
            for action in location.available_actions()
            if not action.used_this_turn
        ]
        # Estimate a location by adding the value of its currently available actions.
        return sum(max(0.0, score) for score in action_scores)

    def _gain_power_value(self, player: Player, amount: int) -> float:
        reduction = sum(
            getattr(card, "power_gain_reduction", 0)
            for board_location in player.board.locations
            for card in board_location.get_cards()
        )
        gain = max(0, amount - reduction)
        remaining = max(1, prince_john.WIN_POWER - player.power.amount)
        useful_gain = min(gain, remaining)
        return self.action_values[constants.GAIN_POWER] * useful_gain * (
            1 + self.tuning["gain_power_remaining_bonus"] / remaining
        )

    # get the score of a certain action
    def score_action(self, game_state: GameState, action: Action, location: Location | None = None) -> float:
        player = game_state.get_current_player()
        location = location or player.current_location()
        intent = action.intent


        if intent == constants.GAIN_POWER:
            amount = action.amount or 0
            # the closer you are to goal power (20), the better power gain is
            return self._gain_power_value(player, amount)

        # get best card to play
        if intent == constants.PLAY_CARD:
            values = [
                self.card_value(
                    card,
                    ChoiceContext(ChoicePurpose.PLAY_CARD, player=player),
                    self._effective_cost(player, card, location),
                )
                for card in player.hand
                if self._can_play_at(game_state, player, card, location)
            ]
            return max(values, default=-10.0)


        if intent == constants.FATE:
            opponents = [opponent for opponent in game_state.players if opponent is not player]
            if not opponents:
                return -10.0
            # increases when the opponent is close to winning
            strongest_opponent = max(opponents, key=self._player_threat)
            return (
                self.action_values[constants.FATE]
                + self._player_threat(strongest_opponent)
                / 5
            )


        # returns the best hero that can be vanquished
        if intent == constants.VANQUISH:
            if not _can_vanquish(player):
                return -10.0
            heroes = [
                hero for board_location in player.board.locations
                for hero in board_location.top_cards
                if isinstance(hero, Card)
                and getattr(hero, "type", "") == constants.HERO
                and self._can_vanquish_hero(player, hero)
            ]
            return self.action_values[constants.VANQUISH] + max(
                (self._hero_value(player, hero) for hero in heroes),
                default=0.0,
            )

        # compares card value to expected card value from the deck
        if intent == constants.DISCARD:
            if not player.hand:
                return -10.0
            replacement = self._expected_draw_value(player)
            possible_gain = sum(
                max(0.0, replacement - self._keep_value(card, player))
                for card in player.hand
            )
            # Small bonus for clearing a stale hand; capped so it stays a nudge.
            stalest = max(
                (getattr(card, "turns_in_hand", 0) for card in player.hand),
                default=0,
            )
            staleness_bonus = min(
                stalest * STALENESS_DISCARD_BONUS,
                STALENESS_DISCARD_BONUS_CAP,
            )
            return (
                self.action_values[constants.DISCARD]
                + max(0.0, possible_gain)
                + staleness_bonus
            )

        # checks if moving the best card to move is worth it
        if intent == constants.MOVE:
            movable = self._movable_cards(player)
            if not movable:
                return -10.0
            return self.action_values[constants.MOVE] + max(
                self._keep_value(card, player) for card in movable
            ) * 0.25


        # is removing item (clever disguise) worth it
        if intent == constants.REMOVE_ITEM:
            items = [
                item for item in removable_items(player)
                if player.power.can_afford(item.removable_cost or 0)
            ]
            if not items:
                return -10.0
            return self.action_values[constants.REMOVE_ITEM] + max(
                self.card_value(
                    item,
                    ChoiceContext(ChoicePurpose.FATE_CARD, target_player=player),
                )
                for item in items
            ) * 0.5

        # not used for PJ v PJ
        if intent == constants.ACTIVATE:
            return self.action_values[constants.ACTIVATE]

        return 0.0


    # used for villain and fate deck cards
    def card_value(self, card: Card, context: ChoiceContext, effective_cost: int | None = None) -> float:
        if context.purpose is ChoicePurpose.FATE_CARD:
            value = self.fate_card_values.get(
                card.name, self._generic_card_value(card)
            )
            target = context.target_player
            if target is not None:
                # These cards become more disruptive when the target has more Power.
                if card.name in (prince_john.STEAL_FROM_THE_RICH, prince_john.LITTLE_JOHN):
                    value += min(
                        target.power.amount,
                        4,
                    ) * self.tuning["stolen_power_effect_per_power"]
                elif card.name == prince_john.FRIAR_TUCK:
                    warrants_at_location = [
                        sum(
                            board_card.name == prince_john.WARRANT
                            for board_card in location.get_cards()
                        )
                        for location in target.board.locations
                    ]
                    value += max(warrants_at_location, default=0) * self.tuning[
                        "friar_tuck_warrant_bonus"
                    ]
            return value

        value = self.villain_card_values.get(
            card.name, self._generic_card_value(card)
        )
        # Use the current location's modifiers when the caller hasn't supplied a cost.
        if effective_cost is None:
            location = (
                context.player.current_location()
                if context.purpose is ChoicePurpose.PLAY_CARD
                and context.player is not None
                else None
            )
            effective_cost = (
                self._effective_cost(context.player, card, location)
                if context.purpose is ChoicePurpose.PLAY_CARD
                and context.player is not None
                else card.cost
            )
        cost = effective_cost
        value -= cost * self.tuning["card_cost_penalty"]

        player = context.player
        if player is not None:
            heroes = [
                hero for location in player.board.locations
                for hero in location.top_cards
                if isinstance(hero, Card)
                if getattr(hero, "type", "") == constants.HERO
            ]
            if card.name == prince_john.BEAUTIFUL_LOVELY_TAXES: # higher value when heroes present
                value += self._gain_power_value(player, len(heroes))
            elif card.name == prince_john.IMPRISON:
                location_bonus = 0.0
                for location in player.board.locations:
                    if location.name == prince_john.THE_JAIL:
                        continue
                    movable_heroes = [
                        hero for hero in location.top_cards
                        if isinstance(hero, Card)
                        and getattr(hero, "type", "") == constants.HERO
                        and prince_john.THE_JAIL
                        not in getattr(hero, "cannot_enter", [])
                    ]
                    if movable_heroes:
                        location_bonus += (
                            self.tuning["imprison_location_bonus"]
                            / len(movable_heroes)
                        )
                value += location_bonus
            elif card.name == prince_john.WARRANT: # higher value when fate deck has cards in it
                # Non-hero fate cards remain in the piles but cannot trigger Warrant.
                remaining_heroes = sum(
                    fate_card.type == constants.HERO
                    for fate_card in player.fate_deck.get_all_cards()
                )
                value += (
                    remaining_heroes / TOTAL_FATE_HEROES
                    * 1.0
                )
            elif card.name == prince_john.SHERIFF_OF_NOTTINGHAM and heroes: # higher value when heroes on the board
                value += 1.0
            elif card.name == prince_john.SIR_HISS: # higher value when actions are covered by heroes
                covered = any(
                    location.is_covered() and location.top_actions
                    for location in player.board.locations
                )
                if covered:
                    value += self.tuning["sir_hiss_covered_action_bonus"]
            elif card.name == prince_john.INTIMIDATION and _can_vanquish(player): # higher value when you can vanquish
                value += self.tuning["intimidation_vanquish_bonus"]
            elif card.name == prince_john.SET_A_TRAP and self._safe_to_play(card, player): # higher value when you can play (can vanquish)
                value += self.tuning["set_a_trap_vanquish_bonus"]
        return value

    # deciding what to discard, if any
    def _choose_discards(self, cards: Sequence[Card], min_count: int, max_count: int | None, player: Player, game_state: "GameState | None" = None) -> list[Card]:
        limit = len(cards) if max_count is None else min(max_count, len(cards))
        if min_count > limit:
            raise ChoiceError("Cannot discard the required number of cards")

        replacement = self._expected_draw_value(player)

        # A card that cannot be played right now is dead weight: it does nothing
        # for us and blocks a draw. Rank those first so a hand of unplayable
        # condition cards can always be cycled instead of stalling forever.
        def rank_value(card: Card) -> float:
            keep = self._keep_value(card, player)
            return keep - self._staleness_discount(card, keep)

        def is_dead(card: Card) -> bool:
            if game_state is None:
                return False  # without the state we cannot judge playability
            return not self._can_play_at(
                game_state, player, card, player.current_location()
            )

        ranked = sorted(
            cards,
            key=lambda card: (0 if is_dead(card) else 1, rank_value(card)),
        )
        # Always satisfy the minimum; discard extra cards only if a draw is better.
        chosen = ranked[:min_count]

        for card in ranked[min_count:limit]:
            # Compare the SAME discounted value used for ranking. Using the raw
            # keep value here meant an expensive-but-dead card (e.g. Greed at 56)
            # never looked worse than a draw, so nothing was ever discarded.
            if not is_dead(card) and rank_value(card) >= replacement:
                break
            chosen.append(card)
        return chosen

    def _staleness_discount(self, card: Card, keep_value: float) -> float:
        """How much less a card is worth the longer it has sat in hand.

        A fraction of the card's own value, so expensive cards lose more in
        absolute terms. Grows linearly with turns held, then hard-caps so a very
        old card is always a discard candidate. The cap is generous because AI
        games run far longer than the ~100-turn human ceiling.
        """
        turns = getattr(card, "turns_in_hand", 0)
        fraction = min(turns * STALENESS_PER_TURN, STALENESS_CAP)
        return keep_value * fraction

    # choosing which allies to use in a vanquish
    def _choose_vanquish_allies(self, prompt: str, options: Sequence[Card], min_count: int, max_count: int | None, context: ChoiceContext) -> list[Card]:
        player = context.player
        hero = context.card
        required_strength = context.required_strength
        if player is None or hero is None or required_strength is None:
            # Without the vanquish details, defer to the random chooser
            return super().choose_many(prompt, options, min_count, max_count)

        limit = len(options) if max_count is None else min(max_count, len(options))
        if min_count > limit:
            raise ChoiceError(f"Not enough allies for {prompt!r}")

        # Compare whole groups to avoid excess strength and preserve useful allies
        best_score: tuple[int, int, int, int, int] | None = None
        best_groups: list[tuple[Card, ...]] = []
        # Try every permitted group size; larger groups can reduce strength waste.
        for count in range(min_count, limit + 1):
            for group in combinations(options, count):
                strength = sum(_strength(ally, player) for ally in group)
                if strength < required_strength:
                    continue

                excess_strength = strength - required_strength
                valuable_allies_used = 0
                golden_arrows = 0
                protected_allies = 0
                for ally in group:
                    attached_items = ally.attached_items
                    # Bow protects the ally from being discarded in the vanquish.
                    has_bow = any(
                        item.name == prince_john.BOW_AND_ARROWS
                        for item in attached_items
                    )
                    if (ally.name in (
                            prince_john.SHERIFF_OF_NOTTINGHAM,
                            prince_john.SIR_HISS,
                    ) and not has_bow):
                        valuable_allies_used += 1
                    golden_arrows += sum(
                        item.name == prince_john.GOLDEN_ARROW
                        for item in attached_items
                    )
                    protected_allies += has_bow

                # Tuple order defines priorities: strength fit, utility, then items.
                score = (
                    excess_strength,
                    valuable_allies_used,
                    -golden_arrows,
                    -protected_allies,
                    count,
                )
                if best_score is None or score < best_score:
                    best_score = score
                    best_groups = [group]
                elif score == best_score:
                    best_groups.append(group)

        if best_groups:
            # Break ties randomly
            return list(self._random.choice(best_groups))

        raise ChoiceError(f"Not enough strength to vanquish {hero.name}")

    # check if a certain hero can be vanquished
    def _can_vanquish_hero(self, player: Player, hero: Card) -> bool:
        if any(item.prevents_vanquish for item in hero.attached_items):
            return False

        hero_location = next(
            (location for location in player.board.locations if hero in location.top_cards),
            None,
        )
        if hero_location is None:
            return False

        total_strength = 0
        for location in player.board.locations:
            for ally in location.bottom_cards:
                if (getattr(ally, "type", "") != constants.ALLY
                        or ally.name in hero.immune_to):
                    continue
                # Allies can fight at the hero's location or within their range.
                in_range = location is hero_location or (
                    ally.vanquish_range >= 1
                    and location in player.board.get_adjacent_locations(hero_location)
                )
                if in_range:
                    total_strength += _strength(ally, player)
        return total_strength >= _strength(hero, player)

    # get the value of the hero based on strength and power on the hero
    def _hero_value(self, player: Player, hero: Card) -> float:
        return (
            self.tuning["hero_target_base"]
            + _strength(hero, player) * self.tuning["hero_target_strength"]
            + hero.stored_power * self.tuning["hero_target_stored_power"]
        )

    # gets threat of player (how close to winning)
    def _player_threat(self, player: Player) -> float:
        hero_count = sum(
            1 for location in player.board.locations
            for card in location.top_cards
            if getattr(card, "type", "") == constants.HERO
        )
        return (
            player.power.amount * 1.5
            + hero_count * 0.5
        )

    def _score_hero_location(
        self,
        target: Player,
        location: Location,
        hero: Card | None,
    ) -> float:
        if location.is_covered():
            return -self.tuning["hero_location_existing_hero_penalty"]

        coverage_score = 0.0
        for action in location.top_actions:
            if action.intent == constants.GAIN_POWER:
                coverage_score += self._gain_power_value(target, action.amount or 0)
            else:
                coverage_score += self.action_values.get(action.intent, 0.0)

        nearby_strength = 0
        for ally_location in target.board.locations:
            for ally in ally_location.bottom_cards:
                if (not isinstance(ally, Card)
                        or getattr(ally, "type", "") != constants.ALLY):
                    continue
                if ally_location is location:
                    nearby_strength += _strength(ally, target)
                elif (
                    getattr(ally, "vanquish_range", 0) >= 1
                    and ally_location in target.board.get_adjacent_locations(location)
                ):
                    nearby_strength += _strength(ally, target)

        hero_count = sum(
            1 for card in location.top_cards
            if isinstance(card, Card)
            and getattr(card, "type", "") == constants.HERO
        )
        existing_penalty = (
            hero_count * self.tuning["hero_location_existing_hero_penalty"]
        )
        threat_penalty = (
            nearby_strength * self.tuning["hero_location_ally_threat"]
        )
        warrant_count = sum(
            1 for card in location.get_cards()
            if isinstance(card, Card)
            and card.name == prince_john.WARRANT
        )
        warrant_penalty = (
            warrant_count * self._gain_power_value(target, 2)
        )
        return (
            coverage_score
            - existing_penalty
            - threat_penalty
            - warrant_penalty
        )

    def _score_ally_location(
        self,
        player: Player | None,
        location: Location,
        ally: Card,
    ) -> float:
        if player is None:
            return 0.0

        if ally.name == prince_john.SIR_HISS:
            action_scores = []
            for action in location.top_actions:
                if action.intent == constants.GAIN_POWER:
                    action_scores.append(
                        self._gain_power_value(player, action.amount or 0)
                    )
                else:
                    action_scores.append(
                        self.action_values.get(action.intent, 0.0)
                    )
            return max(action_scores, default=0.0)

        score = 0.0
        location_cards = location.get_cards()
        ally_count = sum(
            1 for card in location_cards
            if isinstance(card, Card)
            and getattr(card, "type", "") == constants.ALLY
        )
        if any(
            getattr(card, "name", "") == prince_john.NUTSY
            for card in location_cards
        ):
            score += ally_count * self.tuning["nutsy_location_bonus"]
        if any(
            getattr(card, "name", "") == prince_john.TRIGGER
            for card in location_cards
        ):
            score -= ally_count * self.tuning["trigger_location_penalty"]

        reachable_hero_strength = 0
        for hero_location in player.board.locations:
            for hero in hero_location.top_cards:
                if (not isinstance(hero, Card)
                        or getattr(hero, "type", "") != constants.HERO):
                    continue
                if hero_location is location:
                    reachable_hero_strength += _strength(hero, player)
                elif (
                    location in player.board.get_adjacent_locations(hero_location)
                    and ally.vanquish_range >= 1
                ):
                    reachable_hero_strength += _strength(hero, player)
        score += (
            reachable_hero_strength
            * 0.4
        )
        existing_allies = sum(
            1 for card in location.get_cards()
            if isinstance(card, Card)
            and getattr(card, "type", "") == constants.ALLY
        )
        score -= existing_allies * 0.25
        return score

    def _score_item_host(
        self,
        player: Player | None,
        host: Card,
        item: Card,
    ) -> float:
        score = 0.0
        if item.name == prince_john.GOLDEN_ARROW:
            if any(
                attached.name == prince_john.BOW_AND_ARROWS
                for attached in getattr(host, "attached_items", [])
            ):
                score += 100.0
        elif item.name == prince_john.BOW_AND_ARROWS:
            score += (
                _strength(host, player)
                * 0.5
            )
            score += (host.cost or 0) * 0.5
        elif item.name == prince_john.WARRANT:
            location = next(
                (
                    location for location in player.board.locations
                    if host in location.get_cards()
                ),
                None,
            ) if player is not None else None
            if location is not None:
                action_score = 0.0
                hero_count = sum(
                    1 for card in location.top_cards
                    if isinstance(card, Card)
                    and getattr(card, "type", "") == constants.HERO
                )
                for action in location.top_actions:
                    if action.intent == constants.GAIN_POWER:
                        action_score += self._gain_power_value(
                            player,
                            action.amount or 0,
                        )
                    else:
                        action_score += self.action_values.get(action.intent, 0.0)
                score += action_score / (1 + hero_count)
        return score

    def _score_power_target(self, player: Player | None, hero: Card) -> float:
        fate_value = self.fate_card_values.get(
            hero.name,
            self._generic_card_value(hero),
        )
        return (
            _strength(hero, player) * self.tuning["attached_power_strength_bonus"]
            - fate_value * self.tuning["attached_power_fate_penalty"]
            - hero.stored_power * self.tuning["attached_power_stacked_penalty"]
        )

    def _score_removable_item(
        self,
        player: Player | None,
        item: Card,
    ) -> float:
        if player is None:
            return 0.0

        host = next(
            (
                board_card for location in player.board.locations
                for board_card in location.get_cards()
                if item in getattr(board_card, "attached_items", [])
            ),
            None,
        )
        hero_score = 0.0
        if host is not None:
            hero_score = self.fate_card_values.get(
                host.name,
                self._generic_card_value(host),
            )

        cost = item.removable_cost or 0
        remaining_power = max(0, player.power.amount - cost)
        return hero_score - cost + remaining_power * 0.1

    # used to see if we should discard or keep a card
    def _keep_value(self, card: Card, player: Player) -> float:
        return self.card_value(
            card,
            ChoiceContext(ChoicePurpose.PLAY_CARD, player=player),
        )

    # WITHOUT looking at cards, get the avg keep value (this is fine, since discard pile is visible, thus we know what cards are in our deck)
    def _expected_draw_value(self, player: Player) -> float:
        # Deck order is hidden, so estimate the next draw from the available pile's mean.
        unseen = (
            player.villain_deck.draw_pile
            or player.villain_deck.discard_pile
        )
        if not unseen:
            return 0.0
        return sum(self._keep_value(card, player) for card in unseen) / len(unseen)


    # gets card cost, based on power cost, and effect while on the board
    def _effective_cost(self, player: Player, card: Card, location: Location | None) -> int:
        # Discounts apply where the mover is.
        reduction = 0
        if location is not None:
            reduction = sum(
                getattr(board_card, "cost_reduction", 0)
                for board_card in location.get_cards()
            )
        return max(0, card.cost - reduction)

    # ensures card is playable
    def _can_play_at(self, game_state: GameState, player: Player, card: Card, location: Location | None) -> bool:
        if not card.is_playable(game_state, player):
            return False
        if not self._safe_to_play(card, player):
            return False
        if not player.power.can_afford(self._effective_cost(player, card, location)):
            return False
        if card.attaches_to and not any(
            getattr(board_card, "type", "") == card.attaches_to
            for board_location in player.board.locations
            for board_card in board_location.get_cards()
        ):
            return False
        return True

    # checks to see if a card is moveable with move item/ally action
    def _movable_cards(self, player: Player) -> list[Card]:
        # Attached items move with their host, and heroes aren't valid move targets
        attached = {
            item
            for location in player.board.locations
            for host in location.get_cards()
            for item in getattr(host, "attached_items", [])
        }
        return [
            card
            for location in player.board.locations
            for card in location.get_cards()
            if isinstance(card, Card)
            and card not in attached and card.type != constants.HERO
        ]

    
    def _safe_to_play(self, card: Card, player: Player) -> bool:
        # Avoid starting card effects that currently have no legal resolution.
        if card.name == prince_john.INTIMIDATION:
            return _can_vanquish(player)
        if card.name == prince_john.IMPRISON:
            return any(
                location.name != prince_john.THE_JAIL
                and prince_john.THE_JAIL not in getattr(hero, "cannot_enter", [])
                for location in player.board.locations
                for hero in location.top_cards
                if getattr(hero, "type", "") == constants.HERO
            )
        if card.name == prince_john.SET_A_TRAP:
            return _can_vanquish(player)
        return True

    def _generic_card_value(self, card: Card) -> float:
        # Provide a usable estimate for cards without an explicit JSON weight.
        strength = getattr(card, "strength", 0) or 0
        if card.type == constants.ALLY:
            return 2.0 + strength * 0.6
        if card.type == constants.HERO:
            return 2.0 + strength * 0.5
        if card.type == constants.ITEM:
            return 3.0 + strength * 0.5
        if card.type == constants.EFFECT:
            return 3.0
        return 2.5

    def _choose_best(self, scored_options: list[tuple[float, T]]) -> T | None:
        if not scored_options:
            return None

        best_score = max(score for score, _ in scored_options)
        best_options = [
            option for score, option in scored_options if score == best_score
        ]
        # Randomize ties so repeated games don't always favor option order.
        return self._random.choice(best_options)
