import json
import unittest
from pathlib import Path

from engine.ai.heuristic import HeuristicAI
from engine.game_state import GameState
from engine.player import Player
from engine.turn_state import TurnState
from engine.UI.state_input import game_from_snapshot
from engine.UI.snapshot import build_snapshot
from engine.villains.prince_john.prince_john import PrinceJohn


FIXTURES_PATH = Path(__file__).parents[1] / "engine" / "UI" / "example_screenshots.json"


def new_game() -> GameState:
    players = []
    for index in range(2):
        villain = PrinceJohn()
        players.append(Player(
            f"Player {index + 1}",
            villain,
            villain.get_villain_deck(),
            villain.get_fate_deck(),
            villain.get_board(),
        ))
    game = GameState(players)
    game.setup()
    return game


class StateInputTests(unittest.TestCase):
    def setUp(self):
        self.fixtures = json.loads(FIXTURES_PATH.read_text(encoding="utf-8"))["examples"]

    def test_loads_fixture_snapshot_as_live_engine_state(self):
        game = game_from_snapshot(self.fixtures[0], new_game())

        self.assertEqual(game.turn_stage, TurnState.MOVING)
        self.assertEqual(game.current_player_index, 0)
        self.assertEqual(game.players[0].power.amount, 0)
        self.assertEqual(len(game.players[0].hand), 4)
        self.assertEqual(len(game.players[0].villain_deck), 26)
        self.assertEqual(game.players[0].current_location(), None)
        self.assertTrue(all(hasattr(card, "effects") for card in game.players[0].hand))

    def test_loads_action_state_and_recalculates_legal_actions(self):
        fixture = json.loads(json.dumps(self.fixtures[1]))
        fixture["snapshot"]["legal_actions"] = []
        game = game_from_snapshot(fixture, new_game())
        player = game.get_current_player()

        self.assertEqual(game.turn_stage, TurnState.ACTIONS)
        self.assertEqual(player.mover_location, 2)
        self.assertIsNotNone(player.current_location())
        self.assertTrue(player.board.locations[2].top_cards)
        self.assertTrue(build_snapshot(game)["legal_actions"])

    def test_ai_can_continue_from_an_imported_action_stage(self):
        template = new_game()
        template.players[1].controller = HeuristicAI(seed=1)
        game = game_from_snapshot(self.fixtures[1], template)

        game.get_current_player().controller.take_turn(game)

        self.assertEqual(game.turn_num, 10)

    def test_rejects_unknown_cards_without_mutating_template(self):
        template = new_game()
        state = json.loads(json.dumps(self.fixtures[0]))
        state["snapshot"]["players"][0]["hand"][0]["name"] = "Not a real card"

        with self.assertRaisesRegex(ValueError, "not available"):
            game_from_snapshot(state, template)

        self.assertEqual(len(template.players[0].hand), 4)


if __name__ == "__main__":
    unittest.main()
