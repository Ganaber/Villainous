from enum import Enum

class TriggerType(Enum):
    """When a card's effect fires.

    ON_DISCARD is only for a card discarded *from the board*, not from hand.
    ON_HERO_PLAYED fires when a hero is played to this card's location.
    ON_VANQUISH fires when this card (or the ally it is attached to) is used in a vanquish.
    START_OF_TURN fires at the start of its owner's turn (e.g. Sheriff of Nottingham).
    """

    ON_PLAY = 1
    ON_DISCARD = 2
    ON_BOARD = 3
    ON_MOVE = 4
    ON_ACTIVATE = 5
    ON_HERO_PLAYED = 6
    ON_VANQUISH = 7
    START_OF_TURN = 8