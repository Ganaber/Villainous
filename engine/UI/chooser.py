"""Interactive chooser: a human answers the engine's choices.

Implements the ``Chooser`` protocol from ``engine.choices`` by drawing a prompt
over the current frame and reading the keyboard. The engine calls ``choose`` /
``choose_many`` / ``confirm`` mid-effect and blocks here until the player picks.

    chooser = InteractiveChooser(screen, redraw)
    game.set_chooser(chooser)

``redraw`` is a zero-arg callable returning the current frame surface, so the
board stays visible behind the prompt.
"""
from __future__ import annotations

from typing import Callable, Sequence

import pygame

from engine.choices import ChoiceCancelled, ChoiceContext, ChoiceError
from engine.UI import assets

PANEL_BG = (18, 20, 28, 240)
BORDER = (255, 198, 66)
INK = (240, 240, 248)
DIM = (150, 154, 168)
HIGHLIGHT = (255, 198, 66)

CARD_ASPECT = 1000 / 1413


def _is_card(option) -> bool:
    return hasattr(option, "name") and hasattr(option, "type")


def _label(option) -> str:
    """A short human label for any option the engine might offer."""
    if option is None:
        return "Skip"
    if isinstance(option, bool):
        return "Yes" if option else "No"
    name = getattr(option, "name", None)
    if name:
        cost = getattr(option, "effective_cost", None)
        if cost is None:
            cost = getattr(option, "cost", None)
        label = f"{name} ({cost})" if cost is not None else str(name)
        location = getattr(option, "display_location", None)
        if location:
            label += f" ({location})"
        return label
    return str(option)


class InteractiveChooser:
    """A Chooser backed by the keyboard. Blocks until the player answers."""

    def __init__(self, screen: pygame.Surface,
                 redraw: Callable[[], pygame.Surface]) -> None:
        self.screen = screen
        self.redraw = redraw
        self.font = pygame.font.SysFont("consolas", 20)
        self.small = pygame.font.SysFont("consolas", 16)
        self._images: dict[tuple[str, int, int], object] = {}
        self.quit = False

    def _card_image(self, card, size: tuple[int, int]):
        """Card face art, cached. Falls back to a placeholder if art is missing."""
        key = assets.face_key(card.name, card.type)
        cached = self._images.get((key, *size))
        if cached is not None:
            return cached
        path = assets.path(key)
        if path.is_file():
            image = pygame.transform.smoothscale(pygame.image.load(str(path)), size)
        else:
            image = pygame.Surface(size)
            image.fill((70, 40, 40))
        self._images[(key, *size)] = image
        return image

    # ---- Chooser protocol
    def choose(self, prompt: str, options: Sequence, disabled: Sequence = (),
               context: ChoiceContext | None = None) -> object:
        return self._run(prompt, list(options), multi=False, disabled=list(disabled))

    def choose_many(self, prompt: str, options: Sequence,
                    min_count: int = 0, max_count: int | None = None,
                    context: ChoiceContext | None = None) -> list:
        return self._run(prompt, list(options), multi=True,
                         min_count=min_count, max_count=max_count)

    def confirm(self, prompt: str) -> bool:
        return bool(self._run(prompt, [True, False], multi=False))

    def notify(self, message: str) -> None:
        """Show a message and wait for the player to dismiss it (any key)."""
        while True:
            self._draw_notice(message)
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    self.quit = True
                    return
                if event.type == pygame.KEYDOWN:
                    return

    # ---- input loop
    def _run(self, prompt: str, options: list, multi: bool,
             min_count: int = 0, max_count: int | None = None,
             disabled: list | None = None):
        if not options:
            raise ChoiceError(f"No options for {prompt!r}")

        disabled = list(disabled or [])
        blocked = {i for i, option in enumerate(options) if option in disabled}
        if len(blocked) == len(options):
            raise ChoiceError(f"No selectable options for {prompt!r}")

        selected: set[int] = set()
        if not multi:
            first = next((i for i in range(len(options)) if i not in blocked), 0)
            selected = {first}

        while True:
            self._draw(prompt, options, selected, multi, min_count, max_count, blocked)
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    self.quit = True
                    return self._result(options, selected, multi)
                if event.type != pygame.KEYDOWN:
                    continue
                if event.key == pygame.K_ESCAPE:
                    # ESC always cancels the action. To pick nothing from an
                    # optional multi-select, press ENTER with nothing selected.
                    raise ChoiceCancelled(f"Cancelled {prompt!r}")
                elif pygame.K_1 <= event.key <= pygame.K_9:
                    index = event.key - pygame.K_1
                    if index >= len(options) or index in blocked:
                        continue
                    if multi:
                        selected.symmetric_difference_update({index})
                    else:
                        selected = {index}
                        return options[index]
                elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    if multi:
                        if min_count <= len(selected) <= (max_count or len(options)):
                            return [options[i] for i in sorted(selected)]

    def _result(self, options, selected, multi):
        if multi:
            return [options[i] for i in sorted(selected)]
        return options[sorted(selected)[0]] if selected else options[0]

    # ---- drawing
    def _draw(self, prompt, options, selected, multi, min_count, max_count,
              blocked: set[int] | None = None) -> None:
        blocked = blocked or set()
        frame = self.redraw()
        self.screen.blit(frame, (0, 0))

        width, height = self.screen.get_size()
        shown = options[:9]
        lines = [prompt]
        for i, option in enumerate(shown):
            mark = "[x]" if i in selected else "[ ]"
            prefix = f"{mark} {i + 1}. " if multi else f"{i + 1}. "
            suffix = "  (unavailable)" if i in blocked else ""
            lines.append(prefix + _label(option) + suffix)
        if multi:
            cap = max_count if max_count is not None else len(options)
            lines.append(f"ENTER to confirm ({min_count}-{cap}); ESC to cancel")

        # Show card faces when every option is a card (play a card, fate, ...).
        show_faces = bool(shown) and all(_is_card(o) for o in shown)
        card_h = 150 if show_faces else 0
        card_w = round(card_h * CARD_ASPECT)
        gap = 8
        faces_w = len(shown) * card_w + (len(shown) - 1) * gap if show_faces else 0

        line_h = 26
        text_h = line_h * len(lines) + 28
        panel_w = max(max(self.font.size(line)[0] for line in lines) + 40, faces_w + 40)
        panel_h = text_h + (card_h + 16 if show_faces else 0)
        x = (width - panel_w) // 2
        y = (height - panel_h) // 2

        panel = pygame.Surface((panel_w, panel_h), pygame.SRCALPHA)
        panel.fill(PANEL_BG)
        pygame.draw.rect(panel, BORDER, panel.get_rect(), 2)
        self.screen.blit(panel, (x, y))

        if show_faces:
            row_x = x + (panel_w - faces_w) // 2
            row_y = y + 12
            for i, option in enumerate(shown):
                rect = pygame.Rect(row_x + i * (card_w + gap), row_y, card_w, card_h)
                self.screen.blit(self._card_image(option, (card_w, card_h)), rect)
                if i in blocked:
                    veil = pygame.Surface(rect.size, pygame.SRCALPHA)
                    veil.fill((0, 0, 0, 150))
                    self.screen.blit(veil, rect.topleft)
                elif i in selected:
                    pygame.draw.rect(self.screen, HIGHLIGHT, rect.inflate(6, 6),
                                     width=3, border_radius=4)
                badge = pygame.Rect(rect.x + 2, rect.y + 2, 22, 22)
                pygame.draw.ellipse(self.screen, (18, 20, 28), badge)
                pygame.draw.ellipse(self.screen, DIM if i in blocked else BORDER,
                                    badge, width=2)
                self.screen.blit(self.small.render(str(i + 1), True,
                                 DIM if i in blocked else HIGHLIGHT),
                                 (badge.x + 6, badge.y + 3))

        text_y = y + (card_h + 16 if show_faces else 0) + 14
        for i, line in enumerate(lines):
            if i == 0:
                colour = INK
            elif (i - 1) in blocked:
                colour = (110, 112, 124)
            elif (i - 1) in selected:
                colour = HIGHLIGHT
            else:
                colour = DIM
            self.screen.blit(self.font.render(line, True, colour), (x + 20, text_y))
            text_y += line_h

        pygame.display.flip()

    def _draw_notice(self, message: str) -> None:
        """A centered popup with a message and a dismiss hint."""
        frame = self.redraw()
        self.screen.blit(frame, (0, 0))

        width, height = self.screen.get_size()
        lines = [message, "", "Press any key to continue"]
        line_h = 26
        panel_w = max(self.font.size(line)[0] for line in lines) + 48
        panel_h = line_h * len(lines) + 32
        x = (width - panel_w) // 2
        y = (height - panel_h) // 2

        panel = pygame.Surface((panel_w, panel_h), pygame.SRCALPHA)
        panel.fill(PANEL_BG)
        pygame.draw.rect(panel, BORDER, panel.get_rect(), 2)
        self.screen.blit(panel, (x, y))

        text_y = y + 16
        for i, line in enumerate(lines):
            colour = INK if i == 0 else DIM
            self.screen.blit(self.font.render(line, True, colour), (x + 24, text_y))
            text_y += line_h

        pygame.display.flip()
