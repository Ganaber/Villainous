import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame

import main


class LogPlaybackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pygame.init()
        cls.screen = pygame.display.set_mode((800, 600))
        cls.clock = pygame.time.Clock()

    @classmethod
    def tearDownClass(cls):
        pygame.quit()

    def setUp(self):
        pygame.event.clear()

    def test_menu_button_opens_log_playback(self):
        pygame.event.post(pygame.event.Event(
            pygame.MOUSEBUTTONDOWN,
            button=1,
            pos=(400, 300 + 5 * 44 + 22),
        ))

        self.assertEqual(
            main.run_menu(self.screen, self.clock),
            main.MODE_LOG_PLAYBACK,
        )

    def test_log_files_are_sorted_newest_first_and_ignore_other_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            (directory / "ai_match_20260101.txt").write_text("old", encoding="utf-8")
            (directory / "ai_match_20261201.txt").write_text("new", encoding="utf-8")
            (directory / "notes.md").write_text("ignore", encoding="utf-8")

            logs = main._match_log_files(directory)

        self.assertEqual(
            [path.name for path in logs],
            ["ai_match_20261201.txt", "ai_match_20260101.txt"],
        )

    def test_clicking_a_log_opens_that_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "ai_match_test.txt"
            log_path.write_text("Test match log\n", encoding="utf-8")
            pygame.event.post(pygame.event.Event(
                pygame.MOUSEBUTTONDOWN,
                button=1,
                pos=(400, 144),
            ))
            with patch.object(main, "_view_match_log", return_value=False) as viewer:
                self.assertFalse(main.run_log_playback(self.screen, self.clock, Path(temp_dir)))

        viewer.assert_called_once_with(self.screen, self.clock, log_path)

    def test_log_viewer_reads_a_saved_log_and_returns_to_list(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "ai_match_test.txt"
            log_path.write_text("AI vs AI Match Log\nTurn 1:\n  Example move\n", encoding="utf-8")
            pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE))

            self.assertTrue(main._view_match_log(self.screen, self.clock, log_path))


if __name__ == "__main__":
    unittest.main()
