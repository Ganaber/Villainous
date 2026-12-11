"""Rebuild a live game from a renderer snapshot JSON object."""
from __future__ import annotations

from collections import defaultdict

from engine.game_state import GameState
from engine.player import Player
from engine.turn_state import TurnState


_STAGE_ALIASES = {
    "BEFORE_MOVE": "MOVING",
    "PERFORMING_ACTION": "ACTIONS",
    "PERFORMING_ACTIONS": "ACTIONS",
}


def _integer(value, field: str, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{field} must be an integer >= {minimum}")
    return value


def _card_pools(player: Player) -> dict[str, dict[str, list]]:
    pools: dict[str, dict[str, list]] = {"VILLAIN": defaultdict(list), "FATE": defaultdict(list)}
    for deck in (player.villain_deck, player.fate_deck):
        for card in deck.get_all_cards():
            pools[card.deck_type].setdefault(card.name, []).append(card)
    return pools


def _load_card(data, pools: dict[str, dict[str, list]]):
    if not isinstance(data, dict) or not isinstance(data.get("name"), str):
        raise ValueError("Each card must be an object with a name")
    name = data["name"]
    deck_type = data.get("deck_type")
    candidates = []
    if deck_type is not None:
        if not isinstance(deck_type, str) or deck_type not in pools:
            raise ValueError(f"Unknown deck_type for {name!r}: {deck_type!r}")
        candidates = pools[deck_type].get(name, [])
    else:
        candidates = next((pool[name] for pool in pools.values() if name in pool), [])
    if not candidates:
        raise ValueError(f"Card {name!r} is not available in this player's decks")

    card = candidates.pop(0)
    stored_power = data.get("stored_power", 0)
    card.stored_power = _integer(stored_power, f"{name}.stored_power")
    turns_in_hand = data.get("turns_in_hand", 0)
    card.turns_in_hand = _integer(turns_in_hand, f"{name}.turns_in_hand")

    items = data.get("attached_items", [])
    if not isinstance(items, list):
        raise ValueError(f"{name}.attached_items must be a list")
    card.attached_items = [_load_card(item, pools) for item in items]
    return card


def game_from_snapshot(snapshot: dict, template: GameState) -> GameState:
    """Create a playable game from a snapshot or a fixture containing one.

    The snapshot card names resolve to the actual card instances supplied by each
    player's villain, preserving the engine effects and AI controller setup.
    """
    if not isinstance(snapshot, dict):
        raise ValueError("Input state must be a JSON object")
    snapshot = snapshot.get("snapshot", snapshot)
    if not isinstance(snapshot, dict):
        raise ValueError("snapshot must be a JSON object")

    turn_num = _integer(snapshot.get("turn_num"), "turn_num", minimum=1)
    current_player = _integer(snapshot.get("current_player_index"), "current_player_index", minimum=1)
    if current_player > len(template.players):
        raise ValueError("current_player_index is outside the players list")
    stage_name = snapshot.get("turn_stage")
    if not isinstance(stage_name, str):
        raise ValueError("turn_stage must be a string")
    stage_name = _STAGE_ALIASES.get(stage_name, stage_name)
    try:
        turn_stage = TurnState[stage_name]
    except KeyError as exc:
        raise ValueError(f"Unknown turn_stage: {stage_name!r}") from exc
    if turn_stage is TurnState.BEFORE_GAME:
        raise ValueError("turn_stage cannot be BEFORE_GAME")

    player_data = snapshot.get("players")
    if not isinstance(player_data, list) or len(player_data) != len(template.players):
        raise ValueError(f"players must contain exactly {len(template.players)} player objects")

    players = []
    for source in template.players:
        villain = source.villain
        players.append(Player(
            source.username,
            villain,
            villain.get_villain_deck(),
            villain.get_fate_deck(),
            villain.get_board(),
        ))
        players[-1].controller = source.controller

    game = GameState(players, chooser=template.chooser)
    for index, (player, data) in enumerate(zip(game.players, player_data), start=1):
        if not isinstance(data, dict):
            raise ValueError(f"players[{index - 1}] must be an object")
        pools = _card_pools(player)
        def load_cards(items, field: str) -> list:
            if not isinstance(items, list):
                raise ValueError(f"players[{index - 1}].{field} must be a list")
            return [_load_card(item, pools) for item in items]

        player.power.set_resource(_integer(data.get("power"), f"players[{index - 1}].power"))
        mover_loc = data.get("mover_loc")
        if isinstance(mover_loc, bool) or not isinstance(mover_loc, int) or not -1 <= mover_loc < len(player.board):
            raise ValueError(f"players[{index - 1}].mover_loc must be -1 or a valid location index")
        player.mover_location = mover_loc
        player.has_moved = data.get("has_moved", mover_loc != -1)
        if not isinstance(player.has_moved, bool):
            raise ValueError(f"players[{index - 1}].has_moved must be a boolean")
        player.condition_played = data.get("condition_played", False)
        if not isinstance(player.condition_played, bool):
            raise ValueError(f"players[{index - 1}].condition_played must be a boolean")
        player.hand = load_cards(data.get("hand"), "hand")

        locations = data.get("locations")
        if not isinstance(locations, list) or len(locations) != len(player.board.locations):
            raise ValueError(f"players[{index - 1}].locations must contain {len(player.board.locations)} locations")
        for location_index, (location, location_data) in enumerate(zip(player.board.locations, locations)):
            if not isinstance(location_data, dict):
                raise ValueError(f"players[{index - 1}].locations[{location_index}] must be an object")
            if location_data.get("index", location_index) != location_index:
                raise ValueError(f"Location indexes must be ordered from 0 to {len(locations) - 1}")
            location.top_cards = load_cards(location_data.get("top_cards"), f"locations[{location_index}].top_cards")
            location.bottom_cards = load_cards(location_data.get("bottom_cards"), f"locations[{location_index}].bottom_cards")
            for zone in ("top_actions", "bottom_actions"):
                actions = location_data.get(zone)
                expected = getattr(location, zone)
                if not isinstance(actions, list) or len(actions) != len(expected):
                    raise ValueError(f"Location {location_index} {zone} must contain {len(expected)} actions")
                for action, action_data in zip(expected, actions):
                    if not isinstance(action_data, dict):
                        raise ValueError(f"Location {location_index} action entries must be objects")
                    used = action_data.get("used_this_turn", False)
                    if not isinstance(used, bool):
                        raise ValueError("used_this_turn must be a boolean")
                    action.used_this_turn = used

        for deck_name, deck, deck_type in (
            ("villain_deck", player.villain_deck, "VILLAIN"),
            ("fate_deck", player.fate_deck, "FATE"),
        ):
            deck_data = data.get(deck_name)
            if not isinstance(deck_data, dict):
                raise ValueError(f"players[{index - 1}].{deck_name} must be an object")
            deck.discard_pile = load_cards(deck_data.get("discard"), f"{deck_name}.discard")
            remaining = [card for cards in pools[deck_type].values() for card in cards]
            draw_count = _integer(deck_data.get("draw_count"), f"{deck_name}.draw_count")
            if draw_count != len(remaining):
                raise ValueError(
                    f"{deck_name}.draw_count is {draw_count}, but {len(remaining)} cards remain "
                    "after the listed hand, board, and discard cards"
                )
            deck.draw_pile = remaining

    game.turn_num = turn_num
    game.current_player_index = current_player - 1
    game.turn_stage = turn_stage
    winner = snapshot.get("winner")
    if winner is not None:
        winner = _integer(winner, "winner", minimum=1)
        if winner > len(game.players):
            raise ValueError("winner is outside the players list")
        winner -= 1
    game.winner = winner
    game.last_event = snapshot.get("last_event", "")
    if not isinstance(game.last_event, str):
        raise ValueError("last_event must be a string")
    game.event_log = [game.last_event] if game.last_event else []
    return game
