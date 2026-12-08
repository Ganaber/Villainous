"""Villainous - playable window.

Wires the engine to the UI renderer: builds a live GameState, renders it through
the snapshot bridge every frame, and drives the turn with the keyboard.

    python main.py

Start menu
    1-3     pick a mode (Human vs Human, Human vs AI, AI vs AI)
            only Human vs Human is implemented; the AI modes are placeholders

Controls
    SPACE   advance the turn stage (start -> move -> actions -> draw -> end)
    1-9     choose a legal action (listed in the event log)
    R       restart
    ESC     quit

Sub-choices (which card, which location) are resolved by the installed Chooser.
This uses InteractiveChooser, so the player answers prompts with the keyboard.
"""
from __future__ import annotations

import pygame

from engine.game_state import GameState
from engine.player import Player
from engine.turn_state import TurnState
from engine.effects import common as effects
from engine.UI.chooser import InteractiveChooser
from engine.UI.render import Renderer, load_layout, scaled
from engine.UI.snapshot import build_snapshot
from engine.villains.prince_john.prince_john import PrinceJohn

WINDOW_SIZE = (1280, 800)
BACKGROUND_COLOR = (10, 11, 16)

# Game modes offered on the start menu. Only Human vs Human is implemented.
MODE_HUMAN_VS_HUMAN = "human_vs_human"
MODE_HUMAN_VS_AI = "human_vs_ai"
MODE_AI_VS_AI = "ai_vs_ai"

MENU_OPTIONS = [
    ("Human vs Human", MODE_HUMAN_VS_HUMAN),
    ("Human vs AI", MODE_HUMAN_VS_AI),
    ("AI vs AI", MODE_AI_VS_AI),
]


def make_player(username: str) -> Player:
    villain = PrinceJohn()
    return Player(username, villain, villain.get_villain_deck(), villain.get_fate_deck(), villain.get_board())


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

    location = player.board.location_at(action["location_index"])
    for board_action in location.available_actions():
        if board_action.name == action["label"]:
            board_action.do_action(game)
            game.log(f"{player.username} used {board_action.name}.")
            return


def offer_conditions(game: GameState, chooser) -> str | None:
    """Let opponents play a condition card (they react on someone else's turn).

    Conditions are not board actions, so they are offered here instead: after
    every action and turn change, each non-active player may play one. Returns a
    status message if a condition was played, else None.
    """
    current = game.get_current_player()
    for player in game.players:
        if player is current:
            continue
        options = game.playable_conditions(player)
        if not options:
            continue
        choice = chooser.choose(f"{player.username}: play a condition?", options + [None])
        if choice is None:
            continue
        try:
            effects.play_card(card=choice, player=player).execute(game)
            game.log(f"{player.username} played {choice.name}.")
            return f"{player.username} played {choice.name}."
        except Exception as exc:  # keep the window alive on a bad play
            return f"Error: {exc}"
    return None


def run_menu(screen: pygame.Surface, clock: pygame.time.Clock) -> str | None:
    """Start menu. Returns the chosen mode, or None to quit.

    Only Human vs Human is implemented; the AI modes show a notice and stay put.
    """
    title_font = pygame.font.SysFont("consolas", 56, bold=True)
    option_font = pygame.font.SysFont("consolas", 28)
    small_font = pygame.font.SysFont("consolas", 18)
    notice = ""

    while True:
        width, height = screen.get_size()
        screen.fill(BACKGROUND_COLOR)

        title = title_font.render("VILLAINOUS", True, (255, 198, 66))
        screen.blit(title, ((width - title.get_width()) // 2, height // 4))

        for i, (label, _mode) in enumerate(MENU_OPTIONS, start=1):
            text = option_font.render(f"{i}.  {label}", True, (240, 240, 248))
            screen.blit(text, ((width - text.get_width()) // 2, height // 2 + i * 44))

        if notice:
            note = small_font.render(notice, True, (230, 120, 120))
            screen.blit(note, ((width - note.get_width()) // 2, height - 90))

        footer = small_font.render("1-3 select   ESC quit", True, (150, 154, 168))
        screen.blit(footer, ((width - footer.get_width()) // 2, height - 50))
        pygame.display.flip()

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    return None
                if pygame.K_1 <= event.key <= pygame.K_3:
                    mode = MENU_OPTIONS[event.key - pygame.K_1][1]
                    if mode == MODE_HUMAN_VS_HUMAN:
                        return mode
                    notice = "AI opponents are not implemented yet."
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

    run_game(screen, clock)
    pygame.quit()


def run_game(screen: pygame.Surface, clock: pygame.time.Clock) -> None:
    renderer = Renderer(load_layout())
    game = new_game()

    def render_now() -> pygame.Surface:
        snapshot = build_snapshot(game)
        return scaled(renderer.render({"snapshot": snapshot}), screen.get_size())

    chooser = InteractiveChooser(screen, render_now)
    game.set_chooser(chooser)

    status = "SPACE to advance the turn."
    running = True
    while running:
        snapshot = build_snapshot(game)
        legal = snapshot["legal_actions"]

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    running = False
                elif event.key == pygame.K_r:
                    game = new_game()
                    game.set_chooser(chooser)
                    status = "New game."
                elif event.key == pygame.K_SPACE:
                    if game.is_over():
                        status = "Game over - press R to restart."
                    elif (game.turn_stage is TurnState.MOVING
                          and not game.get_current_player().has_moved):
                        status = "You must move first - pick a location (1-9)."
                    elif game.turn_stage is TurnState.ACTIONS:
                        # End the turn: draw, then pass to the next player.
                        # DRAWING_CARDS/END_OF_TURN stay in the machine for
                        # opponent conditions, but need no keypress here.
                        for _ in range(4):
                            if game.turn_stage is TurnState.START_OF_TURN or game.is_over():
                                break
                            game.advance_turn_stage()
                        status = f"{game.get_current_player().username}'s turn."
                        status = offer_conditions(game, chooser) or status
                    else:
                        stage = game.advance_turn_stage()
                        status = f"Stage: {stage.name}"
                elif pygame.K_1 <= event.key <= pygame.K_9:
                    index = event.key - pygame.K_1
                    if index < len(legal):
                        try:
                            perform_action(game, legal[index])
                            status = f"Did: {legal[index]['label']}"
                            status = offer_conditions(game, chooser) or status
                        except Exception as exc:  # keep the window alive on a bad action
                            status = f"Error: {exc}"
                        break  # the chooser consumed events; restart the loop
                    else:
                        status = "No action with that number."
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
        pygame.display.flip()
        clock.tick(30)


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