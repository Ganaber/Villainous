"""Sweep ISMCTS settings against the heuristic and report win rates.

Each config is played from both seats so first-player bias cancels out.
Results are appended to the report as each config finishes, so a long run
still yields partial data if it is interrupted.

Usage:
    python -m engine.ai.sweep_ismcts
    python -m engine.ai.sweep_ismcts --seeds 4 --turn-cap 80
    python -m engine.ai.sweep_ismcts --configs full

Cost reference (measured, per turn of a real game):
    iters=100 rt=6   -> 0.57s/turn
    iters=100 rt=20  -> 0.76s/turn
    iters=400 rt=20  -> 3.73s/turn
A 40-turn game is therefore 23s / 30s / 150s respectively.
"""
from __future__ import annotations

import argparse
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from engine.ai.registry import make_ai
from engine.game_state import GameState
from engine.player import Player
from engine.villains.prince_john.prince_john import PrinceJohn


def make_player(name: str) -> Player:
    villain = PrinceJohn()
    return Player(
        name,
        villain,
        villain.get_villain_deck(),
        villain.get_fate_deck(),
        villain.get_board(),
    )


@dataclass
class Config:
    iterations: int
    rollout_turns: int
    exploration: float = 1.2
    board_weight: float | None = None  # None = leave the module default
    denial_weight: float | None = None

    def label(self) -> str:
        bw = "-" if self.board_weight is None else f"{self.board_weight:g}"
        dw = "-" if self.denial_weight is None else f"{self.denial_weight:g}"
        return (
            f"it={self.iterations} rt={self.rollout_turns} "
            f"c={self.exploration:g} bw={bw} dw={dw}"
        )


@dataclass
class Result:
    config: Config
    ismcts_wins: int = 0
    heuristic_wins: int = 0
    draws: int = 0
    turns: int = 0
    seconds: float = 0.0

    @property
    def games(self) -> int:
        return self.ismcts_wins + self.heuristic_wins + self.draws

    @property
    def win_rate(self) -> float:
        decided = self.ismcts_wins + self.heuristic_wins
        return self.ismcts_wins / decided if decided else 0.0

    @property
    def draw_rate(self) -> float:
        return self.draws / self.games if self.games else 0.0

    def row(self) -> str:
        avg_turns = self.turns / self.games if self.games else 0
        return (
            f"{self.config.label():46s} {self.ismcts_wins:6d} "
            f"{self.heuristic_wins:5d} {self.draws:5d} "
            f"{self.win_rate:5.0%} {self.draw_rate:6.0%} "
            f"{avg_turns:9.1f} {self.seconds:6.0f}"
        )


HEADER = (
    f"{'config':46s} {'ISMCTS':>6s} {'HEUR':>5s} {'draw':>5s} "
    f"{'win%':>5s} {'draw%':>6s} {'avg turns':>9s} {'secs':>6s}"
)


def play_one(
    config: Config,
    ismcts_seat: int,
    seed: int,
    turn_cap: int,
) -> tuple[int | None, int]:
    """Play one game. Returns (winner_index, turns)."""
    game = GameState([make_player("P1"), make_player("P2")])
    game.setup(starting_power=0)

    ismcts = make_ai("ismcts", seed=seed)
    ismcts.iterations = config.iterations
    ismcts.rollout_turns = config.rollout_turns
    ismcts.exploration = config.exploration
    ismcts.time_limit = None  # deterministic: no wall-clock cutoff
    if config.board_weight is not None:
        ismcts.board_weight = config.board_weight
    if config.denial_weight is not None:
        ismcts.denial_weight = config.denial_weight

    heuristic = make_ai("heuristic", seed=seed)

    game.set_controller(game.players[ismcts_seat], ismcts)
    game.set_controller(game.players[1 - ismcts_seat], heuristic)

    turns = 0
    while not game.is_over() and turns < turn_cap:
        game.get_current_player().controller.take_turn(game)
        turns += 1
    return game.winner, turns


def run_config(config: Config, seeds: int, turn_cap: int) -> Result:
    result = Result(config=config)
    started = time.perf_counter()
    for seed in range(1, seeds + 1):
        for seat in (0, 1):  # both seats, so first-player bias cancels
            winner, turns = play_one(config, seat, seed, turn_cap)
            result.turns += turns
            if winner is None:
                result.draws += 1
            elif winner == seat:
                result.ismcts_wins += 1
            else:
                result.heuristic_wins += 1
    result.seconds = time.perf_counter() - started
    return result


def quick_configs() -> list[Config]:
    """Cheap configs: ~25s per game, so 4 seeds x 2 seats is ~3 min each."""
    return [
        Config(iterations=100, rollout_turns=6),
        Config(iterations=100, rollout_turns=20),
        Config(iterations=200, rollout_turns=10),
        Config(iterations=100, rollout_turns=20, board_weight=0.10),
        Config(iterations=100, rollout_turns=20, denial_weight=0.30),
    ]


def default_configs() -> list[Config]:
    """Full sweep. Expensive: the 400/20 rows cost ~150s per game."""
    return quick_configs() + [
        Config(iterations=400, rollout_turns=20),
        Config(iterations=400, rollout_turns=6),
        Config(iterations=100, rollout_turns=20, exploration=2.0),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, default=4)
    parser.add_argument("--turn-cap", type=int, default=80)
    parser.add_argument(
        "--configs",
        choices=("quick", "full"),
        default="quick",
        help="quick = 5 cheap configs; full = adds the expensive 400-iteration rows",
    )
    args = parser.parse_args()

    configs = quick_configs() if args.configs == "quick" else default_configs()
    results: list[Result] = []

    report_dir = Path("training_reports")
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = report_dir / f"ismcts_sweep_{stamp}.txt"

    lines = [
        "ISMCTS Settings Sweep",
        f"Timestamp: {datetime.now().isoformat(timespec='seconds')}",
        f"Seeds per config: {args.seeds} (played from both seats)",
        f"Turn cap: {args.turn_cap}",
        "",
        HEADER,
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"Sweeping {len(configs)} configs x {args.seeds} seeds x 2 seats")
    print(f"Turn cap: {args.turn_cap}")
    print(f"Report (updated as each config finishes): {path}\n")
    print(HEADER, flush=True)

    for index, config in enumerate(configs, start=1):
        print(f"[{index}/{len(configs)}] {config.label()} ...", flush=True)
        result = run_config(config, args.seeds, args.turn_cap)
        results.append(result)
        row = result.row()
        print(f"    {row}", flush=True)
        # Append immediately so an interrupted run still has usable data.
        with path.open("a", encoding="utf-8") as handle:
            handle.write(row + "\n")

    results.sort(key=lambda r: (r.win_rate, -r.draw_rate), reverse=True)
    print("\n=== ranked ===")
    print(HEADER)
    for result in results:
        print(result.row())

    with path.open("a", encoding="utf-8") as handle:
        handle.write("\n=== ranked ===\n")
        handle.write(HEADER + "\n")
        for result in results:
            handle.write(result.row() + "\n")

    print(f"\nReport: {path}")


if __name__ == "__main__":
    main()
