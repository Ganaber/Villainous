# Villainous
My attempt at making a Single / Multiplayer version of Ravensburger's Disney Villainous


--- UI ---
- TO RUN playable game: `python main.py`
- TO RUN: python -m engine.UI.render --window
- Arrow keys to switch between example positions

Select **Play back a log** from the main menu (or press `4`) to browse saved AI
matches in `match_logs`. Select a `.txt` log with the mouse or arrow keys, then
use Previous/Next or the left/right arrows to page through it. Escape backs out.

AI vs AI and Human vs AI have a **Log match** checkbox (press `L` or `Space`) that
writes a turn-by-turn log to `match_logs`. Headless training's `test` mode asks
for **both** AIs (`AI A` and `AI B`), then matches, seed, and
`Log games to match_logs? Number of games to log (0 = none)`; any value above 0
writes one file per logged game (e.g. `heuristic_vs_random_g001_<timestamp>.txt`),
so a 1000-match run does not flood the folder.

Accepted AI names are the registry keys (`heuristic`, `ismcts`, `random_action`),
weighted keys (`heuristic:opponent_weights`, `ismcts:opponent_weights`), or a bare
opponent name (`opponent_weights`, which means `heuristic:opponent_weights`).
When AI A is the plain `heuristic`, the tuned weights are used and the existing
`heuristic_vs_*` reports are written; any other pairing writes an
`ai_vs_ai_<a>_vs_<b>_<timestamp>.txt` report.

The playable window also has an **Input State** button. Paste either a snapshot
object or a fixture object from `engine/UI/example_screenshots.json`, then press
Ctrl+V to paste and Ctrl+Enter to load it into the live game. The loader restores
cards using the villain's real card definitions and recalculates legal actions;
`legal_actions` in the input is ignored. Optional per-action `used_this_turn`
values default to false. Use Escape to close the input without changing the game.

Useful AI test positions already in `engine/UI/example_screenshots.json`:

- `early_game_ready_to_move`: opening hand and no board pressure; test whether the
  AI chooses a useful destination and starts gathering Power.
- `mid_game_performing_action`: heroes and allies are on the board; test action
  selection, card play, and whether the AI handles a covered action space.
- For a near-win evaluation, copy the mid-game fixture and raise the active
  player's `power` to 19. Test whether the AI prioritizes Power gain and avoids
  actions that delay reaching Prince John's 20-Power objective.

The mid-game fixture's stage is accepted as `ACTIONS` even though older fixtures
call it `PERFORMING_ACTION`; `BEFORE_MOVE` is likewise accepted as `MOVING`.