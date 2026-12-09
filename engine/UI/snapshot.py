"""Engine -> snapshot bridge.

Turns a live GameState into the plain-dict snapshot the renderer draws, so the UI
never touches engine objects. Player indices are 1-based here (the layout slots
are 1-based); location indices stay 0-based.
"""
from __future__ import annotations

from engine.effects.common import _strength, removable_items
from engine.turn_state import TurnState


def _card(card, player=None) -> dict:
    # Effective strength (own + attached items + auras) so the UI can show it.
    strength = None
    if getattr(card, "strength", None) is not None:
        strength = _strength(card, player) if player is not None else card.strength
    return {
        "id": f"c{id(card)}",
        "name": card.name,
        "cost": card.cost,
        "type": card.type,
        "deck_type": card.deck_type,
        "strength": strength,
        "stored_power": getattr(card, "stored_power", 0),
        "attached_items": [_card(item, player) for item in card.attached_items],
    }


def _location(location, index: int, mover_location: int, player=None) -> dict:
    return {
        "index": index,
        "name": location.name,
        "is_occupied": index == mover_location,
        "top_cards": [_card(c, player) for c in location.top_cards],
        "bottom_cards": [_card(c, player) for c in location.bottom_cards],
        "top_actions": [{"name": a.name, "legal": not a.used_this_turn} for a in location.top_actions],
        "bottom_actions": [{"name": a.name, "legal": not a.used_this_turn} for a in location.bottom_actions],
    }


def _player(player, index: int) -> dict:
    return {
        "index": index,
        "power": player.power.amount,
        "mover_loc": player.mover_location,
        "hand": [_card(c, player) for c in player.hand],
        "villain_deck": {
            "draw_count": len(player.villain_deck),
            "discard": [_card(c, player) for c in player.villain_deck.discard_pile],
        },
        "fate_deck": {
            "draw_count": len(player.fate_deck),
            "discard": [_card(c, player) for c in player.fate_deck.discard_pile],
        },
        "locations": [_location(loc, i, player.mover_location, player)
                      for i, loc in enumerate(player.board.locations)],
    }


def _legal_actions(game_state) -> list[dict]:
    player = game_state.get_current_player()
    stage = game_state.turn_stage
    actions: list[dict] = []

    if stage is TurnState.MOVING:
        if not player.has_moved:
            for i, loc in enumerate(player.board.locations):
                if i != player.mover_location:
                    actions.append({
                        "id": f"move:{i}", "intent": "MOVE", "label": f"Move to {loc.name}",
                        "location_index": i, "card_id": None, "target_card_id": None,
                        "target_player_index": None, "zone": None,
                    })
    elif stage is TurnState.ACTIONS:
        location = player.current_location()
        if location is not None:
            index = player.board.index_of(location)
            for i, action in enumerate(location.available_actions()):
                if action.used_this_turn:
                    continue
                actions.append({
                    "id": f"act:{index}:{i}", "intent": action.intent,
                    "label": action.name, "location_index": index, "action_index": i,
                    "card_id": None, "target_card_id": None,
                    "target_player_index": None, "zone": None,
                })
        # Global action: pay to remove a removable item (Clever Disguise).
        if any(player.power.can_afford(getattr(item, "removable_cost", 0))
               for item in removable_items(player)):
            actions.append({
                "id": "global:remove_item", "intent": "REMOVE_ITEM",
                "label": "Remove an Item", "location_index": player.mover_location,
                "card_id": None, "target_card_id": None,
                "target_player_index": None, "zone": None,
            })

    return actions


def build_snapshot(game_state) -> dict:
    """Build the renderer's snapshot dict from a live GameState."""
    return {
        "turn_num": game_state.turn_num,
        "current_player_index": game_state.current_player_index + 1,
        "turn_stage": game_state.turn_stage.name,
        "winner": None if game_state.winner is None else game_state.winner + 1,
        "last_event": game_state.last_event,
        "legal_actions": _legal_actions(game_state),
        "players": [_player(p, i + 1) for i, p in enumerate(game_state.players)],
    }
