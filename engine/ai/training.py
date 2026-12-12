"""Headless heuristic weight training."""

from __future__ import annotations

import json
import random
import time
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from engine.ai.heuristic import DEFAULT_WEIGHTS_PATH, HeuristicAI
from engine.ai.ismcts import ISMCTSAI
from engine.ai.match_logger import AIMatchLogger
from engine.ai.opponents import available_opponents, opponent_weights_path
from engine.ai.random_action import RandomActionAI
from engine.ai.registry import (
    HEURISTIC_PREFIX,
    ISMCTS_PREFIX,
    ai_choice_label,
    available_ai_choices,
    available_ais,
    make_ai,
)
from engine.game_state import GameState
from engine.player import Player
from engine.villains.prince_john.prince_john import PrinceJohn

TURN_CAP = 250


def _report_progress(
    progress: callable | None,
    completed: int,
    total: int,
    started: float,
) -> None:
    """Call ``progress`` with an elapsed/ETA suffix.

    Progress fires on EVERY match, not every 10th. A single ISMCTS match can
    take over a minute, so a 10-match stride left the terminal silent for many
    minutes and looked like the run had hung.
    """
    if progress is None:
        return
    elapsed = time.perf_counter() - started
    if completed > 0:
        per_match = elapsed / completed
        remaining = max(0.0, per_match * (total - completed))
        suffix = f"  [{elapsed:.0f}s elapsed, ~{remaining:.0f}s left]"
    else:
        suffix = ""
    progress(completed, total, suffix)
PERTURBATION = 0.20


@dataclass
class MatchResult:
    winner: int | None
    turns: int
    exceptions: int = 0


@dataclass
class FieldResult:
    section: str
    name: str
    original: float
    updated: float
    champion_high_wins: int
    champion_low_wins: int
    variant_high_wins: int
    variant_low_wins: int
    draws: int
    exceptions: int
    requested_matches: int


@dataclass
class HeuristicTestResult:
    requested_matches: int
    heuristic_wins: int
    random_wins: int
    draws: int
    exceptions: int


@dataclass
class HeuristicVsOpponentResult:
    requested_matches: int
    heuristic_wins: int
    opponent_wins: int
    draws: int
    exceptions: int
    opponent_name: str


@dataclass
class AIVsAITestResult:
    requested_matches: int
    ai_a_wins: int
    ai_b_wins: int
    draws: int
    exceptions: int
    ai_a_name: str
    ai_b_name: str


def load_weights(path: Path = DEFAULT_WEIGHTS_PATH) -> dict:
    with path.open(encoding="utf-8") as weight_file:
        return json.load(weight_file)


def flatten_fields(weights: dict) -> list[tuple[str, str, float]]:
    fields = []
    for section in ("villain_cards", "fate_cards", "actions", "tuning"):
        for name, value in weights[section].items():
            fields.append((section, name, float(value)))
    return fields


def get_field(weights: dict, section: str, name: str) -> float:
    return float(weights[section][name])


def set_field(weights: dict, section: str, name: str, value: float) -> None:
    weights[section][name] = value


def perturb_weight(value: float, factor: float) -> float:
    if value == 0:
        return 0.0
    return max(0.0, value * factor)


def choose_updated_weight(
    current: float,
    champion_high_wins: int,
    champion_low_wins: int,
    variant_high_wins: int,
    variant_low_wins: int,
) -> float:
    high_advantage = variant_high_wins - champion_high_wins
    low_advantage = champion_low_wins - variant_low_wins
    if high_advantage == low_advantage:
        return current
    if high_advantage > low_advantage:
        return perturb_weight(current, 1 + PERTURBATION)
    return perturb_weight(current, 1 - PERTURBATION)


def make_player(username: str) -> Player:
    villain = PrinceJohn()
    return Player(
        username,
        villain,
        villain.get_villain_deck(),
        villain.get_fate_deck(),
        villain.get_board(),
    )


def play_match(
    champion_weights: dict,
    opponent_weights: dict,
    champion_seat: int,
    seed: int,
) -> MatchResult:
    random.seed(seed)
    game = GameState([
        make_player("Player 1"),
        make_player("Player 2"),
    ])
    game.setup(starting_power=0)

    champion = HeuristicAI(
        seed=seed,
        weights_override=deepcopy(champion_weights),
    )
    opponent = HeuristicAI(
        seed=seed,
        weights_override=deepcopy(opponent_weights),
    )
    game.set_controller(game.players[champion_seat], champion)
    game.set_controller(game.players[1 - champion_seat], opponent)

    exceptions = 0
    while not game.is_over() and game.turn_num < TURN_CAP:
        player = game.get_current_player()
        try:
            player.controller.take_turn(game)
        except Exception:
            exceptions += 1
            break

    return MatchResult(
        winner=game.winner,
        turns=game.turn_num,
        exceptions=exceptions,
    )


def run_field(
    weights: dict,
    section: str,
    name: str,
    requested_matches: int,
    seed: int,
    progress: callable | None = None,
) -> FieldResult:
    champion_weights = deepcopy(weights)
    original = get_field(champion_weights, section, name)
    increased = deepcopy(champion_weights)
    decreased = deepcopy(champion_weights)
    set_field(increased, section, name, perturb_weight(original, 1 + PERTURBATION))
    set_field(decreased, section, name, perturb_weight(original, 1 - PERTURBATION))

    stats = {
        "champion_high_wins": 0,
        "champion_low_wins": 0,
        "variant_high_wins": 0,
        "variant_low_wins": 0,
        "draws": 0,
        "exceptions": 0,
    }

    for match_index in range(requested_matches):
        pair_seed = seed + match_index * 4

        high_p1 = play_match(
            champion_weights,
            increased,
            champion_seat=1,
            seed=pair_seed,
        )
        high_p2 = play_match(
            champion_weights,
            increased,
            champion_seat=0,
            seed=pair_seed + 1,
        )
        low_p1 = play_match(
            champion_weights,
            decreased,
            champion_seat=1,
            seed=pair_seed + 2,
        )
        low_p2 = play_match(
            champion_weights,
            decreased,
            champion_seat=0,
            seed=pair_seed + 3,
        )

        for result, champion_seat in (
            (high_p1, 1),
            (high_p2, 0),
        ):
            if result.winner is None:
                stats["draws"] += 1
            elif result.winner == champion_seat:
                stats["champion_high_wins"] += 1
            else:
                stats["variant_high_wins"] += 1
            stats["exceptions"] += result.exceptions

        for result, champion_seat in (
            (low_p1, 1),
            (low_p2, 0),
        ):
            if result.winner is None:
                stats["draws"] += 1
            elif result.winner == champion_seat:
                stats["champion_low_wins"] += 1
            else:
                stats["variant_low_wins"] += 1
            stats["exceptions"] += result.exceptions

        if progress is not None and (
            match_index % 10 == 0
            or match_index == requested_matches - 1
        ):
            progress(
                match_index + 1,
                requested_matches,
                section,
                name,
            )

    updated = choose_updated_weight(
        original,
        stats["champion_high_wins"],
        stats["champion_low_wins"],
        stats["variant_high_wins"],
        stats["variant_low_wins"],
    )
    set_field(weights, section, name, updated)

    return FieldResult(
        section=section,
        name=name,
        original=original,
        updated=updated,
        requested_matches=requested_matches,
        **stats,
    )


def write_report(
    base_weights: dict,
    field_results: list[FieldResult],
    report_dir: Path,
) -> Path:
    report_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = report_dir / f"heuristic_training_{timestamp}.txt"

    lines = [
        "Heuristic AI Training Report",
        f"Timestamp: {datetime.now().isoformat(timespec='seconds')}",
        f"Perturbation: {PERTURBATION:.0%}",
        "",
    ]
    for result in field_results:
        line = (
            f"{result.section}.{result.name}: "
            f"{result.original:g} -> {result.updated:g}"
        )
        lines.extend([
            line,
            f"  Requested matches per field: {result.requested_matches}",
            f"  Champion vs increased: {result.champion_high_wins}"
            f" / {result.requested_matches * 2}"
            f" champion wins, {result.variant_high_wins} increased wins",
            f"  Champion vs decreased: {result.champion_low_wins}"
            f" / {result.requested_matches * 2}"
            f" champion wins, {result.variant_low_wins} decreased wins",
            f"  Draws: {result.draws}",
            f"  Exceptions: {result.exceptions}",
            "",
        ])

    lines.append("Final weights:")
    lines.append(json.dumps(base_weights, indent=2, sort_keys=True))
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def _run_game_loop(
    game: GameState,
    logger: AIMatchLogger | None = None,
) -> int:
    """Play ``game`` to completion, optionally logging each turn.

    Returns the number of exceptions raised by controllers.
    """
    exceptions = 0
    while not game.is_over() and game.turn_num < TURN_CAP:
        player = game.get_current_player()
        before = logger.snapshot(game, player) if logger is not None else None
        before_event_count = len(game.event_log)
        try:
            player.controller.take_turn(game)
        except Exception:
            exceptions += 1
            break
        if logger is not None:
            logger.log_turn(game, player, before, before_event_count)
    if logger is not None:
        logger.finish(game)
    return exceptions


def play_heuristic_random_match(
    heuristic_weights: dict,
    heuristic_seat: int,
    seed: int,
    log_dir: Path | None = None,
    log_name: str | None = None,
    log_title: str = "AI vs AI Match Log",
) -> MatchResult:
    random.seed(seed)
    game = GameState([
        make_player("Player 1"),
        make_player("Player 2"),
    ])
    game.setup(starting_power=0)

    heuristic = HeuristicAI(
        seed=seed,
        weights_override=deepcopy(heuristic_weights),
    )
    random_ai = RandomActionAI(seed=seed)
    game.set_controller(game.players[heuristic_seat], heuristic)
    game.set_controller(game.players[1 - heuristic_seat], random_ai)

    logger = (
        AIMatchLogger(game, log_dir, name=log_name, title=log_title)
        if log_dir is not None else None
    )
    exceptions = _run_game_loop(game, logger)

    return MatchResult(
        winner=game.winner,
        turns=game.turn_num,
        exceptions=exceptions,
    )


def play_heuristic_vs_heuristic_match(
    weights_a: dict,
    weights_b: dict,
    seat_a: int,
    seed: int,
    log_dir: Path | None = None,
    log_name: str | None = None,
    log_title: str = "AI vs AI Match Log",
) -> MatchResult:
    """Play one game: heuristic A (weights_a) vs heuristic B (weights_b)."""
    random.seed(seed)
    game = GameState([
        make_player("Player 1"),
        make_player("Player 2"),
    ])
    game.setup(starting_power=0)

    ai_a = HeuristicAI(seed=seed, weights_override=deepcopy(weights_a))
    ai_b = HeuristicAI(seed=seed, weights_override=deepcopy(weights_b))
    game.set_controller(game.players[seat_a], ai_a)
    game.set_controller(game.players[1 - seat_a], ai_b)

    logger = (
        AIMatchLogger(game, log_dir, name=log_name, title=log_title)
        if log_dir is not None else None
    )
    exceptions = _run_game_loop(game, logger)

    return MatchResult(
        winner=game.winner,
        turns=game.turn_num,
        exceptions=exceptions,
    )


def play_heuristic_vs_ai_match(
    weights: dict,
    ai_key: str,
    heuristic_seat: int,
    seed: int,
    log_dir: Path | None = None,
    log_name: str | None = None,
    log_title: str = "AI vs AI Match Log",
) -> MatchResult:
    """Play the tuned heuristic against any registry AI (e.g. ``ismcts``)."""
    random.seed(seed)
    game = GameState([
        make_player("Player 1"),
        make_player("Player 2"),
    ])
    game.setup(starting_power=0)

    heuristic = HeuristicAI(seed=seed, weights_override=deepcopy(weights))
    opponent = make_ai(ai_key, seed=seed)
    game.set_controller(game.players[heuristic_seat], heuristic)
    game.set_controller(game.players[1 - heuristic_seat], opponent)

    logger = (
        AIMatchLogger(game, log_dir, name=log_name, title=log_title)
        if log_dir is not None else None
    )
    exceptions = _run_game_loop(game, logger)

    return MatchResult(
        winner=game.winner,
        turns=game.turn_num,
        exceptions=exceptions,
    )


def play_ai_vs_ai_match(
    ai_a_key: str,
    ai_b_key: str,
    seat_a: int,
    seed: int,
    log_dir: Path | None = None,
    log_name: str | None = None,
    log_title: str = "AI vs AI Match Log",
) -> MatchResult:
    """Play one game between two registry AIs (any keys ``make_ai`` accepts)."""
    random.seed(seed)
    game = GameState([
        make_player("Player 1"),
        make_player("Player 2"),
    ])
    game.setup(starting_power=0)

    ai_a = make_ai(ai_a_key, seed=seed)
    ai_b = make_ai(ai_b_key, seed=seed)
    game.set_controller(game.players[seat_a], ai_a)
    game.set_controller(game.players[1 - seat_a], ai_b)

    logger = (
        AIMatchLogger(game, log_dir, name=log_name, title=log_title)
        if log_dir is not None else None
    )
    exceptions = _run_game_loop(game, logger)

    return MatchResult(
        winner=game.winner,
        turns=game.turn_num,
        exceptions=exceptions,
    )


def _log_kwargs(
    log_dir: Path | None,
    log_name: str | None,
    log_title: str,
    game_index: int,
    log_games: int,
) -> dict:
    """Build the logger kwargs for one game, or ``{}`` when not logging it."""
    if log_dir is None or game_index >= log_games:
        return {}
    stem = log_name or "ai_match"
    return {
        "log_dir": log_dir,
        "log_name": f"{stem}_g{game_index + 1:03d}",
        "log_title": log_title,
    }


def run_heuristic_test(
    weights: dict,
    requested_matches: int,
    seed: int,
    progress: callable | None = None,
    log_dir: Path | None = None,
    log_games: int = 0,
    log_name: str | None = None,
    log_title: str = "Heuristic vs Random Match Log",
) -> HeuristicTestResult:
    started = time.perf_counter()
    heuristic_wins = 0
    random_wins = 0
    draws = 0
    exceptions = 0

    for match_index in range(requested_matches):
        heuristic_p1 = play_heuristic_random_match(
            weights,
            heuristic_seat=0,
            seed=seed + match_index,
            **_log_kwargs(
                log_dir, log_name, log_title, match_index * 2, log_games
            ),
        )
        heuristic_p2 = play_heuristic_random_match(
            weights,
            heuristic_seat=1,
            seed=seed + match_index,
            **_log_kwargs(
                log_dir, log_name, log_title, match_index * 2 + 1, log_games
            ),
        )

        for result, heuristic_seat in (
            (heuristic_p1, 0),
            (heuristic_p2, 1),
        ):
            exceptions += result.exceptions
            if result.winner is None:
                draws += 1
            elif result.winner == heuristic_seat:
                heuristic_wins += 1
            else:
                random_wins += 1

        _report_progress(
            progress, match_index + 1, requested_matches, started
        )

    return HeuristicTestResult(
        requested_matches=requested_matches,
        heuristic_wins=heuristic_wins,
        random_wins=random_wins,
        draws=draws,
        exceptions=exceptions,
    )


def write_heuristic_test_report(
    weights: dict,
    result: HeuristicTestResult,
    report_dir: Path,
) -> Path:
    report_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = report_dir / f"heuristic_vs_random_{timestamp}.txt"
    total_games = result.requested_matches * 2
    heuristic_rate = (
        result.heuristic_wins / total_games
        if total_games else 0.0
    )
    random_rate = (
        result.random_wins / total_games
        if total_games else 0.0
    )
    lines = [
        "Heuristic AI vs Random AI Test Report",
        f"Timestamp: {datetime.now().isoformat(timespec='seconds')}",
        f"Requested matches: {result.requested_matches}",
        f"Total games: {total_games}",
        f"Heuristic wins: {result.heuristic_wins}",
        f"Heuristic win rate: {heuristic_rate:.2%}",
        f"Random wins: {result.random_wins}",
        f"Random win rate: {random_rate:.2%}",
        f"Draws: {result.draws}",
        f"Exceptions: {result.exceptions}",
        "",
        "Weights:",
        json.dumps(weights, indent=2, sort_keys=True),
    ]
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def run_heuristic_vs_opponent_test(
    weights: dict,
    opponent_weights: dict,
    opponent_name: str,
    requested_matches: int,
    seed: int,
    progress: callable | None = None,
    log_dir: Path | None = None,
    log_games: int = 0,
    log_name: str | None = None,
    log_title: str = "Heuristic vs Opponent Match Log",
) -> HeuristicVsOpponentResult:
    """Test the heuristic weights against an opponent weights file."""
    started = time.perf_counter()
    heuristic_wins = 0
    opponent_wins = 0
    draws = 0
    exceptions = 0

    for match_index in range(requested_matches):
        heuristic_p1 = play_heuristic_vs_heuristic_match(
            weights,
            opponent_weights,
            seat_a=0,
            seed=seed + match_index,
            **_log_kwargs(
                log_dir, log_name, log_title, match_index * 2, log_games
            ),
        )
        heuristic_p2 = play_heuristic_vs_heuristic_match(
            weights,
            opponent_weights,
            seat_a=1,
            seed=seed + match_index,
            **_log_kwargs(
                log_dir, log_name, log_title, match_index * 2 + 1, log_games
            ),
        )

        for result, heuristic_seat in (
            (heuristic_p1, 0),
            (heuristic_p2, 1),
        ):
            exceptions += result.exceptions
            if result.winner is None:
                draws += 1
            elif result.winner == heuristic_seat:
                heuristic_wins += 1
            else:
                opponent_wins += 1

        _report_progress(
            progress, match_index + 1, requested_matches, started
        )

    return HeuristicVsOpponentResult(
        requested_matches=requested_matches,
        heuristic_wins=heuristic_wins,
        opponent_wins=opponent_wins,
        draws=draws,
        exceptions=exceptions,
        opponent_name=opponent_name,
    )


def run_heuristic_vs_ai_test(
    weights: dict,
    ai_key: str,
    opponent_name: str,
    requested_matches: int,
    seed: int,
    progress: callable | None = None,
    log_dir: Path | None = None,
    log_games: int = 0,
    log_name: str | None = None,
    log_title: str = "Heuristic vs AI Match Log",
) -> HeuristicVsOpponentResult:
    """Test the tuned heuristic against any registry AI (e.g. ``ismcts``)."""
    started = time.perf_counter()
    heuristic_wins = 0
    opponent_wins = 0
    draws = 0
    exceptions = 0

    for match_index in range(requested_matches):
        heuristic_p1 = play_heuristic_vs_ai_match(
            weights,
            ai_key,
            heuristic_seat=0,
            seed=seed + match_index,
            **_log_kwargs(
                log_dir, log_name, log_title, match_index * 2, log_games
            ),
        )
        heuristic_p2 = play_heuristic_vs_ai_match(
            weights,
            ai_key,
            heuristic_seat=1,
            seed=seed + match_index,
            **_log_kwargs(
                log_dir, log_name, log_title, match_index * 2 + 1, log_games
            ),
        )

        for result, heuristic_seat in (
            (heuristic_p1, 0),
            (heuristic_p2, 1),
        ):
            exceptions += result.exceptions
            if result.winner is None:
                draws += 1
            elif result.winner == heuristic_seat:
                heuristic_wins += 1
            else:
                opponent_wins += 1

        _report_progress(
            progress, match_index + 1, requested_matches, started
        )

    return HeuristicVsOpponentResult(
        requested_matches=requested_matches,
        heuristic_wins=heuristic_wins,
        opponent_wins=opponent_wins,
        draws=draws,
        exceptions=exceptions,
        opponent_name=opponent_name,
    )


def run_ai_vs_ai_test(
    ai_a_key: str,
    ai_b_key: str,
    requested_matches: int,
    seed: int,
    progress: callable | None = None,
    log_dir: Path | None = None,
    log_games: int = 0,
    log_name: str | None = None,
    log_title: str = "AI vs AI Match Log",
) -> AIVsAITestResult:
    """Test any two registry AIs against each other, swapping seats each match."""
    started = time.perf_counter()
    ai_a_wins = 0
    ai_b_wins = 0
    draws = 0
    exceptions = 0

    for match_index in range(requested_matches):
        a_p1 = play_ai_vs_ai_match(
            ai_a_key,
            ai_b_key,
            seat_a=0,
            seed=seed + match_index,
            **_log_kwargs(
                log_dir, log_name, log_title, match_index * 2, log_games
            ),
        )
        a_p2 = play_ai_vs_ai_match(
            ai_a_key,
            ai_b_key,
            seat_a=1,
            seed=seed + match_index,
            **_log_kwargs(
                log_dir, log_name, log_title, match_index * 2 + 1, log_games
            ),
        )

        for result, ai_a_seat in (
            (a_p1, 0),
            (a_p2, 1),
        ):
            exceptions += result.exceptions
            if result.winner is None:
                draws += 1
            elif result.winner == ai_a_seat:
                ai_a_wins += 1
            else:
                ai_b_wins += 1

        _report_progress(
            progress, match_index + 1, requested_matches, started
        )

    return AIVsAITestResult(
        requested_matches=requested_matches,
        ai_a_wins=ai_a_wins,
        ai_b_wins=ai_b_wins,
        draws=draws,
        exceptions=exceptions,
        ai_a_name=ai_a_key,
        ai_b_name=ai_b_key,
    )


def write_ai_vs_ai_report(
    result: AIVsAITestResult,
    report_dir: Path,
) -> Path:
    report_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_a = result.ai_a_name.replace(":", "-")
    safe_b = result.ai_b_name.replace(":", "-")
    report_path = report_dir / f"ai_vs_ai_{safe_a}_vs_{safe_b}_{timestamp}.txt"
    total_games = result.requested_matches * 2
    a_rate = result.ai_a_wins / total_games if total_games else 0.0
    b_rate = result.ai_b_wins / total_games if total_games else 0.0
    lines = [
        f"AI vs AI Test Report ({result.ai_a_name} vs {result.ai_b_name})",
        f"Timestamp: {datetime.now().isoformat(timespec='seconds')}",
        f"Requested matches: {result.requested_matches}",
        f"Total games: {total_games}",
        f"{result.ai_a_name} wins: {result.ai_a_wins}",
        f"{result.ai_a_name} win rate: {a_rate:.2%}",
        f"{result.ai_b_name} wins: {result.ai_b_wins}",
        f"{result.ai_b_name} win rate: {b_rate:.2%}",
        f"Draws: {result.draws}",
        f"Exceptions: {result.exceptions}",
    ]
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def write_heuristic_vs_opponent_report(
    weights: dict,
    opponent_weights: dict,
    opponent_name: str,
    result: HeuristicVsOpponentResult,
    report_dir: Path,
) -> Path:
    report_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = report_dir / f"heuristic_vs_{opponent_name}_{timestamp}.txt"
    total_games = result.requested_matches * 2
    heuristic_rate = (
        result.heuristic_wins / total_games
        if total_games else 0.0
    )
    opponent_rate = (
        result.opponent_wins / total_games
        if total_games else 0.0
    )
    lines = [
        f"Heuristic AI vs Opponent ({opponent_name}) Test Report",
        f"Timestamp: {datetime.now().isoformat(timespec='seconds')}",
        f"Requested matches: {result.requested_matches}",
        f"Total games: {total_games}",
        f"Heuristic wins: {result.heuristic_wins}",
        f"Heuristic win rate: {heuristic_rate:.2%}",
        f"Opponent wins: {result.opponent_wins}",
        f"Opponent win rate: {opponent_rate:.2%}",
        f"Draws: {result.draws}",
        f"Exceptions: {result.exceptions}",
        "",
        "Heuristic weights:",
        json.dumps(weights, indent=2, sort_keys=True),
        "",
        f"Opponent weights ({opponent_name}):",
        json.dumps(opponent_weights, indent=2, sort_keys=True) if opponent_weights
        else "(not applicable: opponent is not weight-based)",
    ]
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def prompt_text(title: str, initial: str) -> str | None:
    """Read a line of input from the terminal. Returns None on cancel/EOF."""
    print(title)
    try:
        text = input(f"[{initial}] > ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    return text or initial


def resolve_ai_choice(text: str) -> str | None:
    """Map a typed AI name to a registry key, or None if it is unknown.

    Accepts plain registry keys (``heuristic``, ``ismcts``, ``random_action``),
    explicit weighted keys (``heuristic:opponent_weights``), and bare opponent
    names (``opponent_weights`` -> ``heuristic:opponent_weights``).
    """
    key = text.strip().lower()
    if not key:
        return "heuristic"
    if key in ("random", "random_ai"):
        return "random_action"
    if key in available_ais():
        return key
    if key.startswith(HEURISTIC_PREFIX) or key.startswith(ISMCTS_PREFIX):
        prefix, _, opponent = key.partition(":")
        if opponent in available_opponents():
            return f"{prefix}:{opponent}"
        return None
    if key in available_opponents():
        return f"{HEURISTIC_PREFIX}{key}"
    return None


def prompt_ai_choice(role: str, initial: str) -> str | None:
    """Prompt for one AI, re-asking until the name resolves (None on cancel)."""
    choices = ", ".join(available_ai_choices())
    while True:
        text = prompt_text(
            f"{role} ({choices}):",
            initial,
        )
        if text is None:
            return None
        key = resolve_ai_choice(text)
        if key is not None:
            return key
        print(f"Unknown AI {text!r}. Try one of: {choices}")


def prompt_training_settings(
    weights: dict,
) -> tuple[list[tuple[str, str, float]], int, int] | None:
    field_input = prompt_text(
        "All fields (random) or enter one field name:",
        "all",
    )
    if field_input is None:
        return None

    fields = flatten_fields(weights)
    field_map = {
        f"{section}.{name}".lower(): (section, name, value)
        for section, name, value in fields
    }
    if field_input.lower() == "all":
        selected = fields
    else:
        exact = field_map.get(field_input.lower())
        if exact is None:
            names = "\n".join(
                f"{section}.{name}"
                for section, name, _value in fields
            )
            print(f"Unknown field. Available:\n{names}")
            return None
        selected = [exact]

    match_text = prompt_text(
        "Matches per field (4000 AI games = 4 per match):",
        "1000",
    )
    if match_text is None:
        return None
    try:
        matches = int(match_text)
        if matches <= 0:
            raise ValueError
    except ValueError:
        return None

    seed_text = prompt_text("Random seed:", "1")
    if seed_text is None:
        return None
    try:
        seed = int(seed_text)
    except ValueError:
        seed = 1

    return selected, matches, seed


def run_training(
    weights_path: Path = DEFAULT_WEIGHTS_PATH,
) -> Path | None:
    """Run headless training in the terminal (no pygame window)."""
    weights = load_weights(weights_path)

    mode_input = prompt_text(
        "Training mode: 'train' or 'test' (test picks two AIs to play each other):",
        "train",
    )
    if mode_input is None:
        return None

    if mode_input.lower() in ("test", "compare", "heuristic_vs_random"):
        ai_a_key = prompt_ai_choice(
            "AI A (the tuned heuristic when 'heuristic')",
            "heuristic",
        )
        if ai_a_key is None:
            return None
        ai_b_key = prompt_ai_choice("AI B (opponent)", "random_action")
        if ai_b_key is None:
            return None

        match_text = prompt_text("Matches (2 games per match):", "1000")
        if match_text is None:
            return None
        try:
            requested_matches = int(match_text)
            if requested_matches <= 0:
                raise ValueError
        except ValueError:
            return None

        seed_text = prompt_text("Random seed:", "1")
        if seed_text is None:
            return None
        try:
            seed = int(seed_text)
        except ValueError:
            seed = 1

        log_text = prompt_text(
            "Log games to match_logs? Number of games to log (0 = none):",
            "0",
        )
        if log_text is None:
            return None
        try:
            log_games = max(0, int(log_text))
        except ValueError:
            log_games = 0
        log_dir = Path("match_logs") if log_games > 0 else None
        if log_dir is not None:
            print(
                f"Logging the first {log_games} game(s) to {log_dir}/ "
                f"(one file per game)."
            )

        label_a = ai_choice_label(ai_a_key)
        label_b = ai_choice_label(ai_b_key)
        log_stem = (
            f"{ai_a_key}_vs_{ai_b_key}"
            .replace(":", "-")
            .replace("/", "-")
        )
        log_title = f"{label_a} vs {label_b} Match Log"

        def progress(completed: int, total: int, suffix: str = "") -> None:
            print(
                f"\rTesting {label_a} vs {label_b}: "
                f"{completed}/{total} matches "
                f"({completed * 2}/{total * 2} games){suffix}",
                end="",
                flush=True,
            )

        # Keep the tuned-weights paths (and their report formats) when AI A is
        # the plain heuristic; anything else is a generic AI vs AI test.
        if ai_a_key == "heuristic" and ai_b_key == "random_action":
            result = run_heuristic_test(
                weights,
                requested_matches,
                seed,
                progress,
                log_dir=log_dir,
                log_games=log_games,
                log_name=log_stem,
                log_title=log_title,
            )
            print()
            return write_heuristic_test_report(
                weights,
                result,
                Path("training_reports"),
            )

        if ai_a_key == "heuristic" and ai_b_key == "ismcts":
            result = run_heuristic_vs_ai_test(
                weights,
                "ismcts",
                ai_b_key,
                requested_matches,
                seed,
                progress,
                log_dir=log_dir,
                log_games=log_games,
                log_name=log_stem,
                log_title=log_title,
            )
            print()
            return write_heuristic_vs_opponent_report(
                weights,
                {},
                ai_b_key,
                result,
                Path("training_reports"),
            )

        if ai_a_key == "heuristic" and ai_b_key.startswith(HEURISTIC_PREFIX):
            opponent_key = ai_b_key[len(HEURISTIC_PREFIX):]
            opponent_path = opponent_weights_path(opponent_key)
            if not opponent_path.exists():
                print(
                    f"Unknown opponent {opponent_key!r}. "
                    f"Available: {', '.join(available_opponents())}"
                )
                return None
            opponent_weights = load_weights(opponent_path)
            result = run_heuristic_vs_opponent_test(
                weights,
                opponent_weights,
                opponent_key,
                requested_matches,
                seed,
                progress,
                log_dir=log_dir,
                log_games=log_games,
                log_name=log_stem,
                log_title=log_title,
            )
            print()
            return write_heuristic_vs_opponent_report(
                weights,
                opponent_weights,
                opponent_key,
                result,
                Path("training_reports"),
            )

        result = run_ai_vs_ai_test(
            ai_a_key,
            ai_b_key,
            requested_matches,
            seed,
            progress,
            log_dir=log_dir,
            log_games=log_games,
            log_name=log_stem,
            log_title=log_title,
        )
        print()
        return write_ai_vs_ai_report(
            result,
            Path("training_reports"),
        )

    settings = prompt_training_settings(weights)
    if settings is None:
        return None

    selected, requested_matches, seed = settings
    field_results = []

    if len(selected) == len(flatten_fields(weights)):
        sequence = []
        rng = random.Random(seed)
        for _ in range(10):
            shuffled = list(selected)
            rng.shuffle(shuffled)
            sequence.extend(shuffled)
    else:
        sequence = selected

    report_dir = Path("training_reports")
    for index, (section, name, _original) in enumerate(sequence, start=1):
        def progress(
            completed: int,
            total: int,
            active_section: str,
            active_name: str,
        ) -> None:
            print(
                f"\rTraining {index}/{len(sequence)}: "
                f"{active_section}.{active_name} - "
                f"{completed}/{total} requested matches "
                f"({completed * 4}/{total * 4} games)",
                end="",
                flush=True,
            )

        field_result = run_field(
            weights,
            section,
            name,
            requested_matches,
            seed + index * 100000,
            progress,
        )
        field_results.append(field_result)
        print()

        with weights_path.open("w", encoding="utf-8") as weight_file:
            json.dump(weights, weight_file, indent=2, sort_keys=True)
            weight_file.write("\n")

    return write_report(weights, field_results, report_dir)
