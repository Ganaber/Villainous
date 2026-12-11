import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame

import main


FIXTURES_PATH = Path(__file__).parents[1] / "engine" / "UI" / "example_screenshots.json"


class StateInputClipboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pygame.init()
        cls.screen = pygame.display.set_mode((800, 600))
        cls.clock = pygame.time.Clock()

    @classmethod
    def tearDownClass(cls):
        pygame.quit()

    def test_ctrl_v_pastes_a_complete_fixture(self):
        fixture = json.loads(FIXTURES_PATH.read_text(encoding="utf-8"))["examples"][0]
        clipboard_text = json.dumps(fixture).encode("utf-8")
        pygame.event.clear()
        pygame.event.post(pygame.event.Event(
            pygame.KEYDOWN, key=pygame.K_v, mod=pygame.KMOD_CTRL,
        ))
        pygame.event.post(pygame.event.Event(
            pygame.KEYDOWN, key=pygame.K_RETURN, mod=pygame.KMOD_CTRL,
        ))

        with (
            patch.object(pygame.scrap, "get_init", return_value=True),
            patch.object(pygame.scrap, "get", return_value=clipboard_text),
        ):
            result = main._prompt_state_json(
                self.screen,
                self.clock,
                lambda: self.screen.copy(),
            )

        self.assertEqual(json.loads(result), fixture)


if __name__ == "__main__":
    unittest.main()
