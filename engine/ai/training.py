"""Headless heuristic weight training."""

from __future__ import annotations

import json
import random
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from engine.ai.heuristic import DEFAULT_WEIGHTS_PATH, HeuristicAI
from engine.ai.ismcts import ISMCTSAI
from engine.ai.opponents import available_opponents, opponent_weights_path
from engine.ai.random_action import RandomActionAI
from engine.ai.registry import make_ai
from engine.game_state import GameState
from engine.player import Player
from engine.villains.prince_john.prince_john import PrinceJohn

TURN_CAP = 25000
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


def play_heuristic_random_match(
    heuristic_weights: dict,
    heuristic_seat: int,
    seed: int,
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


def play_heuristic_vs_heuristic_match(
    weights_a: dict,
    weights_b: dict,
    seat_a: int,
    seed: int,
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


def play_heuristic_vs_ai_match(
    weights: dict,
    ai_key: str,
    heuristic_seat: int,
    seed: int,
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


def run_heuristic_test(
    weights: dict,
    requested_matches: int,
    seed: int,
    progress: callable | None = None,
) -> HeuristicTestResult:
    heuristic_wins = 0
    random_wins = 0
    draws = 0
    exceptions = 0

    for match_index in range(requested_matches):
        heuristic_p1 = play_heuristic_random_match(
            weights,
            heuristic_seat=0,
            seed=seed + match_index,
        )
        heuristic_p2 = play_heuristic_random_match(
            weights,
            heuristic_seat=1,
            seed=seed + match_index,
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

        if progress is not None and (
            match_index % 10 == 0
            or match_index == requested_matches - 1
        ):
            progress(match_index + 1, requested_matches)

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
) -> HeuristicVsOpponentResult:
    """Test the heuristic weights against an opponent weights file."""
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
        )
        heuristic_p2 = play_heuristic_vs_heuristic_match(
            weights,
            opponent_weights,
            seat_a=1,
            seed=seed + match_index,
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

        if progress is not None and (
            match_index % 10 == 0
            or match_index == requested_matches - 1
        ):
            progress(match_index + 1, requested_matches)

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
) -> HeuristicVsOpponentResult:
    """Test the tuned heuristic against any registry AI (e.g. ``ismcts``)."""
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
        )
        heuristic_p2 = play_heuristic_vs_ai_match(
            weights,
            ai_key,
            heuristic_seat=1,
            seed=seed + match_index,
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

        if progress is not None and (
            match_index % 10 == 0
            or match_index == requested_matches - 1
        ):
            progress(match_index + 1, requested_matches)

    return HeuristicVsOpponentResult(
        requested_matches=requested_matches,
        heuristic_wins=heuristic_wins,
        opponent_wins=opponent_wins,
        draws=draws,
        exceptions=exceptions,
        opponent_name=opponent_name,
    )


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
        "Training mode: 'train' or 'test' (heuristic vs random or an opponent):",
        "train",
    )
    if mode_input is None:
        return None

    if mode_input.lower() in ("test", "compare", "heuristic_vs_random"):
        opponent_input = prompt_text(
            "Opponent: 'random', 'ismcts', or an opponent name "
            f"({', '.join(available_opponents())}):",
            "random",
        )
        if opponent_input is None:
            return None
        opponent_key = opponent_input.strip().lower()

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

        if opponent_key in ("", "random", "random_action"):
            def progress(completed: int, total: int) -> None:
                print(
                    f"\rTesting Heuristic vs Random: {completed}/{total} matches "
                    f"({completed * 2}/{total * 2} games)",
                    end="",
                    flush=True,
                )

            result = run_heuristic_test(
                weights,
                requested_matches,
                seed,
                progress,
            )
            print()
            return write_heuristic_test_report(
                weights,
                result,
                Path("training_reports"),
            )

        opponent_path = opponent_weights_path(opponent_key)
        if opponent_key == "ismcts":
            def progress(completed: int, total: int) -> None:
                print(
                    f"\rTesting Heuristic vs ISMCTS: {completed}/{total} matches "
                    f"({completed * 2}/{total * 2} games)",
                    end="",
                    flush=True,
                )

            result = run_heuristic_vs_ai_test(
                weights,
                "ismcts",
                opponent_key,
                requested_matches,
                seed,
                progress,
            )
            print()
            return write_heuristic_vs_opponent_report(
                weights,
                {},
                opponent_key,
                result,
                Path("training_reports"),
            )

        if not opponent_path.exists():
            print(
                f"Unknown opponent {opponent_key!r}. "
                f"Available: {', '.join(available_opponents())}"
            )
            return None
        opponent_weights = load_weights(opponent_path)

        def progress(completed: int, total: int) -> None:
            print(
                f"\rTesting Heuristic vs {opponent_key}: "
                f"{completed}/{total} matches "
                f"({completed * 2}/{total * 2} games)",
                end="",
                flush=True,
            )

        result = run_heuristic_vs_opponent_test(
            weights,
            opponent_weights,
            opponent_key,
            requested_matches,
            seed,
            progress,
        )
        print()
        return write_heuristic_vs_opponent_report(
            weights,
            opponent_weights,
            opponent_key,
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
