import random
import unittest

from engine.ai import ismcts
from engine.ai.ismcts import ISMCTSAI, _SamplingHeuristic, _position_value
from engine.ai.registry import available_ai_choices, ai_choice_label, make_ai
from engine.game_state import GameState
from engine.player import Player
from engine.villains.prince_john.prince_john import PrinceJohn


def make_player(name: str = "P") -> Player:
    villain = PrinceJohn()
    return Player(
        name,
        villain,
        villain.get_villain_deck(),
        villain.get_fate_deck(),
        villain.get_board(),
    )


def new_game() -> GameState:
    game = GameState([make_player("P1"), make_player("P2")])
    game.setup(starting_power=0)
    return game


# Tests pin their own search budget so they never depend on (or break when)
# the interactive defaults change. These values are the minimum that keeps the
# behavioural assertions (idle rate, Fate preference) passing; lowering them
# makes the search too noisy to be decisive.
TEST_ITERATIONS = 100
TEST_ROLLOUT_TURNS = 6


def test_ai(seed: int = 1, iterations: int = TEST_ITERATIONS, rollout_turns: int = TEST_ROLLOUT_TURNS):
    ai = make_ai("ismcts", seed=seed)
    ai.iterations = iterations
    ai.rollout_turns = rollout_turns
    ai.time_limit = None
    return ai


class ISMCTSTests(unittest.TestCase):
    def test_registry_exposes_ismcts_and_weighted_variants(self):
        choices = available_ai_choices()
        self.assertIn("ismcts", choices)
        self.assertIn("ismcts:default", choices)
        self.assertIn("ismcts:opponent_weights", choices)
        self.assertEqual(ai_choice_label("ismcts:opponent_weights"), "ismcts (opponent_weights)")

        ai = make_ai("ismcts:default", seed=1)
        self.assertIsInstance(ai, ISMCTSAI)

    def test_determinize_keeps_viewer_information(self):
        game = new_game()
        viewer = 0
        own_hand = [card.name for card in game.players[viewer].hand]
        opp_discard = [card.name for card in game.players[1].villain_deck.discard_pile]
        opp_hand_size = len(game.players[1].hand)

        ismcts.determinize(game, viewer, random.Random(7))

        self.assertEqual([card.name for card in game.players[viewer].hand], own_hand)
        self.assertEqual(
            [card.name for card in game.players[1].villain_deck.discard_pile],
            opp_discard,
        )
        self.assertEqual(len(game.players[1].hand), opp_hand_size)

    def test_determinize_preserves_total_cards(self):
        game = new_game()
        before = sum(len(ismcts._all_cards_of(p)) for p in game.players)
        ismcts.determinize(game, 0, random.Random(3))
        after = sum(len(ismcts._all_cards_of(p)) for p in game.players)
        self.assertEqual(before, after)

    def _all_dealt_ids(self, game):
        """Object ids of every card in every dealt zone (hand/draw/discard/board)."""
        ids = []
        for player in game.players:
            ids.extend(id(card) for card in player.hand)
            for deck in (player.villain_deck, player.fate_deck):
                ids.extend(id(card) for card in deck.draw_pile)
                ids.extend(id(card) for card in deck.discard_pile)
            for location in player.board.locations:
                for card in location.get_cards():
                    ids.append(id(card))
                    ids.extend(id(item) for item in getattr(card, "attached_items", []))
        return ids

    def test_determinize_never_duplicates_a_card_across_zones(self):
        for trial in range(50):
            game = new_game()
            ismcts.determinize(game, trial % 2, random.Random(trial))
            dealt = self._all_dealt_ids(game)
            self.assertEqual(len(dealt), len(set(dealt)), f"duplicate card at trial {trial}")

    def test_determinize_preserves_opponent_hand_size(self):
        for trial in range(30):
            game = new_game()
            opponent = game.players[1]
            hand_before = len(opponent.hand)
            hidden_before = hand_before + len(opponent.villain_deck.draw_pile)

            ismcts.determinize(game, 0, random.Random(trial))

            self.assertEqual(len(opponent.hand), hand_before)
            self.assertEqual(
                len(opponent.hand) + len(opponent.villain_deck.draw_pile),
                hidden_before,
            )

    def test_determinize_keeps_fate_card_in_opponent_hand_out_of_draw_pile(self):
        game = new_game()
        opponent = game.players[1]
        fate_card = next(
            card for card in game.players[0].fate_deck.draw_pile
            if card.deck_type == "FATE"
        )
        game.players[0].fate_deck.draw_pile.remove(fate_card)
        opponent.hand.append(fate_card)  # hypothetical: a fate card in a hand

        ismcts.determinize(game, 0, random.Random(11))

        self.assertIn(fate_card, opponent.hand)
        self.assertNotIn(fate_card, opponent.fate_deck.draw_pile)
        self.assertNotIn(fate_card, opponent.villain_deck.draw_pile)

    def test_position_value_rewards_winner_and_power_lead(self):
        game = new_game()
        scorer = _SamplingHeuristic(seed=1)

        game.players[0].power.set_resource(15)
        lead = _position_value(game, 0, scorer)
        behind = _position_value(game, 1, scorer)
        self.assertGreater(lead, behind)

        game.winner = 0
        self.assertEqual(_position_value(game, 0, scorer), 1.0)
        self.assertEqual(_position_value(game, 1, scorer), -1.0)

    def test_sampling_heuristic_only_picks_offered_options(self):
        ai = _SamplingHeuristic(seed=2, top_k=3)
        options = ["a", "b", "c", "d"]
        scored = [(4.0, "a"), (3.9, "b"), (0.1, "c"), (-5.0, "d")]

        picks = {ai._choose_best(scored) for _ in range(200)}
        self.assertTrue(picks.issubset(set(options)))
        self.assertNotIn("d", picks)  # far below the top-k cut

    def test_take_turn_runs_without_error(self):
        game = new_game()
        game.set_controller(game.players[0], test_ai(seed=1))
        game.set_controller(game.players[1], make_ai("heuristic", seed=1))

        for _ in range(2):
            game.get_current_player().controller.take_turn(game)

        self.assertGreaterEqual(game.turn_num, 3)

    def test_action_arms_apply_to_the_copy(self):
        """Regression: deepcopy gives the copy new Action objects, so arms must
        be resolved by slot, not identity, or every action silently no-ops."""
        from engine.turn_state import TurnState

        game = new_game()
        ai = test_ai(seed=1)
        game.set_controller(game.players[0], ai)
        game.set_controller(game.players[1], make_ai("heuristic", seed=2))

        game.turn_stage = TurnState.START_OF_TURN
        game.advance_turn_stage()  # -> MOVING
        player = game.get_current_player()
        player.move_mover(1)
        game.advance_turn_stage()  # -> ACTIONS

        location = player.current_location()
        gain = next(
            action for action in location.available_actions()
            if action.intent == "GAIN_POWER"
        )
        slot = location.available_actions().index(gain)

        sim = ai._copy(game)
        before = sim.get_current_player().power.amount
        sim.get_current_player().current_location().available_actions()[slot].do_action(sim)
        after = sim.get_current_player().power.amount

        self.assertGreater(after, before, "the action must actually change the copy")

    def test_ismcts_usually_acts_when_actions_are_available(self):
        """The AI should not idle when a real action is available."""
        game = new_game()
        game.set_controller(game.players[0], test_ai(seed=1))
        game.set_controller(game.players[1], test_ai(seed=51))

        idle = 0
        turns = 0
        for _ in range(20):
            if game.is_over():
                break
            player = game.get_current_player()
            controller = player.controller
            captured = {}
            original = controller.decide_actions

            def patched(self, gs, _orig=original, _cap=captured):
                current = gs.get_current_player()
                location = current.current_location()
                _cap["before"] = sum(
                    action.used_this_turn
                    for action in (location.available_actions() if location else [])
                )
                _orig(gs)
                location_after = current.current_location()
                _cap["after"] = sum(
                    action.used_this_turn
                    for action in (location_after.available_actions() if location_after else [])
                )

            import types
            controller.decide_actions = types.MethodType(patched, controller)
            controller.take_turn(game)
            turns += 1
            if captured.get("after", 0) == captured.get("before", 0):
                idle += 1

        self.assertGreater(turns, 0)
        self.assertLess(idle / turns, 0.5, f"idled on {idle}/{turns} turns")

    def test_ismcts_prefers_fate_when_available(self):
        """Fate slows the opponent, so it should usually be taken when offered."""
        import types

        fate_available = 0
        fate_chosen = 0
        for seed in (1, 2, 3):
            game = new_game()
            game.set_controller(game.players[0], test_ai(seed=seed))
            game.set_controller(game.players[1], test_ai(seed=seed + 100))
            for _ in range(25):
                if game.is_over():
                    break
                player = game.get_current_player()
                controller = player.controller
                captured = {}
                original = controller.decide_actions

                def patched(self, gs, _orig=original, _cap=captured):
                    current = gs.get_current_player()
                    location = current.current_location()
                    _cap["has_fate"] = any(
                        action.intent == "FATE" and not action.used_this_turn
                        for action in (location.available_actions() if location else [])
                    )
                    _orig(gs)
                    after = current.current_location()
                    _cap["fate_used"] = any(
                        action.intent == "FATE" and action.used_this_turn
                        for action in (after.available_actions() if after else [])
                    )

                controller.decide_actions = types.MethodType(patched, controller)
                controller.take_turn(game)
                if captured.get("has_fate"):
                    fate_available += 1
                    if captured.get("fate_used"):
                        fate_chosen += 1

        self.assertGreater(fate_available, 0, "no Fate opportunities in the sample")
        rate = fate_chosen / fate_available
        self.assertGreater(rate, 0.5, f"only fated {rate:.0%} of {fate_available} chances")


if __name__ == "__main__":
    unittest.main()