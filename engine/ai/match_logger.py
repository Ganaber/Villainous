"""Text match logger for AI vs AI games."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from engine.game_state import GameState
    from engine.player import Player


def card_names(cards) -> list[str]:
    return [getattr(card, "name", str(card)) for card in cards]


def card_diff(before, after) -> tuple[list[str], list[str]]:
    before_names = Counter(card_names(before))
    after_names = Counter(card_names(after))
    added = list((after_names - before_names).elements())
    removed = list((before_names - after_names).elements())
    return added, removed


class AIMatchLogger:
    def __init__(
        self,
        game: GameState,
        report_dir: Path | None = None,
        name: str | None = None,
        title: str = "AI vs AI Match Log",
    ) -> None:
        directory = report_dir or Path("match_logs")
        directory.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        stem = name or "ai_match"
        self.path = directory / f"{stem}_{timestamp}.txt"
        self.lines = [
            title,
            f"Started: {datetime.now().isoformat(timespec='seconds')}",
            "",
            "Start:",
        ]
        for player in game.players:
            self.lines.append(
                f"  {player.username} Hand: "
                + ", ".join(card_names(player.hand))
            )
        self.lines.append("")
        self.write()

    def snapshot(self, game: GameState, player: Player) -> dict:
        board_cards = [
            card
            for location in player.board.locations
            for card in location.get_cards()
        ]
        return {
            "power": player.power.amount,
            "location": (
                player.current_location().name
                if player.current_location() is not None
                else "Off board"
            ),
            "mover_location": player.mover_location,
            "hand": list(player.hand),
            "board": board_cards,
            "villain_discard": list(player.villain_deck.discard_pile),
            "fate_draw": list(player.fate_deck.draw_pile),
            "fate_discard": list(player.fate_deck.discard_pile),
            "event_count": len(game.event_log),
        }

    def log_turn(
        self,
        game: GameState,
        player: Player,
        before: dict,
        before_event_count: int,
    ) -> None:
        after = self.snapshot(game, player)
        power_delta = after["power"] - before["power"]

        drawn, hand_removed = card_diff(
            before["hand"],
            after["hand"],
        )

        board_added, board_removed = card_diff(
            before["board"],
            after["board"],
        )
        villain_added, villain_removed = card_diff(
            before["villain_discard"],
            after["villain_discard"],
        )
        fate_added, fate_removed = card_diff(
            before["fate_discard"],
            after["fate_discard"],
        )

        heading = f"Turn {game.turn_num}:"
        if not self.lines or self.lines[-1] != heading:
            self.lines.append(heading)

        self.lines.append(f"  {player.username}")
        if before["mover_location"] != after["mover_location"]:
            self.lines.append(f"    Moved to {after['location']}")

        if power_delta > 0:
            self.lines.append(f"    Gained {power_delta} Power")
        elif power_delta < 0:
            self.lines.append(f"    Spent {-power_delta} Power")

        if board_added:
            self.lines.append(
                "    Played/placed: " + ", ".join(board_added)
            )
        if board_removed:
            self.lines.append(
                "    Removed from board: " + ", ".join(board_removed)
            )
        board_names = set(board_added)
        discarded_from_hand = [
            name for name in hand_removed
            if name not in board_names
        ]
        if discarded_from_hand:
            self.lines.append(
                "    Discarded: " + ", ".join(discarded_from_hand)
            )
        if drawn:
            self.lines.append(
                "    Drew: " + ", ".join(drawn)
            )
        if fate_added:
            self.lines.append(
                "    Fate cards discarded/played: " + ", ".join(fate_added)
            )
        if villain_added:
            self.lines.append(
                "    Cards added to villain discard: "
                + ", ".join(villain_added)
            )

        events = game.event_log[before_event_count:]
        for event in events:
            self.lines.append(f"    Event: {event}")

        self.lines.append(
            "    End hand: "
            + (", ".join(card_names(after["hand"])) if after["hand"] else "None")
        )
        self.lines.append(
            f"    End Power: {after['power']}"
        )
        self.write()

    def finish(self, game: GameState) -> None:
        self.lines.append("")
        if game.winner is None:
            self.lines.append("Result: Draw")
        else:
            winner = game.players[game.winner]
            self.lines.append(f"Result: {winner.username} wins")
        self.write()

    def write(self) -> None:
        self.path.write_text("\n".join(self.lines) + "\n", encoding="utf-8")
