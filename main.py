"""Villainous - playable window.

Wires the engine to the UI renderer: builds a live GameState, renders it through
the snapshot bridge every frame, and drives the turn with the keyboard.

    python main.py

Start menu
    1-3     pick a mode (Human vs Human, Human vs AI, AI vs AI)
    0       training (closes the window and runs headless in the terminal)

Controls
    SPACE   advance the turn stage (start -> move -> actions -> draw -> end)
    1-9     choose a legal action (listed in the event log)
    R       restart
    ESC     quit

Sub-choices (which card, which location) are resolved by the installed Chooser.
Human players use InteractiveChooser; AI players use an AI from engine.ai.
"""
from __future__ import annotations

import json
from pathlib import Path
import textwrap

import pygame

from engine.ai.registry import ai_choice_label, available_ai_choices, make_ai
from engine.ai.match_logger import AIMatchLogger
from engine.ai.training import run_training
from engine.choices import ChoiceCancelled
from engine.game_state import GameState
from engine.player import Player
from engine.turn_state import TurnState
from engine.effects import common as effects
from engine.UI.chooser import InteractiveChooser
from engine.UI.render import Renderer, load_layout, scaled
from engine.UI.snapshot import build_snapshot
from engine.UI.state_input import game_from_snapshot
from engine.villains.prince_john.prince_john import PrinceJohn

WINDOW_SIZE = (1280, 800)
BACKGROUND_COLOR = (10, 11, 16)

# Game modes offered on the start menu.
MODE_HUMAN_VS_HUMAN = "human_vs_human"
MODE_HUMAN_VS_AI = "human_vs_ai"
MODE_AI_VS_AI = "ai_vs_ai"
MODE_TRAINING = "training"
MODE_LOG_PLAYBACK = "log_playback"

MENU_OPTIONS = [
    ("Human vs Human", MODE_HUMAN_VS_HUMAN),
    ("Human vs AI", MODE_HUMAN_VS_AI),
    ("AI vs AI", MODE_AI_VS_AI),
]


def make_player(username: str) -> Player:
    villain = PrinceJohn()
    return Player(username, villain, villain.get_villain_deck(), villain.get_fate_deck(), villain.get_board())


def set_ai_player_name(player: Player, ai) -> None:
    """Append the AI's display name (and weights file, if any) to the player."""
    player.username = f"{player.username} [{ai.name}]"
    weights_path = getattr(ai, "weights_path", None)
    if weights_path is not None:
        player.username += f" ({Path(weights_path).stem})"


def new_game() -> GameState:
    game = GameState([make_player("Player 1"), make_player("Player 2")])
    game.setup(starting_power=0)
    return game


def perform_action(game: GameState, action: dict) -> None:
    """Execute one legal action from the snapshot.

    Stage moves have ids like ``move:2``; board actions have ids like
    ``act:1:Play a Card``. Board actions run their effect, which asks the
    chooser for any sub-choices (which card, which location, ...).
    """
    player = game.get_current_player()

    if action["id"].startswith("move:"):
        player.move_mover(action["location_index"])
        game.log(f"{player.username} moved to {player.current_location().name}.")
        game.advance_turn_stage()  # MOVING -> ACTIONS, no extra keypress needed
        return

    if action["id"].startswith("global:"):
        effects.remove_removable_item(player).execute(game)
        game.log(f"{player.username} removed an item.")
        return

    location = player.board.location_at(action["location_index"])
    available = location.available_actions()
    index = action.get("action_index")
    if index is not None and 0 <= index < len(available):
        board_action = available[index]
        if board_action.do_action(game):
            game.log(f"{player.username} used {board_action.name}.")
        return


def offer_conditions(game: GameState, chooser, at_end: bool = False) -> str | None:
    """Backwards-compatible wrapper around ``GameState.offer_conditions``."""
    return game.offer_conditions(at_end=at_end)


def run_menu(screen: pygame.Surface, clock: pygame.time.Clock) -> str | None:
    """Start menu. Returns the chosen mode, or None to quit."""
    title_font = pygame.font.SysFont("consolas", 56, bold=True)
    option_font = pygame.font.SysFont("consolas", 28)
    small_font = pygame.font.SysFont("consolas", 18)
    notice = ""

    while True:
        width, height = screen.get_size()
        screen.fill(BACKGROUND_COLOR)
        playback_rect = pygame.Rect(
            width // 2 - 190,
            height // 2 + 5 * 44,
            380,
            44,
        )

        title = title_font.render("VILLAINOUS", True, (255, 198, 66))
        screen.blit(title, ((width - title.get_width()) // 2, height // 4))

        for i, (label, _mode) in enumerate(MENU_OPTIONS, start=1):
            text = option_font.render(f"{i}.  {label}", True, (240, 240, 248))
            screen.blit(text, ((width - text.get_width()) // 2, height // 2 + i * 44))

        training_text = option_font.render(
            "0.  Training",
            True,
            (240, 240, 248),
        )
        screen.blit(
            training_text,
            ((width - training_text.get_width()) // 2, height // 2 + 4 * 44),
        )
        pygame.draw.rect(screen, (28, 31, 43), playback_rect, border_radius=6)
        pygame.draw.rect(screen, (255, 198, 66), playback_rect, width=2, border_radius=6)
        playback_text = option_font.render("Play back a log", True, (240, 240, 248))
        screen.blit(playback_text, playback_text.get_rect(center=playback_rect.center))

        if notice:
            note = small_font.render(notice, True, (230, 120, 120))
            screen.blit(note, ((width - note.get_width()) // 2, height - 90))

        footer = small_font.render(
            "0 training   1-3 select   4 logs   ESC quit",
            True,
            (150, 154, 168),
        )
        screen.blit(footer, ((width - footer.get_width()) // 2, height - 28))
        pygame.display.flip()

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    return None
                if pygame.K_1 <= event.key <= pygame.K_3:
                    return MENU_OPTIONS[event.key - pygame.K_1][1]
                if event.key == pygame.K_0:
                    return MODE_TRAINING
                if event.key == pygame.K_4:
                    return MODE_LOG_PLAYBACK
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if playback_rect.collidepoint(event.pos):
                    return MODE_LOG_PLAYBACK
        clock.tick(30)


def _match_log_files(directory: Path) -> list[Path]:
    if not directory.exists():
        return []
    return sorted(
        (path for path in directory.iterdir() if path.is_file() and path.suffix.lower() == ".txt"),
        key=lambda path: path.name,
        reverse=True,
    )


def _fit_menu_label(label: str, font, max_width: int) -> str:
    if font.size(label)[0] <= max_width:
        return label
    while label and font.size(label + "...")[0] > max_width:
        label = label[:-1]
    return label.rstrip() + "..."


def _wrap_log_lines(lines: list[str], font, max_width: int) -> list[str]:
    columns = max(1, max_width // max(1, font.size("M")[0]))
    wrapped = []
    for line in lines:
        wrapped.extend(textwrap.wrap(line, width=columns) or [""])
    return wrapped


def _view_match_log(screen: pygame.Surface, clock: pygame.time.Clock, path: Path) -> bool:
    try:
        log_lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        return _show_log_error(screen, clock, f"Could not read {path.name}: {exc}")

    font = pygame.font.SysFont("consolas", 18)
    small_font = pygame.font.SysFont("consolas", 16)
    title_font = pygame.font.SysFont("consolas", 30, bold=True)
    page = 0
    while True:
        width, height = screen.get_size()
        line_height = 24
        page_size = max(1, (height - 190) // line_height)
        wrapped = _wrap_log_lines(log_lines, font, width - 48)
        page_count = max(1, (len(wrapped) + page_size - 1) // page_size)
        page = min(page, page_count - 1)

        screen.fill(BACKGROUND_COLOR)
        title = title_font.render(
            _fit_menu_label(path.name, title_font, width - 48),
            True,
            (255, 198, 66),
        )
        screen.blit(title, (24, 18))
        first_line = page * page_size
        visible_lines = wrapped[first_line:first_line + page_size]
        for row, line in enumerate(visible_lines):
            screen.blit(font.render(line, True, (230, 232, 240)), (24, 82 + row * line_height))

        back_rect = pygame.Rect(16, height - 58, 160, 40)
        previous_rect = pygame.Rect(width // 2 - 170, height - 58, 150, 40)
        next_rect = pygame.Rect(width // 2 + 20, height - 58, 150, 40)
        page_info = (
            f"Page {page + 1}/{page_count}  "
            f"Lines {first_line + 1}-{min(first_line + len(visible_lines), len(wrapped))}"
            f"/{len(wrapped)}"
        )
        info = small_font.render(page_info, True, (150, 154, 168))
        screen.blit(info, ((width - info.get_width()) // 2, height - 82))
        for rect, label, enabled in (
            (back_rect, "Back to logs", True),
            (previous_rect, "Previous", page > 0),
            (next_rect, "Next", page + 1 < page_count),
        ):
            pygame.draw.rect(screen, (28, 31, 43), rect, border_radius=5)
            pygame.draw.rect(
                screen,
                (255, 198, 66) if enabled else (70, 74, 92),
                rect,
                width=2,
                border_radius=5,
            )
            text = small_font.render(label, True, (240, 240, 248) if enabled else (120, 124, 138))
            screen.blit(text, text.get_rect(center=rect.center))
        pygame.display.flip()

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return False
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    return True
                if event.key in (pygame.K_LEFT, pygame.K_PAGEUP):
                    page = max(0, page - 1)
                elif event.key in (pygame.K_RIGHT, pygame.K_PAGEDOWN):
                    page = min(page_count - 1, page + 1)
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if back_rect.collidepoint(event.pos):
                    return True
                if previous_rect.collidepoint(event.pos):
                    page = max(0, page - 1)
                elif next_rect.collidepoint(event.pos):
                    page = min(page_count - 1, page + 1)
        clock.tick(30)


def _show_log_error(screen: pygame.Surface, clock: pygame.time.Clock, message: str) -> bool:
    font = pygame.font.SysFont("consolas", 20)
    while True:
        screen.fill(BACKGROUND_COLOR)
        error = font.render(message, True, (230, 120, 120))
        screen.blit(error, error.get_rect(center=(screen.get_width() // 2, screen.get_height() // 2)))
        hint = font.render("Press any key or click to return to the log list.", True, (180, 184, 198))
        screen.blit(hint, hint.get_rect(center=(screen.get_width() // 2, screen.get_height() // 2 + 36)))
        pygame.display.flip()
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return False
            if event.type in (pygame.KEYDOWN, pygame.MOUSEBUTTONDOWN):
                return True
        clock.tick(30)


def run_log_playback(
    screen: pygame.Surface,
    clock: pygame.time.Clock,
    directory: Path = Path("match_logs"),
) -> bool:
    """Browse and page through saved match logs; return False when quitting."""
    font = pygame.font.SysFont("consolas", 22)
    small_font = pygame.font.SysFont("consolas", 17)
    selected = 0
    while True:
        try:
            log_files = _match_log_files(directory)
        except OSError as exc:
            return _show_log_error(screen, clock, f"Could not list logs: {exc}")
        if log_files:
            selected = min(selected, len(log_files) - 1)

        width, height = screen.get_size()
        screen.fill(BACKGROUND_COLOR)
        title = pygame.font.SysFont("consolas", 42, bold=True).render(
            "PLAY BACK A LOG", True, (255, 198, 66),
        )
        screen.blit(title, title.get_rect(center=(width // 2, 70)))
        list_top = 124
        back_rect = pygame.Rect(16, height - 58, 160, 40)
        visible_count = max(1, (height - 220) // 48)
        scroll = min(max(0, selected - visible_count + 1), max(0, len(log_files) - visible_count))
        row_rects = []
        if log_files:
            for row, path in enumerate(log_files[scroll:scroll + visible_count]):
                index = scroll + row
                rect = pygame.Rect(width // 2 - 330, list_top + row * 48, 660, 40)
                row_rects.append((index, rect))
                active = index == selected
                pygame.draw.rect(screen, (28, 31, 43), rect, border_radius=5)
                pygame.draw.rect(
                    screen,
                    (255, 198, 66) if active else (70, 74, 92),
                    rect,
                    width=2,
                    border_radius=5,
                )
                label = font.render(_fit_menu_label(path.name, font, rect.width - 24), True, (240, 240, 248))
                screen.blit(label, (rect.x + 12, rect.centery - label.get_height() // 2))
            hint_text = f"{selected + 1}/{len(log_files)}   Enter or click to open   Up/Down to select"
        else:
            hint_text = f"No .txt logs found in {directory}"
            empty = font.render(hint_text, True, (180, 184, 198))
            screen.blit(empty, empty.get_rect(center=(width // 2, height // 2)))
            hint_text = "Esc or Back to return to the menu"
        hint = small_font.render(hint_text, True, (150, 154, 168))
        screen.blit(hint, hint.get_rect(center=(width // 2, height - 88)))
        pygame.draw.rect(screen, (28, 31, 43), back_rect, border_radius=5)
        pygame.draw.rect(screen, (255, 198, 66), back_rect, width=2, border_radius=5)
        back_label = small_font.render("Back to menu", True, (240, 240, 248))
        screen.blit(back_label, back_label.get_rect(center=back_rect.center))
        pygame.display.flip()

        selected_path = None
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return False
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    return True
                if log_files and event.key == pygame.K_UP:
                    selected = (selected - 1) % len(log_files)
                elif log_files and event.key == pygame.K_DOWN:
                    selected = (selected + 1) % len(log_files)
                elif log_files and event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    selected_path = log_files[selected]
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if back_rect.collidepoint(event.pos):
                    return True
                for index, rect in row_rects:
                    if rect.collidepoint(event.pos):
                        selected = index
                        selected_path = log_files[index]
                        break
        if selected_path is not None and not _view_match_log(screen, clock, selected_path):
            return False
        clock.tick(30)


def run_ai_selection(
    screen: pygame.Surface,
    clock: pygame.time.Clock,
    default_keys: tuple[str, str] = ("random_action", "random_action"),
    default_delay: float = 0.0,
    single: bool = False,
) -> tuple[str, str, float, bool] | None:
    """Select registry keys for the AI player(s).

    ``single`` shows one selector (Human vs AI: P2 is the AI); otherwise two
    (AI vs AI: P1 and P2).
    """
    ai_keys = available_ai_choices()
    selected = [list(ai_keys).index(key) if key in ai_keys else 0 for key in default_keys]
    open_dropdown: int | None = None
    turn_delay = default_delay
    enable_logging = False
    title_font = pygame.font.SysFont("consolas", 42, bold=True)
    label_font = pygame.font.SysFont("consolas", 24)
    option_font = pygame.font.SysFont("consolas", 20)

    while True:
        width, height = screen.get_size()
        screen.fill(BACKGROUND_COLOR)

        title = title_font.render(
            "HUMAN VS AI" if single else "AI VS AI",
            True,
            (255, 198, 66),
        )
        screen.blit(title, ((width - title.get_width()) // 2, 110))

        box_width = 320
        box_height = 48
        box_y = height // 2 - 90
        p1_rect = pygame.Rect((width // 2 - box_width - 25), box_y, box_width, box_height)
        p2_rect = pygame.Rect((width // 2 + 25), box_y, box_width, box_height)

        for player_index, rect in enumerate((p1_rect, p2_rect)):
            pygame.draw.rect(screen, (28, 31, 43), rect, border_radius=6)
            pygame.draw.rect(screen, (90, 95, 115), rect, width=2, border_radius=6)
            if single and player_index == 0:
                label = label_font.render("P1: Human", True, (240, 240, 248))
                screen.blit(label, (rect.x + 16, rect.y + 11))
                continue
            label = label_font.render(
                f"P{player_index + 1}: {ai_choice_label(ai_keys[selected[player_index]])}",
                True,
                (240, 240, 248),
            )
            screen.blit(label, (rect.x + 16, rect.y + 11))
            arrow = option_font.render("v", True, (150, 154, 168))
            screen.blit(arrow, (rect.right - 28, rect.y + 12))

            if open_dropdown == player_index:
                option_rects = []
                for option_index, ai_key in enumerate(ai_keys):
                    option_rect = pygame.Rect(
                        rect.x,
                        rect.bottom + option_index * box_height,
                        box_width,
                        box_height,
                    )
                    option_rects.append(option_rect)
                    pygame.draw.rect(screen, (28, 31, 43), option_rect)
                    pygame.draw.rect(
                        screen,
                        (255, 198, 66)
                        if option_index == selected[player_index]
                        else (90, 95, 115),
                        option_rect,
                        width=2,
                    )
                    option_text = option_font.render(
                        ai_choice_label(ai_key),
                        True,
                        (240, 240, 248),
                    )
                    screen.blit(option_text, (option_rect.x + 16, option_rect.y + 13))

        delay_rect = pygame.Rect(width // 2 - 170, box_y + 150, 340, 48)
        pygame.draw.rect(screen, (28, 31, 43), delay_rect, border_radius=6)
        pygame.draw.rect(screen, (90, 95, 115), delay_rect, width=2, border_radius=6)
        minus_rect = pygame.Rect(delay_rect.x + 8, delay_rect.y + 8, 32, 32)
        plus_rect = pygame.Rect(delay_rect.right - 40, delay_rect.y + 8, 32, 32)
        pygame.draw.rect(screen, (90, 95, 115), minus_rect, border_radius=4)
        pygame.draw.rect(screen, (90, 95, 115), plus_rect, border_radius=4)
        minus_text = option_font.render("-", True, (240, 240, 248))
        plus_text = option_font.render("+", True, (240, 240, 248))
        screen.blit(minus_text, (minus_rect.centerx - 5, minus_rect.centery - 12))
        screen.blit(plus_text, (plus_rect.centerx - 5, plus_rect.centery - 12))
        delay_text = label_font.render(
            f"Turn delay: {turn_delay:.1f}s",
            True,
            (240, 240, 248),
        )
        screen.blit(
            delay_text,
            (delay_rect.centerx - delay_text.get_width() // 2,
             delay_rect.centery - delay_text.get_height() // 2),
        )

        logging_rect = pygame.Rect(width // 2 - 170, box_y + 210, 340, 48)
        pygame.draw.rect(screen, (28, 31, 43), logging_rect, border_radius=6)
        pygame.draw.rect(screen, (90, 95, 115), logging_rect, width=2, border_radius=6)
        logging_checkbox = pygame.Rect(
            logging_rect.x + 12,
            logging_rect.y + 12,
            24,
            24,
        )
        pygame.draw.rect(
            screen,
            (255, 198, 66) if enable_logging else (28, 31, 43),
            logging_checkbox,
            border_radius=4,
        )
        pygame.draw.rect(
            screen,
            (255, 198, 66),
            logging_checkbox,
            width=2,
            border_radius=4,
        )
        logging_text = label_font.render(
            "Log match",
            True,
            (240, 240, 248),
        )
        screen.blit(
            logging_text,
            (logging_checkbox.right + 12,
             logging_rect.centery - logging_text.get_height() // 2),
        )

        footer = label_font.render(
            "ENTER start   ESC back",
            True,
            (150, 154, 168),
        )
        screen.blit(footer, ((width - footer.get_width()) // 2, height - 60))
        pygame.display.flip()

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    if open_dropdown is not None:
                        open_dropdown = None
                    else:
                        return None
                elif event.key == pygame.K_RETURN:
                    if open_dropdown is not None:
                        open_dropdown = None
                    else:
                        if single:
                            key = ai_keys[selected[1]]
                            return (key, key, turn_delay, enable_logging)
                        return (
                            ai_keys[selected[0]],
                            ai_keys[selected[1]],
                            turn_delay,
                            enable_logging,
                        )
                elif event.key == pygame.K_TAB:
                    if single:
                        open_dropdown = 1 if open_dropdown != 1 else None
                    else:
                        open_dropdown = 0 if open_dropdown != 0 else 1
                elif open_dropdown is not None and event.key in (
                    pygame.K_UP,
                    pygame.K_LEFT,
                ):
                    selected[open_dropdown] = (
                        selected[open_dropdown] - 1
                    ) % len(ai_keys)
                elif open_dropdown is not None and event.key in (
                    pygame.K_DOWN,
                    pygame.K_RIGHT,
                ):
                    selected[open_dropdown] = (
                        selected[open_dropdown] + 1
                    ) % len(ai_keys)
                elif event.key in (pygame.K_MINUS, pygame.K_KP_MINUS):
                    turn_delay = max(0.0, turn_delay - 0.5)
                elif event.key in (pygame.K_EQUALS, pygame.K_PLUS, pygame.K_KP_PLUS):
                    turn_delay = min(30.0, turn_delay + 0.5)
                elif event.key in (pygame.K_l, pygame.K_SPACE):
                    enable_logging = not enable_logging
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if p1_rect.collidepoint(event.pos) and not single:
                    open_dropdown = 0 if open_dropdown != 0 else None
                elif p2_rect.collidepoint(event.pos):
                    open_dropdown = 1 if open_dropdown != 1 else None
                elif minus_rect.collidepoint(event.pos):
                    turn_delay = max(0.0, turn_delay - 0.5)
                elif plus_rect.collidepoint(event.pos):
                    turn_delay = min(30.0, turn_delay + 0.5)
                elif logging_rect.collidepoint(event.pos):
                    enable_logging = not enable_logging
                elif open_dropdown is not None:
                    rect = p1_rect if open_dropdown == 0 else p2_rect
                    for option_index, _ai_key in enumerate(ai_keys):
                        option_rect = pygame.Rect(
                            rect.x,
                            rect.bottom + option_index * box_height,
                            box_width,
                            box_height,
                        )
                        if option_rect.collidepoint(event.pos):
                            selected[open_dropdown] = option_index
                            open_dropdown = None
                            break
        clock.tick(30)


def main() -> None:
    pygame.init()
    screen = pygame.display.set_mode(WINDOW_SIZE, pygame.RESIZABLE)
    pygame.display.set_caption("Villainous")
    clock = pygame.time.Clock()

    mode = run_menu(screen, clock)
    if mode is None:
        pygame.quit()
        return

    while mode == MODE_LOG_PLAYBACK:
        if not run_log_playback(screen, clock):
            pygame.quit()
            return
        mode = run_menu(screen, clock)
        if mode is None:
            pygame.quit()
            return

    if mode == MODE_TRAINING:
        # Training runs headless in the terminal; close the pygame window first.
        pygame.quit()
        report_path = run_training()
        if report_path is not None:
            print(f"Training complete. Report: {report_path}")
        return

    ai_selection = ("random_action", "random_action", 0.0, False)
    if mode == MODE_AI_VS_AI:
        ai_selection = run_ai_selection(screen, clock)
        if ai_selection is None:
            pygame.quit()
            return
    elif mode == MODE_HUMAN_VS_AI:
        ai_selection = run_ai_selection(screen, clock, single=True)
        if ai_selection is None:
            pygame.quit()
            return

    run_game(screen, clock, mode, ai_selection)
    pygame.quit()


def start_game(
    mode: str,
    chooser,
    ai_selection: tuple[str, str, float, bool] = (
        "random_action",
        "random_action",
        0.0,
        False,
    ),
) -> GameState:
    """Build a fresh game for ``mode`` and assign the AI controllers it needs.

    Used both for the initial game and for restarts, so pressing R replays the
    same mode (e.g. AI vs AI stays AI vs AI).
    """
    game = new_game()
    game.set_chooser(chooser)

    # Assign AI controllers per mode (player 1 is index 0, player 2 is index 1).
    if mode == MODE_AI_VS_AI:
        p1_ai = make_ai(ai_selection[0])
        p2_ai = make_ai(ai_selection[1])
        set_ai_player_name(game.players[0], p1_ai)
        set_ai_player_name(game.players[1], p2_ai)
        game.set_controller(game.players[0], p1_ai)
        game.set_controller(game.players[1], p2_ai)
    elif mode == MODE_HUMAN_VS_AI:
        ai = make_ai(ai_selection[1])
        set_ai_player_name(game.players[1], ai)
        game.set_controller(game.players[1], ai)
    return game


def run_game(
    screen: pygame.Surface,
    clock: pygame.time.Clock,
    mode: str,
    ai_selection: tuple[str, str, float, bool] = (
        "random_action",
        "random_action",
        0.0,
        False,
    ),
) -> None:
    renderer = Renderer(load_layout())

    def render_now() -> pygame.Surface:
        snapshot = build_snapshot(game)
        return scaled(renderer.render({"snapshot": snapshot}), screen.get_size())

    chooser = InteractiveChooser(screen, render_now)
    game = start_game(mode, chooser, ai_selection)
    logging_enabled = len(ai_selection) >= 4 and ai_selection[3]
    match_logger = AIMatchLogger(game) if logging_enabled else None
    match_logger_finished = False

    status = "SPACE to advance the turn."
    confirm_end = False  # SPACE must be pressed twice to end the turn
    last_ai_turn_ms = pygame.time.get_ticks()
    turn_delay_ms = int(ai_selection[2] * 1000)

    def input_state() -> None:
        nonlocal game, match_logger, match_logger_finished
        nonlocal confirm_end, last_ai_turn_ms, status
        source = _prompt_state_json(screen, clock, render_now)
        if source is None:
            return
        try:
            loaded_game = game_from_snapshot(json.loads(source), game)
        except (json.JSONDecodeError, ValueError) as exc:
            status = f"State input error: {exc}"
            game.log(status)
            return
        if match_logger is not None:
            match_logger.finish(game)
        game = loaded_game
        match_logger = AIMatchLogger(game) if logging_enabled else None
        match_logger_finished = False
        confirm_end = False
        last_ai_turn_ms = pygame.time.get_ticks()
        status = "Loaded input state."

    running = True
    while running:
        # If it's an AI's turn, let it play the whole turn, then continue.
        if game.players[game.current_player_index].controller is not None and not game.is_over():
            # Always pump events so R/ESC/QUIT work even with no turn delay.
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        running = False
                    elif event.key == pygame.K_r:
                        if match_logger is not None:
                            match_logger.finish(game)
                        game = start_game(mode, chooser, ai_selection)
                        if match_logger is not None:
                            match_logger = AIMatchLogger(game)
                        match_logger_finished = False
                        confirm_end = False
                        status = "New game."
                        last_ai_turn_ms = pygame.time.get_ticks()
                elif (event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
                      and _input_state_button_rect(screen.get_size()).collidepoint(event.pos)):
                    input_state()
            if not running:
                break

            now = pygame.time.get_ticks()
            if now - last_ai_turn_ms < turn_delay_ms:
                screen.blit(render_now(), (0, 0))
                _draw_status(screen, status, [])
                _draw_input_state_button(screen)
                pygame.display.flip()
                clock.tick(30)
                continue

            try:
                current_player = game.players[game.current_player_index]
                before = match_logger.snapshot(game, current_player) if match_logger else None
                before_event_count = len(game.event_log)
                current_player.controller.take_turn(game)
                if match_logger is not None:
                    match_logger.log_turn(
                        game,
                        current_player,
                        before,
                        before_event_count,
                    )
                if game.is_over() and match_logger is not None and not match_logger_finished:
                    match_logger.finish(game)
                    match_logger_finished = True
                status = f"{game.get_current_player().username}'s turn."
            except Exception as exc:
                status = f"AI error: {exc}"
                game.log(status)
            last_ai_turn_ms = pygame.time.get_ticks()
            continue

        snapshot = build_snapshot(game)
        legal = snapshot["legal_actions"]

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    running = False
                elif event.key == pygame.K_r:
                    if match_logger is not None:
                        match_logger.finish(game)
                    game = start_game(mode, chooser, ai_selection)
                    if match_logger is not None:
                        match_logger = AIMatchLogger(game)
                    match_logger_finished = False
                    confirm_end = False
                    status = "New game."
                elif event.key == pygame.K_SPACE:
                    if game.is_over():
                        status = "Game over - press R to restart."
                    elif (game.turn_stage is TurnState.MOVING
                          and not game.get_current_player().has_moved):
                        status = "You must move first - pick a location (1-9)."
                    elif game.turn_stage is TurnState.ACTIONS:
                        if not confirm_end:
                            confirm_end = True
                            status = "Press SPACE again to end your turn."
                        else:
                            # End the turn: draw, then pass to the next player.
                            # DRAWING_CARDS/END_OF_TURN stay in the machine for
                            # opponent conditions, but need no keypress here.
                            confirm_end = False
                            # End of this turn: opponents may react (trigger still valid).
                            status = offer_conditions(game, chooser, at_end=True) or status
                            for _ in range(4):
                                if game.turn_stage is TurnState.START_OF_TURN or game.is_over():
                                    break
                                game.advance_turn_stage()
                            status = f"{game.get_current_player().username}'s turn."
                            # Start of the new turn: opponents may react.
                            status = offer_conditions(game, chooser) or status
                    else:
                        stage = game.advance_turn_stage()
                        status = f"Stage: {stage.name}"
                elif pygame.K_1 <= event.key <= pygame.K_9:
                    index = event.key - pygame.K_1
                    if index < len(legal):
                        confirm_end = False  # taking an action cancels a pending end
                        try:
                            perform_action(game, legal[index])
                            status = f"Did: {legal[index]['label']}"
                            status = offer_conditions(game, chooser) or status
                        except ChoiceCancelled:
                            status = "Cancelled - the action is still available."
                        except Exception as exc:  # keep the window alive on a bad action
                            status = f"Error: {exc}"
                        break  # the chooser consumed events; restart the loop
                    else:
                        status = "No action with that number."
            elif (event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
                  and _input_state_button_rect(screen.get_size()).collidepoint(event.pos)):
                input_state()
                break
            elif event.type == pygame.VIDEORESIZE:
                screen = pygame.display.set_mode((event.w, event.h), pygame.RESIZABLE)
                chooser.screen = screen

            if chooser.quit:
                running = False
                break

        if not running:
            break

        screen.blit(render_now(), (0, 0))
        _draw_status(screen, status, legal)
        _draw_input_state_button(screen)
        pygame.display.flip()
        clock.tick(30)


def _input_state_button_rect(size: tuple[int, int]) -> pygame.Rect:
    width, height = size
    return pygame.Rect(10, max(10, height - 42), 132, 32)


def _draw_input_state_button(screen: pygame.Surface) -> None:
    rect = _input_state_button_rect(screen.get_size())
    pygame.draw.rect(screen, (28, 31, 43), rect, border_radius=5)
    pygame.draw.rect(screen, (255, 198, 66), rect, width=2, border_radius=5)
    label = pygame.font.SysFont("consolas", 16).render("Input State", True, (240, 240, 248))
    screen.blit(label, label.get_rect(center=rect.center))


def _read_clipboard_text() -> str:
    if not pygame.scrap.get_init():
        pygame.scrap.init()
    clipboard = pygame.scrap.get(pygame.SCRAP_TEXT)
    if not clipboard:
        return ""
    return clipboard.decode("utf-8-sig").rstrip("\x00")


def _prompt_state_json(screen, clock, render_now) -> str | None:
    """Collect JSON text; Ctrl+V pastes, Ctrl+Enter submits, and Escape cancels."""
    pygame.key.start_text_input()
    value = ""
    clipboard_notice = ""
    font = pygame.font.SysFont("consolas", 16)
    try:
        while True:
            width, height = screen.get_size()
            screen.blit(render_now(), (0, 0))
            shade = pygame.Surface((width, height), pygame.SRCALPHA)
            shade.fill((0, 0, 0, 190))
            screen.blit(shade, (0, 0))

            panel = pygame.Rect(40, 40, max(320, width - 80), max(240, height - 80))
            panel.clamp_ip(screen.get_rect())
            pygame.draw.rect(screen, (18, 20, 28), panel, border_radius=8)
            pygame.draw.rect(screen, (255, 198, 66), panel, width=2, border_radius=8)
            title = font.render("Input State JSON", True, (255, 198, 66))
            screen.blit(title, (panel.x + 16, panel.y + 12))
            help_text = font.render(
                "Ctrl+V paste a snapshot or fixture. Ctrl+Enter loads; Esc cancels.",
                True,
                (180, 184, 198),
            )
            screen.blit(help_text, (panel.x + 16, panel.y + 38))
            if clipboard_notice:
                notice = font.render(clipboard_notice, True, (230, 120, 120))
                screen.blit(notice, (panel.x + 16, panel.y + 58))

            area_y = panel.y + (88 if clipboard_notice else 68)
            area = pygame.Rect(panel.x + 14, area_y, panel.width - 28, panel.bottom - area_y - 14)
            pygame.draw.rect(screen, (10, 11, 16), area, border_radius=4)
            pygame.draw.rect(screen, (70, 74, 92), area, width=1, border_radius=4)
            columns = max(1, area.width // max(1, font.size("M")[0]))
            display_lines = []
            for line in value.splitlines() or [""]:
                display_lines.extend(textwrap.wrap(
                    line, width=columns, replace_whitespace=False, drop_whitespace=False,
                ) or [""])
            visible_count = max(1, (area.height - 12) // 20)
            for row, line in enumerate(display_lines[-visible_count:]):
                rendered = font.render(line, True, (240, 240, 248))
                screen.blit(rendered, (area.x + 8, area.y + 6 + row * 20))
            pygame.display.flip()

            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return None
                if event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        return None
                    if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                        if event.mod & pygame.KMOD_CTRL:
                            return value.strip() or None
                        value += "\n"
                    elif event.key == pygame.K_v and event.mod & pygame.KMOD_CTRL:
                        try:
                            value += _read_clipboard_text()
                            clipboard_notice = ""
                        except (pygame.error, UnicodeDecodeError) as exc:
                            clipboard_notice = f"Clipboard unavailable: {exc}"
                    elif event.key == pygame.K_BACKSPACE:
                        value = value[:-1]
                elif event.type == pygame.TEXTINPUT:
                    value += event.text
            clock.tick(30)
    finally:
        pygame.key.stop_text_input()


def _draw_status(screen, status: str, legal: list[dict]) -> None:
    """Status hint (top-right) and numbered legal actions (bottom-right).

    The layout has no spare room, so both are anchored to the right edge: the
    header text and the event log's "last event" line are left-aligned, leaving
    the right side clear. Each is drawn on an opaque panel so it stays readable.
    """
    font = pygame.font.SysFont("consolas", 15)
    width, height = screen.get_size()

    # Status hint, top-right (sits in the header's empty right half).
    hint = font.render(status, True, (235, 235, 245))
    screen.blit(hint, (width - hint.get_width() - 10, 8))

    if not legal:
        return

    # Legal actions, bottom-right, laid out in columns to stay short.
    labels = [f"{i}. {a['label']}" for i, a in enumerate(legal[:9], start=1)]
    columns = 3
    rows = -(-len(labels) // columns)  # ceil
    col_width = max(font.size(label)[0] for label in labels) + 16
    line_height = 16
    panel_w = col_width * columns + 12
    panel_h = line_height * rows + 12
    x = width - panel_w - 8
    y = height - panel_h - 8

    panel = pygame.Surface((panel_w, panel_h), pygame.SRCALPHA)
    panel.fill((10, 11, 16, 225))
    screen.blit(panel, (x, y))

    for i, label in enumerate(labels):
        column, row = divmod(i, rows)
        screen.blit(font.render(label, True, (235, 235, 245)),
                    (x + 8 + column * col_width, y + 6 + row * line_height))


if __name__ == "__main__":
    main()