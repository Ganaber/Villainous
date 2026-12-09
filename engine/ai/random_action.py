"""The random-action AI: makes random legal moves.

Behaviour:
- moves to a random location
- attempts each available action at its location
- plays a random card, fates a random card, discards each card with 25% chance,
  always gains power, moves a random ally/item
"""
from __future__ import annotations

from engine.ai.base import AI


class RandomActionAI(AI):
    """Random legal moves. The default AI behaviour."""

    name = "Random Action AI"


# Backwards-friendly alias.
RandomAI = RandomActionAI
