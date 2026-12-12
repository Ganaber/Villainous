import tempfile
import unittest
from pathlib import Path

from engine.actions.common import gain_power, pending
from engine.ai.heuristic import (
    STALENESS_CAP,
    STALENESS_DISCARD_BONUS_CAP,
    HeuristicAI,
)
from engine.choices import ChoiceContext, ChoicePurpose
from engine.constants import DISCARD, GAIN_POWER, HERO, PLAY_CARD
from engine.game_state import GameState
from engine.player import Player
from engine.token import Token
from engine.turn_state import TurnState
from engine.villains.prince_john import const
from engine.villains.prince_john.prince_john import PrinceJohn
from main import MODE_AI_VS_AI, start_game
from engine.ai.training import (
    choose_updated_weight,
    flatten_fields,
    load_weights,
    perturb_weight,
    resolve_ai_choice,
    run_ai_vs_ai_test,
    run_heuristic_test,
    write_ai_vs_ai_report,
    write_heuristic_test_report,
)
from engine.ai.match_logger import AIMatchLogger


def make_player() -> Player:
    villain = PrinceJohn()
    return Player(
        "Test",
        villain,
        villain.get_villain_deck(),
        villain.get_fate_deck(),
        villain.get_board(),
    )


def find_card(player: Player, name: str):
    return next(
        card for card in player.villain_deck.get_all_cards()
        + player.fate_deck.get_all_cards()
        if card.name == name
    )


class HeuristicAITests(unittest.TestCase):
    def test_match_logger_writes_start_and_turn(self):
        player = make_player()
        other = make_player()
        other.username = "Player 2"
        game = GameState([player, other])
        game.setup(starting_power=0)

        with tempfile.TemporaryDirectory() as directory:
            logger = AIMatchLogger(game, Path(directory))
            before = logger.snapshot(game, player)
            player.gain_power(2)
            before_event_count = len(game.event_log)
            logger.log_turn(
                game,
                player,
                before,
                before_event_count,
            )
            logger.finish(game)
            report = logger.path.read_text(encoding="utf-8")

        self.assertIn("Start:", report)
        self.assertIn("Gained 2 Power", report)
        self.assertIn("End Power: 2", report)

    def test_ai_vs_ai_selection_preserves_separate_controllers(self):
        game = start_game(
            MODE_AI_VS_AI,
            chooser=None,
            ai_selection=("heuristic", "random_action", 1.5),
        )

        self.assertEqual(type(game.players[0].controller).__name__, "HeuristicAI")
        self.assertEqual(type(game.players[1].controller).__name__, "RandomActionAI")
        self.assertIn("[Heuristic AI]", game.players[0].username)
        self.assertIn("[Random Action AI]", game.players[1].username)

    def test_heuristic_vs_random_smoke_and_report(self):
        weights = load_weights()
        result = run_heuristic_test(
            weights,
            requested_matches=1,
            seed=1,
        )

        self.assertEqual(result.requested_matches, 1)
        self.assertEqual(
            result.heuristic_wins + result.random_wins + result.draws,
            2,
        )
        self.assertEqual(result.exceptions, 0)

        with tempfile.TemporaryDirectory() as directory:
            report = write_heuristic_test_report(
                weights,
                result,
                Path(directory),
            )
            report_text = report.read_text(encoding="utf-8")

        self.assertIn("Heuristic AI vs Random AI Test Report", report_text)
        self.assertIn("Heuristic win rate", report_text)
        self.assertIn("Random win rate", report_text)

    def test_training_helpers_flatten_weights_and_perturb(self):
        weights = load_weights()
        fields = flatten_fields(weights)

        self.assertGreater(len(fields), 20)
        self.assertEqual(perturb_weight(5.0, 1.2), 6.0)

    def test_resolve_ai_choice_accepts_registry_and_opponent_names(self):
        self.assertEqual(resolve_ai_choice("heuristic"), "heuristic")
        self.assertEqual(resolve_ai_choice("ISMCTS"), "ismcts")
        self.assertEqual(resolve_ai_choice("random"), "random_action")
        self.assertEqual(resolve_ai_choice(""), "heuristic")
        self.assertEqual(
            resolve_ai_choice("opponent_weights"),
            "heuristic:opponent_weights",
        )
        self.assertEqual(
            resolve_ai_choice("ismcts:opponent_weights"),
            "ismcts:opponent_weights",
        )
        self.assertIsNone(resolve_ai_choice("not_an_ai"))
        self.assertIsNone(resolve_ai_choice("heuristic:missing_weights"))

    def test_ai_vs_ai_test_runs_any_pairing_and_reports(self):
        result = run_ai_vs_ai_test(
            "random_action",
            "random_action",
            requested_matches=1,
            seed=1,
        )

        self.assertEqual(result.requested_matches, 1)
        self.assertEqual(
            result.ai_a_wins + result.ai_b_wins + result.draws,
            2,
        )
        self.assertEqual(result.exceptions, 0)

        with tempfile.TemporaryDirectory() as directory:
            report = write_ai_vs_ai_report(result, Path(directory))
            report_text = report.read_text(encoding="utf-8")

        self.assertIn("AI vs AI Test Report", report_text)
        self.assertIn("random_action win rate", report_text)
        self.assertEqual(perturb_weight(5.0, 0.8), 4.0)
        self.assertEqual(perturb_weight(0.0, 1.2), 0.0)

    def test_training_decision_increases_or_decreases_weight(self):
        self.assertEqual(
            choose_updated_weight(
                5.0,
                champion_high_wins=2,
                champion_low_wins=2,
                variant_high_wins=8,
                variant_low_wins=8,
            ),
            6.0,
        )
        self.assertEqual(
            choose_updated_weight(
                5.0,
                champion_high_wins=8,
                champion_low_wins=8,
                variant_high_wins=2,
                variant_low_wins=2,
            ),
            4.0,
        )

    def test_play_choice_prefers_higher_value_card(self):
        player = make_player()
        ai = HeuristicAI(seed=1)
        greed = find_card(player, const.GREED)
        trigger = find_card(player, const.TRIGGER)

        chosen = ai.choose(
            "Choose a card to play",
            [trigger, greed],
            context=ChoiceContext(ChoicePurpose.PLAY_CARD, player=player),
        )

        self.assertIs(chosen, greed)

    def test_taxes_bonus_increases_with_every_hero(self):
        player = make_player()
        ai = HeuristicAI(seed=1)
        taxes = find_card(player, const.BEAUTIFUL_LOVELY_TAXES)
        hero_names = [
            const.ALAN_A_DALE,
            const.FRIAR_TUCK,
            const.KING_RICHARD,
            const.LADY_KLUCK,
        ]
        context = ChoiceContext(ChoicePurpose.PLAY_CARD, player=player)

        no_heroes = ai.card_value(
            taxes, context, effective_cost=taxes.cost
        )
        self.assertEqual(no_heroes, ai.villain_card_values[taxes.name])

        for name in hero_names:
            hero = find_card(player, name)
            player.board.locations[0].add(hero, top=True)

        with_heroes = ai.card_value(
            taxes, context, effective_cost=taxes.cost
        )
        self.assertEqual(
            with_heroes,
            ai.villain_card_values[taxes.name]
            + ai._gain_power_value(player, len(hero_names)),
        )

    def test_golden_arrow_prefers_ally_with_bow_and_arrows(self):
        player = make_player()
        ai = HeuristicAI(seed=1)
        golden_arrow = find_card(player, const.GOLDEN_ARROW)
        bow = find_card(player, const.BOW_AND_ARROWS)
        rhino_guards = find_card(player, const.RHINO_GUARDS)
        wolf_archers = find_card(player, const.WOLF_ARCHERS)
        rhino_guards.attached_items.append(bow)

        chosen = ai.choose(
            "Attach item",
            [rhino_guards, wolf_archers],
            context=ChoiceContext(
                ChoicePurpose.ATTACH_CARD_HOST,
                player=player,
                card=golden_arrow,
            ),
        )

        self.assertIs(chosen, rhino_guards)

    def test_stolen_power_prefers_strong_low_fate_hero(self):
        player = make_player()
        ai = HeuristicAI(seed=1)
        alan = find_card(player, const.ALAN_A_DALE)
        king_richard = find_card(player, const.KING_RICHARD)
        alan.stored_power = 3
        king_richard.stored_power = 0

        chosen = ai.choose(
            "Attach stolen Power",
            [alan, king_richard],
            context=ChoiceContext(
                ChoicePurpose.STOLEN_POWER_HERO,
                player=player,
            ),
        )

        self.assertIs(chosen, king_richard)

    def test_stolen_power_amount_always_uses_maximum(self):
        ai = HeuristicAI(seed=1)
        chosen = ai.choose(
            "How much Power",
            [0, 1, 2, 3, 4],
            context=ChoiceContext(
                ChoicePurpose.STOLEN_POWER_AMOUNT,
                player=None,
            ),
        )
        self.assertEqual(chosen, 4)

    def test_remove_removable_item_prefers_high_fate_hero(self):
        player = make_player()
        ai = HeuristicAI(seed=1)
        clever = find_card(player, const.CLEVER_DISGUISE)
        alan = find_card(player, const.ALAN_A_DALE)
        king_richard = find_card(player, const.KING_RICHARD)
        alan.attached_items.append(clever)
        player.power.set_resource(10)
        player.board.locations[0].add(alan, top=True)
        player.board.locations[1].add(king_richard, top=True)

        chosen = ai.choose(
            "Remove which item?",
            [clever],
            context=ChoiceContext(
                ChoicePurpose.REMOVE_REMOVABLE_ITEM,
                player=player,
            ),
        )
        self.assertIs(chosen, clever)

    def test_sheriff_moves_toward_location_with_a_hero(self):
        player = make_player()
        ai = HeuristicAI(seed=1)
        sheriff = find_card(player, const.SHERIFF_OF_NOTTINGHAM)
        hero = find_card(player, const.KING_RICHARD)
        player.board.locations[2].add(hero, top=True)
        locations = [
            player.board.locations[0],
            player.board.locations[2],
        ]

        chosen = ai.choose(
            "Move Sheriff",
            locations,
            context=ChoiceContext(
                ChoicePurpose.MOVE_CARD_DESTINATION,
                player=player,
                card=sheriff,
            ),
        )
        self.assertIs(chosen, player.board.locations[2])

    def test_hero_location_penalizes_warrant(self):
        player = make_player()
        ai = HeuristicAI(seed=1)
        hero = find_card(player, const.KING_RICHARD)
        warrant = find_card(player, const.WARRANT)
        warrant_location = player.board.locations[0]
        warrant_location.add(warrant, top=False)

        score_with_warrant = ai._score_hero_location(
            player,
            warrant_location,
            hero,
        )
        score_without_warrant = ai._score_hero_location(
            player,
            player.board.locations[1],
            hero,
        )

        self.assertLess(score_with_warrant, score_without_warrant)

    def test_hero_location_prefers_uncovered_actions_and_lower_threat(self):
        player = make_player()
        ai = HeuristicAI(seed=1)
        hero = find_card(player, const.KING_RICHARD)
        rhino_guards = find_card(player, const.RHINO_GUARDS)

        covered_location = player.board.locations[0]
        covered_location.add(
            find_card(player, const.ALAN_A_DALE),
            top=True,
        )
        player.board.locations[1].add(rhino_guards, top=False)

        chosen = ai.choose(
            "Choose where to play the hero",
            player.board.locations,
            context=ChoiceContext(
                ChoicePurpose.PLAY_HERO_LOCATION,
                player=player,
                target_player=player,
                card=hero,
            ),
        )

        self.assertIsNot(chosen, covered_location)

    def test_imprison_bonus_prefers_isolated_heroes(self):
        player = make_player()
        ai = HeuristicAI(seed=1)
        imprison = find_card(player, const.IMPRISON)
        alan = find_card(player, const.ALAN_A_DALE)
        friar = find_card(player, const.FRIAR_TUCK)
        context = ChoiceContext(ChoicePurpose.PLAY_CARD, player=player)

        player.board.locations[0].add(alan, top=True)
        isolated_value = ai.card_value(
            imprison, context, effective_cost=imprison.cost
        )

        player.board.locations[0].add(friar, top=True)
        crowded_value = ai.card_value(
            imprison, context, effective_cost=imprison.cost
        )

        base_value = ai.villain_card_values[imprison.name]
        cost_penalty = imprison.cost * ai.tuning["card_cost_penalty"]
        isolated_bonus = isolated_value - base_value + cost_penalty
        crowded_bonus = crowded_value - base_value + cost_penalty

        self.assertGreater(isolated_value, crowded_value)
        self.assertEqual(
            isolated_bonus,
            ai.tuning["imprison_location_bonus"],
        )
        self.assertEqual(
            crowded_bonus,
            ai.tuning["imprison_location_bonus"] / 2,
        )

    def test_discard_choice_discards_low_value_card(self):
        player = make_player()
        ai = HeuristicAI(seed=1)
        greed = find_card(player, const.GREED)
        trigger = find_card(player, const.TRIGGER)

        chosen = ai.choose_many(
            "Discard a card",
            [greed, trigger],
            min_count=1,
            max_count=1,
            context=ChoiceContext(ChoicePurpose.DISCARD_CARDS, player=player),
        )

        self.assertEqual(chosen, [trigger])

    def test_vanquish_choice_selects_enough_strength(self):
        player = make_player()
        ai = HeuristicAI(seed=1)
        hero = find_card(player, const.KING_RICHARD)
        rhino_guards = find_card(player, const.RHINO_GUARDS)
        wolf_archers = find_card(player, const.WOLF_ARCHERS)
        player.board.locations[0].add(hero, top=True)
        player.board.locations[0].add(rhino_guards, top=False)
        player.board.locations[1].add(wolf_archers, top=False)

        chosen = ai.choose_many(
            "Choose allies to vanquish with",
            [rhino_guards, wolf_archers],
            min_count=1,
            context=ChoiceContext(
                ChoicePurpose.VANQUISH_ALLIES,
                player=player,
                card=hero,
                required_strength=hero.strength or 0,
            ),
        )

        self.assertGreaterEqual(
            sum(ally.strength or 0 for ally in chosen),
            hero.strength or 0,
        )

    def test_vanquish_prefers_strength_fit_before_ally_utility(self):
        player = make_player()
        ai = HeuristicAI(seed=1)
        hero = find_card(player, const.KING_RICHARD)
        hero.strength = 5
        sheriff = find_card(player, const.SHERIFF_OF_NOTTINGHAM)
        sir_hiss = find_card(player, const.SIR_HISS)
        rhino_guards = find_card(player, const.RHINO_GUARDS)
        sheriff.strength = 3
        sir_hiss.strength = 2
        rhino_guards.strength = 6

        chosen = ai.choose_many(
            "Choose allies to vanquish with",
            [sheriff, sir_hiss, rhino_guards],
            min_count=1,
            context=ChoiceContext(
                ChoicePurpose.VANQUISH_ALLIES,
                player=player,
                card=hero,
                required_strength=5,
            ),
        )

        self.assertCountEqual(chosen, [sheriff, sir_hiss])

    def test_vanquish_preserves_sheriff_and_sir_hiss_when_strength_ties(self):
        player = make_player()
        ai = HeuristicAI(seed=1)
        hero = find_card(player, const.KING_RICHARD)
        hero.strength = 5
        sheriff = find_card(player, const.SHERIFF_OF_NOTTINGHAM)
        sir_hiss = find_card(player, const.SIR_HISS)
        rhino_guards = find_card(player, const.RHINO_GUARDS)
        wolf_archers = find_card(player, const.WOLF_ARCHERS)
        sheriff.strength = 3
        sir_hiss.strength = 2
        rhino_guards.strength = 3
        wolf_archers.strength = 2

        chosen = ai.choose_many(
            "Choose allies to vanquish with",
            [sheriff, sir_hiss, rhino_guards, wolf_archers],
            min_count=1,
            context=ChoiceContext(
                ChoicePurpose.VANQUISH_ALLIES,
                player=player,
                card=hero,
                required_strength=5,
            ),
        )

        self.assertCountEqual(chosen, [rhino_guards, wolf_archers])

    def test_vanquish_prefers_golden_arrow_and_bow_protected_allies(self):
        player = make_player()
        ai = HeuristicAI(seed=1)
        hero = find_card(player, const.KING_RICHARD)
        hero.strength = 4
        sheriff = find_card(player, const.SHERIFF_OF_NOTTINGHAM)
        bow = find_card(player, const.BOW_AND_ARROWS)
        rhino_guards = find_card(player, const.RHINO_GUARDS)
        golden_arrow = find_card(player, const.GOLDEN_ARROW)
        sheriff.strength = 3
        rhino_guards.strength = 4
        sheriff.attached_items.append(bow)
        rhino_guards.attached_items.append(golden_arrow)

        chosen = ai.choose_many(
            "Choose allies to vanquish with",
            [sheriff, rhino_guards],
            min_count=1,
            context=ChoiceContext(
                ChoicePurpose.VANQUISH_ALLIES,
                player=player,
                card=hero,
                required_strength=4,
            ),
        )

        self.assertEqual(chosen, [rhino_guards])

        rhino_guards.attached_items.remove(golden_arrow)
        chosen = ai.choose_many(
            "Choose allies to vanquish with",
            [sheriff, rhino_guards],
            min_count=1,
            context=ChoiceContext(
                ChoicePurpose.VANQUISH_ALLIES,
                player=player,
                card=hero,
                required_strength=4,
            ),
        )
        self.assertEqual(chosen, [sheriff])

    def test_play_action_avoids_intimidation_without_a_vanquishable_hero(self):
        player = make_player()
        player.power.set_resource(20)
        player.hand = [find_card(player, const.INTIMIDATION)]
        game_state = GameState([player])
        action = pending("Play a Card", PLAY_CARD)
        ai = HeuristicAI(seed=1)

        self.assertLess(ai.score_action(game_state, action), 0)

    def test_play_card_value_uses_current_location_cost_reduction(self):
        player = make_player()
        ai = HeuristicAI(seed=1)
        rhino_guards = find_card(player, const.RHINO_GUARDS)
        modifier = find_card(player, const.WARRANT)
        modifier.cost_reduction = 1
        player.mover_location = 0
        player.board.locations[0].add(modifier, top=False)
        context = ChoiceContext(ChoicePurpose.PLAY_CARD, player=player)

        base_value = ai.card_value(
            rhino_guards, context, effective_cost=rhino_guards.cost
        )
        reduced_value = ai.card_value(rhino_guards, context)

        self.assertAlmostEqual(reduced_value, base_value + 0.75)

    def test_friar_tuck_bonus_uses_most_warrants_at_one_location(self):
        player = make_player()
        ai = HeuristicAI(seed=1)
        friar = find_card(player, const.FRIAR_TUCK)
        warrants = [
            card for card in player.villain_deck.get_all_cards()
            if card.name == const.WARRANT
        ]
        context = ChoiceContext(
            ChoicePurpose.FATE_CARD,
            target_player=player,
        )

        base_value = ai.card_value(friar, context)
        player.board.locations[0].add(warrants[0], top=False)
        player.board.locations[0].add(warrants[1], top=False)
        player.board.locations[1].add(warrants[2], top=False)
        with_warrants = ai.card_value(friar, context)

        self.assertAlmostEqual(
            with_warrants,
            base_value + 2 * ai.tuning["friar_tuck_warrant_bonus"],
        )

    def test_warrant_bonus_scales_with_heroes_left_in_both_piles(self):
        player = make_player()
        ai = HeuristicAI(seed=1)
        warrant = find_card(player, const.WARRANT)
        context = ChoiceContext(ChoicePurpose.PLAY_CARD, player=player)
        base_context = ChoiceContext(ChoicePurpose.PLAY_CARD)
        base_value = ai.card_value(
            warrant, base_context, effective_cost=warrant.cost
        )
        heroes = [
            card for card in player.fate_deck.get_all_cards()
            if card.type == HERO
        ]
        self.assertEqual(len(heroes), 9)
        self.assertAlmostEqual(
            ai.card_value(warrant, context, effective_cost=warrant.cost),
            base_value + 1.0,
        )

        remaining_hero = heroes[0]
        for hero in heroes[1:]:
            player.fate_deck.delete(hero)
        player.fate_deck.delete(remaining_hero)
        player.fate_deck.discard(remaining_hero)
        self.assertAlmostEqual(
            ai.card_value(warrant, context, effective_cost=warrant.cost),
            base_value + 1 / 9,
        )

        player.fate_deck.delete(remaining_hero)
        self.assertAlmostEqual(
            ai.card_value(warrant, context, effective_cost=warrant.cost),
            base_value,
        )

    def test_robin_hood_reduces_power_gain_not_card_cost(self):
        player = make_player()
        robin_hood = find_card(player, const.ROBIN_HOOD)
        self.assertEqual(robin_hood.power_gain_reduction, 1)
        self.assertFalse(hasattr(robin_hood, "cost_increase"))
        player.board.locations[0].add(robin_hood, top=True)
        game_state = GameState([player])

        gain_power(3).do_action(game_state)

        self.assertEqual(player.power.amount, 2)

    def test_board_token_does_not_break_action_or_movable_card_scoring(self):
        player = make_player()
        player.board.locations[0].add(Token("test marker"), top=False)
        game_state = GameState([player])
        ai = HeuristicAI(seed=1)
        action = gain_power(2)

        self.assertGreaterEqual(ai.score_action(game_state, action), 0)
        self.assertEqual(ai._movable_cards(player), [])

    def test_weights_can_be_updated_and_saved_for_training(self):
        ai = HeuristicAI(seed=1)
        ai.action_values[GAIN_POWER] = 3.25
        ai.tuning["card_cost_penalty"] = 1.25

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trained_weights.json"
            ai.save_weights(path)
            reloaded = HeuristicAI(weights_path=path)

        self.assertEqual(reloaded.action_values[GAIN_POWER], 3.25)
        self.assertEqual(
            reloaded.villain_card_values[const.GREED],
            ai.villain_card_values[const.GREED],
        )
        self.assertEqual(reloaded.tuning["card_cost_penalty"], 1.25)

    def test_hand_cards_age_at_start_of_turn(self):
        player = make_player()
        other = make_player()
        other.username = "Player 2"
        game = GameState([player, other])
        game.setup(starting_power=0)

        self.assertTrue(all(card.turns_in_hand == 0 for card in player.hand))

        game.turn_stage = TurnState.BEFORE_GAME
        game.advance_turn_stage()  # -> P1 START_OF_TURN

        self.assertTrue(all(card.turns_in_hand == 1 for card in player.hand))

    def test_drawn_cards_reset_staleness(self):
        player = make_player()
        player.setup(starting_power=0)
        for card in player.hand:
            card.turns_in_hand = 9

        player.hand.clear()
        drawn = player.draw_cards(2)

        self.assertTrue(all(card.turns_in_hand == 0 for card in drawn))

    def test_staleness_discount_grows_then_caps(self):
        ai = HeuristicAI(seed=1)
        card = find_card(make_player(), const.GREED)

        card.turns_in_hand = 0
        fresh = ai._staleness_discount(card, 10.0)
        card.turns_in_hand = 5
        aged = ai._staleness_discount(card, 10.0)
        card.turns_in_hand = 100
        ancient = ai._staleness_discount(card, 10.0)

        self.assertEqual(fresh, 0.0)
        self.assertGreater(aged, fresh)
        self.assertLessEqual(ancient, 10.0 * STALENESS_CAP)

    def test_stale_high_value_card_is_discarded_over_fresh_low_value(self):
        player = make_player()
        player.setup(starting_power=0)
        ai = HeuristicAI(seed=1)
        greed = find_card(player, const.GREED)
        cowardice = find_card(player, const.COWARDICE)

        # Fresh: the cheaper card is discarded.
        greed.turns_in_hand = 0
        cowardice.turns_in_hand = 0
        chosen = ai._choose_discards([greed, cowardice], 1, 1, player)
        self.assertEqual(chosen, [cowardice])

        # Greed held long enough: it becomes the discard instead.
        greed.turns_in_hand = 20
        chosen = ai._choose_discards([greed, cowardice], 1, 1, player)
        self.assertEqual(chosen, [greed])

    def test_unplayable_hand_is_always_discarded(self):
        """Regression: a hand of unplayable condition cards must be cycled.

        Greed/Cowardice only play on an opponent's turn, so a hand of them can
        never be played. The old code compared the RAW keep value against the
        expected draw value, so Greed (value ~56) always looked worth keeping and
        nothing was discarded. Both players then moved forever with a frozen
        hand and the game never ended.
        """
        player = make_player()
        player.setup(starting_power=0)
        other = make_player()
        other.username = "Player 2"

        # Grab the cards BEFORE GameState.setup deals them into hands.
        hand = [
            find_card(player, const.GREED),
            find_card(player, const.COWARDICE),
        ]

        game = GameState([player, other])
        game.setup(starting_power=0)
        ai = HeuristicAI(seed=1)

        for card in hand:
            card.turns_in_hand = 200

        # None of these can be played on the owner's own turn.
        for card in hand:
            self.assertFalse(
                ai._can_play_at(game, player, card, player.current_location())
            )

        chosen = ai._choose_discards(hand, 0, None, player, game)
        self.assertEqual(
            len(chosen), len(hand),
            "every unplayable card should be discarded so the hand can cycle",
        )

    def test_discard_action_score_rises_with_staleness_but_caps(self):
        player = make_player()
        player.setup(starting_power=0)
        other = make_player()
        other.username = "Player 2"
        game = GameState([player, other])
        game.setup(starting_power=0)
        ai = HeuristicAI(seed=1)
        discard = pending("Discard a Card", DISCARD)

        for card in player.hand:
            card.turns_in_hand = 0
        fresh = ai.score_action(game, discard)

        for card in player.hand:
            card.turns_in_hand = 5
        aged = ai.score_action(game, discard)

        for card in player.hand:
            card.turns_in_hand = 100
        ancient = ai.score_action(game, discard)

        self.assertGreater(aged, fresh)
        self.assertLessEqual(ancient - fresh, STALENESS_DISCARD_BONUS_CAP + 1e-9)
        # A nudge, not a takeover: the bonus stays a small fraction of the score.
        self.assertLess(ancient - fresh, fresh * 0.25)


if __name__ == "__main__":
    unittest.main()
