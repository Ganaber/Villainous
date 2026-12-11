"""Named heuristic weight files ("opponents").

Each opponent is a JSON file in this directory holding a full set of heuristic
weights (same schema as ``heuristic_weights.json``). The default weights file is
always offered as the ``default`` opponent; any other ``*.json`` file here is
offered by its stem (e.g. ``opponent_weights.json`` -> ``opponent_weights``).

    from engine.ai.opponents import available_opponents, opponent_weights_path
    path = opponent_weights_path("opponent_weights")
"""
from __future__ import annotations

from pathlib import Path

from engine.ai.heuristic import DEFAULT_WEIGHTS_PATH

OPPONENTS_DIR = Path(__file__).parent
DEFAULT_OPPONENT_KEY = "default"


def opponent_weights_path(key: str) -> Path:
    """Resolve an opponent key to its weights file path.

    ``"default"`` maps to the default heuristic weights; any other key maps to
    ``<key>.json`` in this directory.
    """
    if key == DEFAULT_OPPONENT_KEY:
        return DEFAULT_WEIGHTS_PATH
    return OPPONENTS_DIR / f"{key}.json"


def available_opponents() -> list[str]:
    """Opponent keys: ``default`` first, then every other weights JSON by stem."""
    keys = [DEFAULT_OPPONENT_KEY]
    for path in sorted(OPPONENTS_DIR.glob("*.json")):
        if path == DEFAULT_WEIGHTS_PATH:
            continue
        keys.append(path.stem)
    return keys
